"""Broker-independent MQTT observation adapter for BARI PI.

An MQTT client's on_message callback can pass topic and payload to ingest().
No broker connection or device credentials are created by this module.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime
import json
import math
import threading
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .core import Domain, Observation


class MQTTContractError(ValueError):
    """Raised when a topic or payload violates the BARI observation contract."""


class DuplicateEventError(MQTTContractError):
    """Raised when an event identifier was already accepted by this gateway."""


class HttpObservationSink:
    """Forward normalized observations with admin-key or scoped device-token auth.

    HTTPS is required except for explicit loopback development URLs. Exactly one
    credential is sent in an HTTP header, never in the URL or request body.
    Device-token mode requires a canonical asset UUID and uses the scoped API route.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        timeout_seconds: float = 5.0,
        *,
        device_token: str | None = None,
    ):
        parts = urlsplit(base_url)
        if parts.scheme not in {"https", "http"} or not parts.netloc:
            raise ValueError("base_url must be an absolute HTTP(S) URL")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("base_url cannot contain credentials, query or fragment")
        loopback = parts.hostname in {"localhost", "127.0.0.1", "::1"}
        if parts.scheme != "https" and not loopback:
            raise ValueError("HTTPS is required except for loopback development")
        has_api_key = isinstance(api_key, str) and bool(api_key.strip())
        has_device_token = isinstance(device_token, str) and bool(device_token.strip())
        if has_api_key == has_device_token:
            raise ValueError("configure exactly one of api_key or device_token")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be a positive finite number")
        self.device_scoped = has_device_token
        self.endpoint = base_url.rstrip("/") + (
            "/v1/device-observations" if self.device_scoped else "/v1/observations"
        )
        self.auth_header = (
            {"X-Device-Token": device_token}
            if self.device_scoped
            else {"X-API-Key": api_key}
        )
        self.timeout_seconds = timeout_seconds

    def __call__(self, observation: Observation) -> None:
        observation.validate()
        if self.device_scoped and observation.asset_id is None:
            raise ValueError("device-scoped forwarding requires a canonical asset_id")
        payload = {
            "event_id": observation.event_id,
            "domain": observation.domain.value,
            "source_id": observation.source_id,
            "metric": observation.metric,
            "value": observation.value,
            "unit": observation.unit,
            "observed_at": observation.observed_at.isoformat(),
            "quality": observation.quality,
        }
        if observation.asset_id is not None:
            payload["asset_id"] = observation.asset_id
        request = Request(
            self.endpoint,
            data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                **self.auth_header,
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                if response.status not in {200, 201}:
                    raise RuntimeError(f"BARI PI API returned unexpected status {response.status}")
        except HTTPError as exc:
            if exc.code == 409:
                raise DuplicateEventError("event already exists in the BARI PI API") from exc
            raise RuntimeError(f"BARI PI API rejected observation with HTTP {exc.code}") from exc
        except URLError as exc:
            raise RuntimeError("unable to deliver observation to BARI PI API") from exc


class MQTTObservationGateway:
    """Validate MQTT observations and forward them to an injected sink."""

    REQUIRED_FIELDS = {
        "schema_version",
        "event_id",
        "domain",
        "source_id",
        "metric",
        "value",
        "unit",
        "observed_at",
    }
    OPTIONAL_FIELDS = {"quality", "asset_id"}

    def __init__(
        self,
        sink: Callable[[Observation], None],
        *,
        topic_prefix: str = "bari/v1/observations",
        max_payload_bytes: int = 16_384,
        deduplication_capacity: int = 10_000,
        require_asset_id: bool = False,
    ):
        if not callable(sink):
            raise ValueError("sink must be callable")
        if not topic_prefix or "+" in topic_prefix or "#" in topic_prefix:
            raise ValueError("topic_prefix must be a concrete MQTT topic prefix")
        if max_payload_bytes < 256:
            raise ValueError("max_payload_bytes must be at least 256")
        if deduplication_capacity < 1:
            raise ValueError("deduplication_capacity must be positive")
        if not isinstance(require_asset_id, bool):
            raise ValueError("require_asset_id must be boolean")
        self.require_asset_id = require_asset_id
        self.sink = sink
        self.topic_prefix = topic_prefix.rstrip("/")
        self.max_payload_bytes = max_payload_bytes
        self.deduplication_capacity = deduplication_capacity
        self._seen: set[str] = set()
        self._inflight: set[str] = set()
        self._recent: deque[str] = deque()
        self._lock = threading.Lock()

    def _parse_topic(self, topic: str) -> tuple[Domain, str]:
        parts = topic.split("/")
        prefix_parts = self.topic_prefix.split("/")
        if len(parts) != len(prefix_parts) + 2 or parts[:len(prefix_parts)] != prefix_parts:
            raise MQTTContractError("topic must be <prefix>/<domain>/<source_id>")
        try:
            domain = Domain(parts[-2])
        except ValueError as exc:
            raise MQTTContractError("topic contains an unsupported domain") from exc
        source_id = parts[-1]
        if not source_id or len(source_id) > 128 or any(ch in source_id for ch in "+#"):
            raise MQTTContractError("topic source_id is invalid")
        return domain, source_id

    def parse(self, topic: str, payload: bytes | bytearray | str) -> Observation:
        """Validate a message without forwarding or mutating duplicate state."""
        topic_domain, topic_source = self._parse_topic(topic)
        if isinstance(payload, str):
            encoded = payload.encode("utf-8")
        elif isinstance(payload, (bytes, bytearray)):
            encoded = bytes(payload)
        else:
            raise MQTTContractError("payload must be UTF-8 text or bytes")
        if not encoded or len(encoded) > self.max_payload_bytes:
            raise MQTTContractError("payload is empty or exceeds the configured size limit")
        try:
            data = json.loads(encoded.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MQTTContractError("payload must be valid UTF-8 JSON") from exc
        if not isinstance(data, dict):
            raise MQTTContractError("payload must be a JSON object")

        keys = set(data)
        missing = self.REQUIRED_FIELDS - keys
        unknown = keys - self.REQUIRED_FIELDS - self.OPTIONAL_FIELDS
        if missing:
            raise MQTTContractError(f"payload is missing required fields: {sorted(missing)}")
        if unknown:
            raise MQTTContractError(f"payload contains unsupported fields: {sorted(unknown)}")
        if type(data["schema_version"]) is not int or data["schema_version"] != 1:
            raise MQTTContractError("unsupported observation schema_version")
        if not isinstance(data["domain"], str):
            raise MQTTContractError("domain must be a string")
        for field, max_length in (
            ("event_id", 128),
            ("source_id", 128),
            ("metric", 128),
            ("unit", 32),
            ("observed_at", 64),
        ):
            field_value = data[field]
            if not isinstance(field_value, str) or not field_value.strip():
                raise MQTTContractError(f"{field} must be a non-empty string")
            if len(field_value) > max_length:
                raise MQTTContractError(f"{field} exceeds the configured length limit")
        if isinstance(data["value"], bool) or isinstance(data.get("quality", 1.0), bool):
            raise MQTTContractError("value and quality must be numeric, not boolean")
        try:
            domain = Domain(data["domain"])
            observed_at = datetime.fromisoformat(data["observed_at"].replace("Z", "+00:00"))
            value = float(data["value"])
            quality = float(data.get("quality", 1.0))
        except (TypeError, ValueError) as exc:
            raise MQTTContractError("payload contains an invalid domain, timestamp or number") from exc
        if not math.isfinite(value) or not math.isfinite(quality):
            raise MQTTContractError("observation numbers must be finite")

        event = Observation(
            event_id=data["event_id"],
            domain=domain,
            source_id=data["source_id"],
            metric=data["metric"],
            value=value,
            unit=data["unit"],
            observed_at=observed_at,
            quality=quality,
            asset_id=data.get("asset_id"),
        )
        try:
            event.validate()
        except (AttributeError, ValueError) as exc:
            raise MQTTContractError(str(exc)) from exc
        if self.require_asset_id and event.asset_id is None:
            raise MQTTContractError("asset_id is required for device-scoped MQTT ingestion")
        if event.domain != topic_domain or event.source_id != topic_source:
            raise MQTTContractError("topic domain/source_id must match the payload")
        return event

    def ingest(self, topic: str, payload: bytes | bytearray | str) -> Observation:
        """Validate, forward, then remember an event in the process-local cache."""
        event = self.parse(topic, payload)
        with self._lock:
            if event.event_id in self._seen or event.event_id in self._inflight:
                raise DuplicateEventError("event_id was already accepted or is being forwarded")
            self._inflight.add(event.event_id)

        try:
            self.sink(event)
        except Exception:
            with self._lock:
                self._inflight.discard(event.event_id)
            raise

        with self._lock:
            self._inflight.discard(event.event_id)
            self._seen.add(event.event_id)
            self._recent.append(event.event_id)
            while len(self._recent) > self.deduplication_capacity:
                expired = self._recent.popleft()
                self._seen.discard(expired)
        return event
