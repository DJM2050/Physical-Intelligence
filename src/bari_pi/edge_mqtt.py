"""Optional TLS MQTT subscriber that durably buffers BARI PI events.

Uses Eclipse Paho MQTT v2 callbacks and manual acknowledgement. A QoS 1/2
message is acknowledged only after the validated observation is committed to
the local SQLite outbox. Broker connectivity is opt-in and never auto-started.
"""
from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
import ssl
import threading
from typing import Any

from .mqtt_gateway import MQTTObservationGateway
from .outbox import DurableObservationOutbox


@dataclass(frozen=True)
class MQTTSubscriberSnapshot:
    messages_received: int
    observations_persisted: int
    duplicate_observations: int
    acknowledgements_sent: int
    acknowledgement_failures: int
    processing_failures: int
    last_error_type: str | None
    connected: bool


class PahoMQTTEdgeSubscriber:
    """TLS-only Paho subscriber; messages are persisted before QoS ack."""

    @staticmethod
    def _validate_topic_filter(topic_filter: str) -> None:
        if not isinstance(topic_filter, str) or not topic_filter.strip():
            raise ValueError("topic_filter must be a non-empty BARI observation topic filter")
        parts = topic_filter.split("/")
        if len(parts) != 5 or parts[:3] != ["bari", "v1", "observations"]:
            raise ValueError("topic_filter must be bari/v1/observations/{domain|+}/{source_id|+}")
        if any("#" in part for part in parts):
            raise ValueError("multi-level MQTT wildcards are not supported")
        domain = parts[3]
        if domain != "+" and domain not in {item.value for item in __import__("bari_pi.core", fromlist=["Domain"]).Domain}:
            raise ValueError("topic_filter domain must be a supported domain or +")
        source_id = parts[4]
        if not source_id or len(source_id) > 128 or (source_id != "+" and "+" in source_id):
            raise ValueError("topic_filter source_id must be a single source ID or +")

    def __init__(
        self,
        *,
        host: str,
        ca_certs: str,
        outbox: DurableObservationOutbox,
        port: int = 8883,
        client_id: str,
        topic_filter: str = "bari/v1/observations/+/+",
        qos: int = 1,
        keepalive: int = 60,
        certfile: str | None = None,
        keyfile: str | None = None,
        username: str | None = None,
        password: str | None = None,
        gateway: MQTTObservationGateway | None = None,
        mqtt_module: Any | None = None,
        logger: logging.Logger | None = None,
    ):
        if not isinstance(host, str) or not host.strip() or any(c in host for c in "/?#@") or any(c.isspace() for c in host):
            raise ValueError("host must be a DNS name or IP address, not a URL")
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("port must be an integer between 1 and 65535")
        if not isinstance(client_id, str) or not client_id.strip() or len(client_id) > 128:
            raise ValueError("client_id must be a unique non-empty value up to 128 characters")
        self._validate_topic_filter(topic_filter)
        if isinstance(qos, bool) or not isinstance(qos, int) or qos not in {1, 2}:
            raise ValueError("QoS must be 1 or 2")
        if isinstance(keepalive, bool) or not isinstance(keepalive, int) or not 10 <= keepalive <= 3600:
            raise ValueError("keepalive must be between 10 and 3600 seconds")
        if not isinstance(outbox, DurableObservationOutbox):
            raise ValueError("outbox must be a DurableObservationOutbox")
        ca_path = Path(ca_certs).expanduser() if isinstance(ca_certs, str) and ca_certs.strip() else None
        if ca_path is None or not ca_path.is_file() or not ca_path.exists():
            raise ValueError("a readable CA certificate file is required; plaintext MQTT is disabled")
        if (certfile is None) != (keyfile is None):
            raise ValueError("mTLS requires both certfile and keyfile")
        self.certfile = str(Path(certfile).expanduser()) if certfile else None
        self.keyfile = str(Path(keyfile).expanduser()) if keyfile else None
        if self.certfile and (not Path(self.certfile).is_file() or not Path(self.keyfile).is_file()):
            raise ValueError("mTLS client certificate and key files must exist")
        if (username is None) != (password is None):
            raise ValueError("username and password must be provided together")
        if username is not None and (not username.strip() or not password):
            raise ValueError("username and password must be non-empty when configured")
        if gateway is not None and not isinstance(gateway, MQTTObservationGateway):
            raise ValueError("gateway must be an MQTTObservationGateway")

        if mqtt_module is None:
            try:
                import paho.mqtt.client as mqtt_module
            except ImportError as exc:
                raise RuntimeError("Install the optional [edge-mqtt] extra to use the MQTT subscriber") from exc
        self.mqtt = mqtt_module
        self.host = host.strip()
        self.port = port
        self.client_id = client_id.strip()
        self.topic_filter = topic_filter
        self.qos = qos
        self.keepalive = keepalive
        self.ca_certs = str(ca_path.resolve())
        self.outbox = outbox
        self.gateway = gateway or MQTTObservationGateway(outbox.enqueue)
        self.logger = logger or logging.getLogger("bari_pi.edge_mqtt")
        self._lock = threading.Lock()
        self._connected = False
        self._messages_received = 0
        self._observations_persisted = 0
        self._duplicates = 0
        self._acks = 0
        self._ack_failures = 0
        self._processing_failures = 0
        self._last_error_type: str | None = None

        self.client = self.mqtt.Client(
            callback_api_version=self.mqtt.CallbackAPIVersion.VERSION2,
            client_id=self.client_id,
            clean_session=False,
            protocol=self.mqtt.MQTTv311,
            manual_ack=True,
        )
        self.client.tls_set(
            ca_certs=self.ca_certs,
            certfile=self.certfile,
            keyfile=self.keyfile,
            cert_reqs=ssl.CERT_REQUIRED,
        )
        # Never enable tls_insecure_set(True): broker hostname verification stays on.
        if username is not None:
            self.client.username_pw_set(username, password)
        self.client.reconnect_delay_set(min_delay=1, max_delay=120)
        self.client.on_connect = self._on_connect
        self.client.on_subscribe = self._on_subscribe
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def _set_error(self, exc: Exception) -> None:
        with self._lock:
            self._last_error_type = type(exc).__name__
            self._processing_failures += 1

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        failure = getattr(reason_code, "is_failure", None)
        if failure is None:
            try:
                failure = int(reason_code) != 0
            except (TypeError, ValueError):
                failure = True
        if failure:
            with self._lock:
                self._connected = False
                self._last_error_type = "BrokerConnectionRejected"
            self.logger.warning("BARI PI MQTT broker rejected the connection")
            return
        with self._lock:
            self._connected = False
        result, _message_id = client.subscribe(self.topic_filter, qos=self.qos)
        if result != self.mqtt.MQTT_ERR_SUCCESS:
            with self._lock:
                self._last_error_type = "SubscriptionRequestFailed"
                self._connected = False
            self.logger.error("BARI PI MQTT subscription request failed; no payload was accepted")

    def _on_subscribe(self, client, userdata, mid, reason_code_list, properties) -> None:
        failed = False
        for reason_code in reason_code_list or ():
            is_failure = getattr(reason_code, "is_failure", None)
            if is_failure is None:
                try:
                    is_failure = int(reason_code) >= 128
                except (TypeError, ValueError):
                    is_failure = True
            if is_failure:
                failed = True
                break
        with self._lock:
            self._connected = not failed
            if failed:
                self._last_error_type = "SubscriptionRejected"
        if failed:
            self.logger.error("BARI PI MQTT broker rejected the observation topic subscription")
        else:
            self.logger.info("BARI PI MQTT observation subscription accepted")

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties) -> None:
        with self._lock:
            self._connected = False
            try:
                failed = int(reason_code) != 0
            except (TypeError, ValueError):
                failed = True
            if failed:
                self._last_error_type = "BrokerDisconnected"

    def _on_message(self, client, userdata, message) -> None:
        with self._lock:
            self._messages_received += 1
        try:
            observation = self.gateway.parse(message.topic, message.payload)
            # This commit is the durable hand-off boundary before MQTT ACK.
            inserted = self.outbox.enqueue(observation)
        except Exception as exc:
            self._set_error(exc)
            # QoS 1/2 remains unacknowledged; persistent-session redelivery is possible.
            # No raw payload, credential, topic or exception text is logged.
            self.logger.warning("BARI PI MQTT message not accepted (%s); broker ACK withheld", type(exc).__name__)
            return

        with self._lock:
            if inserted:
                self._observations_persisted += 1
            else:
                self._duplicates += 1

        message_qos = int(getattr(message, "qos", 0))
        if message_qos >= 1:
            result = client.ack(message.mid, message_qos)
            if result == self.mqtt.MQTT_ERR_SUCCESS:
                with self._lock:
                    self._acks += 1
            else:
                with self._lock:
                    self._ack_failures += 1
                    self._last_error_type = "BrokerAckFailed"
                self.logger.error("BARI PI MQTT ACK failed after durable local enqueue")

    def snapshot(self) -> MQTTSubscriberSnapshot:
        with self._lock:
            return MQTTSubscriberSnapshot(
                messages_received=self._messages_received,
                observations_persisted=self._observations_persisted,
                duplicate_observations=self._duplicates,
                acknowledgements_sent=self._acks,
                acknowledgement_failures=self._ack_failures,
                processing_failures=self._processing_failures,
                last_error_type=self._last_error_type,
                connected=self._connected,
            )

    def run_forever(self) -> None:
        """Connect over verified TLS and block while Paho maintains/reconnects the session."""
        result = self.client.connect(self.host, self.port, self.keepalive)
        if result != self.mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError("unable to initiate BARI PI MQTT broker connection")
        self.client.loop_forever()

    def disconnect(self) -> None:
        """Request a graceful disconnect; call after stopping the owner process."""
        self.client.disconnect()

