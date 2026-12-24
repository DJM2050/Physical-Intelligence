import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from bari_pi.core import Domain, Observation
from bari_pi.outbox import DurableObservationOutbox
from bari_pi.edge_mqtt import PahoMQTTEdgeSubscriber


class FakeClient:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.calls = []
        self.on_connect = None
        self.on_disconnect = None
        self.on_subscribe = None
        self.on_message = None
        self.ack_observer = None
        self.ack_result = 0
        self.subscribe_result = 0
        self.loop_started = False

    def tls_set(self, **kwargs):
        self.calls.append(("tls_set", kwargs))

    def username_pw_set(self, username, password):
        self.calls.append(("username_pw_set", username, password))

    def reconnect_delay_set(self, **kwargs):
        self.calls.append(("reconnect_delay_set", kwargs))

    def subscribe(self, topic, qos):
        self.calls.append(("subscribe", topic, qos))
        return self.subscribe_result, 1

    def ack(self, mid, qos):
        self.calls.append(("ack", mid, qos))
        if self.ack_observer:
            self.ack_observer()
        return self.ack_result

    def connect(self, host, port, keepalive):
        self.calls.append(("connect", host, port, keepalive))
        return 0

    def loop_forever(self):
        self.loop_started = True

    def disconnect(self):
        self.calls.append(("disconnect",))


class FakeMqttModule:
    CallbackAPIVersion = SimpleNamespace(VERSION2=2)
    MQTTv311 = 4
    MQTT_ERR_SUCCESS = 0
    def __init__(self):
        self.client = None
    def Client(self, **kwargs):
        self.client = FakeClient(**kwargs)
        return self.client


class PahoMQTTEdgeSubscriberTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        base = Path(self.temp_dir.name)
        self.ca = base / "ca.pem"
        self.cert = base / "client.pem"
        self.key = base / "client.key"
        for path in (self.ca, self.cert, self.key):
            path.write_text("synthetic test certificate material", encoding="utf-8")
        self.outbox = DurableObservationOutbox(str(base / "outbox.sqlite"))
        self.mqtt = FakeMqttModule()
        self.subscriber = PahoMQTTEdgeSubscriber(
            host="mqtt.internal",
            port=8883,
            client_id="bari-edge-test-01",
            ca_certs=str(self.ca),
            certfile=str(self.cert),
            keyfile=str(self.key),
            username="gateway-user",
            password="test-password",
            outbox=self.outbox,
            mqtt_module=self.mqtt,
        )
        self.client = self.mqtt.client

    def tearDown(self):
        self.outbox.close()
        self.temp_dir.cleanup()

    def payload(self, event_id="paho-event-01", value=41.5):
        return json.dumps({
            "schema_version": 1,
            "event_id": event_id,
            "domain": "telecom",
            "source_id": "site-01",
            "metric": "cabinet_temperature",
            "value": value,
            "unit": "celsius",
            "observed_at": "2026-12-23T12:00:00+00:00",
            "quality": 0.99,
        }).encode()

    def message(self, payload=None, *, value=41.5, qos=1, mid=17):
        return SimpleNamespace(
            topic="bari/v1/observations/telecom/site-01",
            payload=payload if payload is not None else self.payload(value=value),
            qos=qos,
            mid=mid,
        )

    def test_uses_tls_manual_ack_persistent_session_and_mtls(self):
        self.assertEqual(self.client.kwargs["manual_ack"], True)
        self.assertEqual(self.client.kwargs["clean_session"], False)
        self.assertEqual(self.client.kwargs["callback_api_version"], 2)
        calls = self.client.calls
        tls = next(call[1] for call in calls if call[0] == "tls_set")
        self.assertEqual(tls["ca_certs"], str(self.ca.resolve()))
        self.assertEqual(tls["cert_reqs"], 2)
        self.assertEqual(tls["certfile"], str(self.cert))
        self.assertEqual(tls["keyfile"], str(self.key))
        self.assertTrue(any(call[0] == "username_pw_set" for call in calls))
        self.assertFalse(any("tls_insecure_set" in str(call) for call in calls))

    def test_qos1_message_is_acknowledged_only_after_durable_enqueue(self):
        def inspect_durable_state():
            self.assertEqual(self.outbox.status()["pending_count"], 1)
        self.client.ack_observer = inspect_durable_state
        self.subscriber._on_message(self.client, None, self.message())
        self.assertEqual(self.outbox.status()["pending_count"], 1)
        self.assertIn(("ack", 17, 1), self.client.calls)
        snapshot = self.subscriber.snapshot()
        self.assertEqual(snapshot.observations_persisted, 1)
        self.assertEqual(snapshot.acknowledgements_sent, 1)
        self.assertEqual(snapshot.processing_failures, 0)

    def test_identical_redelivery_is_idempotently_enqueued_and_acknowledged(self):
        msg = self.message()
        self.subscriber._on_message(self.client, None, msg)
        self.subscriber._on_message(self.client, None, msg)
        self.assertEqual(self.outbox.status()["pending_count"], 1)
        snapshot = self.subscriber.snapshot()
        self.assertEqual(snapshot.observations_persisted, 1)
        self.assertEqual(snapshot.duplicate_observations, 1)
        self.assertEqual(snapshot.acknowledgements_sent, 2)

    def test_changed_content_event_id_is_not_acknowledged(self):
        self.subscriber._on_message(self.client, None, self.message(value=41.5))
        self.subscriber._on_message(self.client, None, self.message(value=49.0))
        self.assertEqual(self.outbox.status()["pending_count"], 1)
        self.assertEqual(sum(call[0] == "ack" for call in self.client.calls), 1)
        self.assertEqual(self.subscriber.snapshot().last_error_type, "OutboxConflictError")

    def test_outbox_failure_withholds_ack(self):
        original = self.outbox.enqueue
        self.outbox.enqueue = lambda _event: (_ for _ in ()).throw(RuntimeError("local disk unavailable"))
        self.subscriber._on_message(self.client, None, self.message())
        self.assertFalse(any(call[0] == "ack" for call in self.client.calls))
        self.assertEqual(self.subscriber.snapshot().last_error_type, "RuntimeError")
        self.outbox.enqueue = original

    def test_qos0_is_persisted_but_has_no_protocol_ack(self):
        self.subscriber._on_message(self.client, None, self.message(qos=0))
        self.assertEqual(self.outbox.status()["pending_count"], 1)
        self.assertFalse(any(call[0] == "ack" for call in self.client.calls))

    def test_exact_asset_topic_filter_is_supported(self):
        mqtt = FakeMqttModule()
        subscriber = PahoMQTTEdgeSubscriber(
            host="mqtt.internal",
            port=8883,
            client_id="bari-edge-site-01",
            ca_certs=str(self.ca),
            topic_filter="bari/v1/observations/telecom/CABINET-17",
            outbox=self.outbox,
            mqtt_module=mqtt,
        )
        subscriber._on_connect(mqtt.client, None, None, 0, None)
        self.assertIn(
            ("subscribe", "bari/v1/observations/telecom/CABINET-17", 1),
            mqtt.client.calls,
        )

    def test_topic_filter_rejects_multi_level_and_invalid_domain_wildcards(self):
        for topic_filter in (
            "bari/v1/observations/#",
            "bari/v1/observations/unsupported/site-01",
            "bari/v1/observations/telecom/site/extra",
            "other/v1/observations/telecom/site-01",
            "bari/v1/observations/telecom/site+01",
        ):
            with self.subTest(topic_filter=topic_filter):
                with self.assertRaises(ValueError):
                    PahoMQTTEdgeSubscriber(
                        host="mqtt.internal",
                        client_id="bari-edge-invalid-filter",
                        ca_certs=str(self.ca),
                        topic_filter=topic_filter,
                        outbox=self.outbox,
                        mqtt_module=FakeMqttModule(),
                    )

    def test_reconnect_resubscribes_and_rejected_broker_is_not_marked_connected(self):
        self.subscriber._on_connect(self.client, None, None, 0, None)
        self.assertFalse(self.subscriber.snapshot().connected)
        self.assertIn(("subscribe", "bari/v1/observations/+/+", 1), self.client.calls)
        self.subscriber._on_subscribe(self.client, None, 1, [0], None)
        self.assertTrue(self.subscriber.snapshot().connected)
        self.subscriber._on_connect(self.client, None, None, 5, None)
        self.assertFalse(self.subscriber.snapshot().connected)

    def test_subscribe_failure_is_visible(self):
        self.client.subscribe_result = 7
        self.subscriber._on_connect(self.client, None, None, 0, None)
        self.assertFalse(self.subscriber.snapshot().connected)
        self.assertEqual(self.subscriber.snapshot().last_error_type, "SubscriptionRequestFailed")

    def test_broker_suback_rejection_does_not_report_subscribed(self):
        self.subscriber._on_connect(self.client, None, None, 0, None)
        self.subscriber._on_subscribe(self.client, None, 1, [128], None)
        self.assertFalse(self.subscriber.snapshot().connected)
        self.assertEqual(self.subscriber.snapshot().last_error_type, "SubscriptionRejected")

    def test_run_forever_starts_blocking_paho_network_loop(self):
        self.subscriber.run_forever()
        self.assertIn(("connect", "mqtt.internal", 8883, 60), self.client.calls)
        self.assertTrue(self.client.loop_started)
        self.subscriber.disconnect()

    def test_systemd_unit_and_environment_template_are_hardened_and_secret_free(self):
        root = Path(__file__).resolve().parents[1]
        unit = (root / "deploy/systemd/bari-pi-edge-mqtt.service").read_text(encoding="utf-8")
        env_example = (root / "deploy/systemd/bari-pi-edge-mqtt.env.example").read_text(encoding="utf-8")
        for required in (
            "User=bari-pi-edge",
            "NoNewPrivileges=true",
            "ProtectSystem=strict",
            "ProtectHome=true",
            "PrivateTmp=true",
            "CapabilityBoundingSet=",
            "StateDirectory=bari-pi-edge",
            "Restart=on-failure",
            "TimeoutStopSec=120",
        ):
            self.assertIn(required, unit)
        self.assertIn("BARI_PI_MQTT_CA_CERTS=", env_example)
        self.assertIn("BARI_PI_MQTT_TOPIC_FILTER=", env_example)
        self.assertIn("BARI_PI_DEVICE_TOKEN", env_example)
        self.assertIn("BARI_PI_EDGE_OUTBOX_PATH=/var/lib/bari-pi-edge/outbox.sqlite", env_example)
        self.assertIn("replace-with-secret-from-approved-secret-manager", env_example)
        self.assertNotIn("BEGIN PRIVATE KEY", env_example)
        self.assertNotIn("BEGIN CERTIFICATE", env_example)
        runner = (root / "src/bari_pi/edge_mqtt_runner.py").read_text(encoding="utf-8")
        self.assertIn("signal.signal(signal.SIGTERM", runner)
        self.assertIn("batch_size = _integer(\"BARI_PI_EDGE_FLUSH_BATCH_SIZE\", 10, 1, 10)", runner)
        self.assertIn("flusher.join()", runner)

    def test_plaintext_insecure_auth_and_bad_certificate_configs_are_rejected(self):
        with self.assertRaises(ValueError):
            PahoMQTTEdgeSubscriber(
                host="mqtt.internal", client_id="plain", ca_certs="", outbox=self.outbox, mqtt_module=self.mqtt
            )
        with self.assertRaises(ValueError):
            PahoMQTTEdgeSubscriber(
                host="mqtt.internal", client_id="bad", ca_certs=str(self.ca),
                certfile=str(self.cert), outbox=self.outbox, mqtt_module=self.mqtt
            )
        with self.assertRaises(ValueError):
            PahoMQTTEdgeSubscriber(
                host="mqtt.internal", client_id="bad", ca_certs=str(self.ca),
                username="user", outbox=self.outbox, mqtt_module=self.mqtt
            )
        with self.assertRaises(ValueError):
            PahoMQTTEdgeSubscriber(
                host="mqtt.internal", client_id="bad", ca_certs=str(self.ca),
                qos=0, outbox=self.outbox, mqtt_module=self.mqtt
            )


if __name__ == "__main__":
    unittest.main()
