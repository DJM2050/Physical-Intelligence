"""Environment-configured BARI PI MQTT edge gateway service."""
from __future__ import annotations

import logging
import os
import signal
import threading

from .edge_mqtt import PahoMQTTEdgeSubscriber
from .mqtt_gateway import HttpObservationSink, MQTTObservationGateway
from .outbox import DurableObservationOutbox


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} must be configured")
    return value


def _integer(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc
    if not minimum <= value <= maximum:
        raise RuntimeError(f"{name} must be between {minimum} and {maximum}")
    return value


def _float(name: str, default: float, minimum: float, maximum: float) -> float:
    raw = os.getenv(name, str(default))
    try:
        value = float(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be numeric") from exc
    if not minimum <= value <= maximum:
        raise RuntimeError(f"{name} must be between {minimum} and {maximum}")
    return value


def main() -> None:
    """Run a TLS-only subscriber and a separate supervised outbox flusher."""
    logging.basicConfig(
        level=os.getenv("BARI_PI_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logger = logging.getLogger("bari_pi.edge_mqtt_runner")
    api_key = os.getenv("BARI_PI_API_KEY", "").strip() or None
    device_token = os.getenv("BARI_PI_DEVICE_TOKEN", "").strip() or None
    if bool(api_key) == bool(device_token):
        raise RuntimeError("configure exactly one of BARI_PI_API_KEY or BARI_PI_DEVICE_TOKEN")
    topic_filter = os.getenv(
        "BARI_PI_MQTT_TOPIC_FILTER", "bari/v1/observations/+/+"
    ).strip()
    if device_token and "+" in topic_filter:
        raise RuntimeError("device-token mode requires an exact single-asset BARI_PI_MQTT_TOPIC_FILTER")
    api_sink = HttpObservationSink(
        base_url=_required("BARI_PI_API_BASE_URL"),
        api_key=api_key,
        device_token=device_token,
        timeout_seconds=_float("BARI_PI_API_TIMEOUT_SECONDS", 5.0, 1.0, 10.0),
    )
    username = os.getenv("BARI_PI_MQTT_USERNAME")
    password = os.getenv("BARI_PI_MQTT_PASSWORD")
    if (username is None) != (password is None):
        raise RuntimeError("BARI_PI_MQTT_USERNAME and BARI_PI_MQTT_PASSWORD must be configured together")

    outbox_path = _required("BARI_PI_EDGE_OUTBOX_PATH")
    max_events = _integer("BARI_PI_EDGE_OUTBOX_MAX_EVENTS", 100_000, 1, 1_000_000)
    batch_size = _integer("BARI_PI_EDGE_FLUSH_BATCH_SIZE", 10, 1, 10)
    max_attempts = _integer("BARI_PI_EDGE_FLUSH_MAX_ATTEMPTS", 8, 1, 20)
    flush_interval = _float("BARI_PI_EDGE_FLUSH_INTERVAL_SECONDS", 5.0, 0.5, 3600.0)
    host = _required("BARI_PI_MQTT_HOST")
    ca_certs = _required("BARI_PI_MQTT_CA_CERTS")
    client_id = _required("BARI_PI_MQTT_CLIENT_ID")
    port = _integer("BARI_PI_MQTT_PORT", 8883, 1, 65535)
    qos = _integer("BARI_PI_MQTT_QOS", 1, 1, 2)
    keepalive = _integer("BARI_PI_MQTT_KEEPALIVE", 60, 10, 3600)

    with DurableObservationOutbox(outbox_path, max_events=max_events) as outbox:
        gateway = MQTTObservationGateway(
            outbox.enqueue,
            require_asset_id=bool(device_token),
        )
        subscriber = PahoMQTTEdgeSubscriber(
            host=host,
            port=port,
            client_id=client_id,
            ca_certs=ca_certs,
            certfile=os.getenv("BARI_PI_MQTT_CLIENT_CERT"),
            keyfile=os.getenv("BARI_PI_MQTT_CLIENT_KEY"),
            username=username,
            password=password,
            qos=qos,
            keepalive=keepalive,
            topic_filter=topic_filter,
            outbox=outbox,
            gateway=gateway,
            logger=logger,
        )
        stop = threading.Event()

        def flush_loop() -> None:
            while not stop.is_set():
                try:
                    report = outbox.flush(
                        api_sink,
                        batch_size=batch_size,
                        max_attempts=max_attempts,
                    )
                    if report.attempted:
                        logger.info(
                            "edge outbox flush attempted=%d delivered=%d retried=%d dead_lettered=%d pending=%d dead_letters=%d",
                            report.attempted, report.delivered, report.retried,
                            report.dead_lettered, report.pending, report.dead_letter_count,
                        )
                except Exception as exc:
                    logger.error("edge outbox flush failed (%s)", type(exc).__name__)
                stop.wait(flush_interval)

        flusher = threading.Thread(
            target=flush_loop, name="bari-pi-outbox-flusher", daemon=False
        )
        flusher.start()

        def request_stop(_signum=None, _frame=None) -> None:
            if not stop.is_set():
                logger.info("BARI PI edge gateway stopping")
                stop.set()
                subscriber.disconnect()

        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)
        logger.info("BARI PI edge gateway starting with TLS and durable local buffering")
        try:
            subscriber.run_forever()
        except KeyboardInterrupt:
            request_stop()
        finally:
            request_stop()
            # One in-flight HTTP request per outbox record is bounded to 10s,
            # and the runner bounds the flush batch to ten records.
            flusher.join()
            snapshot = subscriber.snapshot()
            status = outbox.status()
            logger.info(
                "edge gateway stopped received=%d persisted=%d duplicates=%d acked=%d ack_failures=%d processing_failures=%d pending=%d dead_letters=%d",
                snapshot.messages_received, snapshot.observations_persisted,
                snapshot.duplicate_observations, snapshot.acknowledgements_sent,
                snapshot.acknowledgement_failures, snapshot.processing_failures,
                status["pending_count"], status["dead_letter_count"],
            )

