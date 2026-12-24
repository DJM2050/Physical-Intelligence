"""Environment-configured BARI PI read-only OPC UA edge collector service."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
import signal

from .core import Domain
from .edge_opcua import OpcUaNodeMapping, OpcUaReadOnlyCollector
from .mqtt_gateway import HttpObservationSink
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


def _load_mappings(path_value: str) -> list[OpcUaNodeMapping]:
    path = Path(path_value).expanduser()
    if not path.is_file() or path.stat().st_size > 65_536:
        raise RuntimeError("OPC UA node-map file must exist and be no larger than 64 KiB")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("OPC UA node-map file is not readable valid JSON") from exc
    if not isinstance(payload, list) or not 1 <= len(payload) <= 100:
        raise RuntimeError("OPC UA node-map must be a JSON array with 1 to 100 entries")
    mappings = []
    allowed = {
        "node_id", "domain", "source_id", "metric", "unit", "quality",
        "minimum_value", "maximum_value", "asset_id",
    }
    for index, item in enumerate(payload):
        if not isinstance(item, dict) or set(item) - allowed:
            raise RuntimeError(f"OPC UA node-map entry {index} has an invalid shape")
        try:
            mappings.append(
                OpcUaNodeMapping(
                    node_id=item["node_id"],
                    domain=Domain(item["domain"]),
                    source_id=item["source_id"],
                    metric=item["metric"],
                    unit=item["unit"],
                    quality=item.get("quality", 1.0),
                    minimum_value=item.get("minimum_value"),
                    maximum_value=item.get("maximum_value"),
                    asset_id=item.get("asset_id"),
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError(f"OPC UA node-map entry {index} is invalid ({type(exc).__name__})") from exc
    node_ids = [mapping.node_id for mapping in mappings]
    if len(node_ids) != len(set(node_ids)):
        raise RuntimeError("OPC UA node-map contains duplicate NodeIds")
    return mappings


def _validate_device_token_mappings(mappings: list[OpcUaNodeMapping]) -> None:
    """Fail closed unless device-token mappings share one canonical asset scope."""
    if not mappings or any(mapping.asset_id is None for mapping in mappings):
        raise RuntimeError("device-token mode requires asset_id on every OPC UA node mapping")
    scopes = {
        (mapping.asset_id, mapping.domain, mapping.source_id)
        for mapping in mappings
    }
    if len(scopes) != 1:
        raise RuntimeError(
            "device-token mode requires all OPC UA mappings to share one asset, domain and source_id"
        )


async def _serve(stop: asyncio.Event) -> None:
    logger = logging.getLogger("bari_pi.edge_opcua_runner")
    endpoint = _required("BARI_PI_OPCUA_ENDPOINT")
    mappings = _load_mappings(_required("BARI_PI_OPCUA_NODE_MAP_FILE"))
    collector_options = {
        "endpoint": endpoint,
        "client_certificate": _required("BARI_PI_OPCUA_CLIENT_CERTIFICATE"),
        "client_private_key": _required("BARI_PI_OPCUA_CLIENT_PRIVATE_KEY"),
        "trusted_server_certificate": _required("BARI_PI_OPCUA_TRUSTED_SERVER_CERTIFICATE"),
        "client_application_uri": _required("BARI_PI_OPCUA_CLIENT_APPLICATION_URI"),
        "node_mappings": mappings,
    }
    collector_timeout = _float("BARI_PI_OPCUA_POLL_INTERVAL_SECONDS", 15.0, 1.0, 3600.0)
    max_events = _integer("BARI_PI_OPCUA_OUTBOX_MAX_EVENTS", 100_000, 1, 1_000_000)
    batch_size = _integer("BARI_PI_OPCUA_FLUSH_BATCH_SIZE", 10, 1, 10)
    max_attempts = _integer("BARI_PI_OPCUA_FLUSH_MAX_ATTEMPTS", 8, 1, 20)
    api_key = os.getenv("BARI_PI_API_KEY", "").strip() or None
    device_token = os.getenv("BARI_PI_DEVICE_TOKEN", "").strip() or None
    if bool(api_key) == bool(device_token):
        raise RuntimeError("configure exactly one of BARI_PI_API_KEY or BARI_PI_DEVICE_TOKEN")
    if device_token:
        _validate_device_token_mappings(mappings)
    api_sink = HttpObservationSink(
        base_url=_required("BARI_PI_API_BASE_URL"),
        api_key=api_key,
        device_token=device_token,
        timeout_seconds=_float("BARI_PI_API_TIMEOUT_SECONDS", 5.0, 1.0, 10.0),
    )
    outbox_path = _required("BARI_PI_OPCUA_OUTBOX_PATH")

    with DurableObservationOutbox(outbox_path, max_events=max_events) as outbox:
        collector = OpcUaReadOnlyCollector(outbox=outbox, **collector_options)
        logger.info(
            "BARI PI OPC UA collector starting: secure read-only mode, configured_nodes=%d",
            len(mappings),
        )
        while not stop.is_set():
            try:
                result = await collector.collect_once()
                logger.info(
                    "OPC UA pass read=%d persisted=%d duplicates=%d rejected=%d",
                    result.observations_read, result.observations_persisted,
                    result.duplicates, result.rejected,
                )
                if result.failure_types:
                    logger.warning("OPC UA node failures by type=%s", dict(
                        (name, result.failure_types.count(name)) for name in set(result.failure_types)
                    ))
            except Exception as exc:
                logger.error("OPC UA collection pass failed (%s)", type(exc).__name__)
            try:
                report = await asyncio.to_thread(
                    outbox.flush,
                    api_sink,
                    batch_size=batch_size,
                    max_attempts=max_attempts,
                )
                if report.attempted:
                    logger.info(
                        "OPC UA outbox attempted=%d delivered=%d retried=%d dead_lettered=%d pending=%d",
                        report.attempted, report.delivered, report.retried,
                        report.dead_lettered, report.pending,
                    )
            except Exception as exc:
                logger.error("OPC UA outbox flush failed (%s)", type(exc).__name__)
            try:
                await asyncio.wait_for(stop.wait(), timeout=collector_timeout)
            except TimeoutError:
                pass
        # One final bounded drain helps avoid leaving a just-read event behind.
        final = await asyncio.to_thread(
            outbox.flush,
            api_sink,
            batch_size=batch_size,
            max_attempts=max_attempts,
        )
        logger.info(
            "OPC UA collector stopped pending=%d dead_letters=%d",
            final.pending, final.dead_letter_count,
        )


def main() -> None:
    logging.basicConfig(
        level=os.getenv("BARI_PI_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    stop = asyncio.Event()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    for signal_name in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signal_name, stop.set)
        except (NotImplementedError, RuntimeError):
            pass
    try:
        loop.run_until_complete(_serve(stop))
    finally:
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()


if __name__ == "__main__":
    main()
