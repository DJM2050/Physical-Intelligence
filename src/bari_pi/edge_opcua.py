"""Read-only OPC UA edge collector for BARI Physical Intelligence.

The adapter reads explicitly configured Variable nodes over an authenticated,
encrypted OPC UA channel. It contains no browse-and-write workflow, method call,
or control path. Valid readings are durably buffered before HTTPS forwarding.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import os
import math
from pathlib import Path
import re
import uuid
from typing import Any, Callable
from urllib.parse import urlsplit

from .core import Domain, Observation
from .outbox import DurableObservationOutbox


_NODE_ID = re.compile(
    r"^(?:(?:ns=[0-9]{1,5}|nsu=[^;\s]{1,256});)?"
    r"(?:i=([0-9]{1,10})|s=([A-Za-z0-9_.:/-]{1,128})|"
    r"g=([0-9a-fA-F-]{36})|b=([A-Za-z0-9+/=]{1,128}))$"
)


@dataclass(frozen=True)
class OpcUaNodeMapping:
    """A reviewed mapping from one OPC UA Variable NodeId to one BARI metric."""

    node_id: str
    domain: Domain
    source_id: str
    metric: str
    unit: str
    quality: float = 1.0
    minimum_value: float | None = None
    maximum_value: float | None = None
    asset_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.node_id, str) or not _NODE_ID.fullmatch(self.node_id):
            raise ValueError("node_id must be an explicit bounded OPC UA NodeId")
        if not isinstance(self.domain, Domain):
            raise ValueError("domain must be a supported BARI domain")
        for field, value, maximum in (
            ("source_id", self.source_id, 128),
            ("metric", self.metric, 128),
            ("unit", self.unit, 32),
        ):
            if not isinstance(value, str) or not value.strip() or len(value) > maximum:
                raise ValueError(f"{field} must be a non-empty string up to {maximum} characters")
        if (
            isinstance(self.quality, bool)
            or not isinstance(self.quality, (int, float))
            or not math.isfinite(float(self.quality))
            or not 0.0 <= float(self.quality) <= 1.0
        ):
            raise ValueError("quality must be finite and between 0 and 1")
        object.__setattr__(self, "quality", float(self.quality))
        for field, value in (("minimum_value", self.minimum_value), ("maximum_value", self.maximum_value)):
            if value is not None:
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                    raise ValueError(f"{field} must be a finite number when configured")
                object.__setattr__(self, field, float(value))
        if (
            self.minimum_value is not None
            and self.maximum_value is not None
            and self.minimum_value > self.maximum_value
        ):
            raise ValueError("minimum_value cannot exceed maximum_value")
        if self.asset_id is not None:
            try:
                if str(uuid.UUID(self.asset_id)) != self.asset_id.lower():
                    raise ValueError("asset_id must use canonical UUID formatting")
            except (TypeError, ValueError) as exc:
                raise ValueError("asset_id must be a UUID string when provided") from exc


@dataclass(frozen=True)
class OpcUaCollectionReport:
    nodes_configured: int
    observations_read: int
    observations_persisted: int
    duplicates: int
    rejected: int
    failure_types: tuple[str, ...]


class OpcUaReadOnlyCollector:
    """Read configured OPC UA variables and commit them to a durable local outbox."""

    def __init__(
        self,
        *,
        endpoint: str,
        client_certificate: str,
        client_private_key: str,
        trusted_server_certificate: str,
        client_application_uri: str,
        node_mappings: list[OpcUaNodeMapping] | tuple[OpcUaNodeMapping, ...],
        outbox: DurableObservationOutbox,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:
        parts = urlsplit(endpoint)
        if (
            parts.scheme != "opc.tcp"
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
            or parts.port is None
            or not 1 <= parts.port <= 65535
        ):
            raise ValueError("endpoint must be an absolute opc.tcp://host:port URL without credentials")
        if not isinstance(node_mappings, (list, tuple)) or not 1 <= len(node_mappings) <= 100:
            raise ValueError("node_mappings must contain between 1 and 100 explicit entries")
        if any(not isinstance(item, OpcUaNodeMapping) for item in node_mappings):
            raise ValueError("every node mapping must be an OpcUaNodeMapping")
        node_ids = [item.node_id for item in node_mappings]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("node mappings must not contain duplicate NodeIds")
        if not isinstance(outbox, DurableObservationOutbox):
            raise ValueError("outbox must be a DurableObservationOutbox")

        if (
            not isinstance(client_application_uri, str)
            or not client_application_uri.startswith("urn:")
            or len(client_application_uri) > 256
            or any(character.isspace() for character in client_application_uri)
        ):
            raise ValueError("client_application_uri must be a bounded non-empty URN")

        cert_paths = []
        for label, raw_path in (
            ("client_certificate", client_certificate),
            ("client_private_key", client_private_key),
            ("trusted_server_certificate", trusted_server_certificate),
        ):
            if not isinstance(raw_path, str) or not raw_path.strip():
                raise ValueError(f"{label} is required; insecure/anonymous mode is disabled")
            path = Path(raw_path).expanduser()
            if not path.is_file() or not path.exists():
                raise ValueError(f"{label} must reference an existing local file")
            if label == "client_private_key" and os.name == "posix":
                # Refuse group/world-readable private keys; service operators
                # must provision the key as owner-only (mode 0600 or stricter).
                if path.stat().st_mode & 0o077:
                    raise ValueError("client_private_key must not be readable or writable by group/other")
            resolved = str(path.resolve())
            if "," in resolved:
                raise ValueError(f"{label} path cannot contain a comma")
            cert_paths.append(resolved)

        self.endpoint = endpoint
        self.client_certificate, self.client_private_key, self.trusted_server_certificate = cert_paths
        self.client_application_uri = client_application_uri
        self.node_mappings = tuple(node_mappings)
        self.outbox = outbox
        self.client_factory = client_factory

    def _make_client(self):
        if self.client_factory is not None:
            return self.client_factory(url=self.endpoint)
        try:
            from asyncua import Client
        except ImportError as exc:
            raise RuntimeError("Install the optional [edge-opcua] extra to use the OPC UA collector") from exc
        return Client(url=self.endpoint)

    async def _resolve_node(self, client: Any, configured_node_id: str):
        """Resolve namespace-URI NodeIds against the connected server's namespace table."""
        if configured_node_id.startswith("nsu="):
            namespace_part, separator, identifier_part = configured_node_id.partition(";")
            namespace_uri = namespace_part[4:]
            if not separator or not namespace_uri or not identifier_part:
                raise ValueError("namespace-URI NodeId is malformed")
            namespace_index = await client.get_namespace_index(namespace_uri)
            if type(namespace_index) is not int or not 0 <= namespace_index <= 65535:
                raise ValueError("OPC UA server returned an invalid namespace index")
            resolved_node_id = f"ns={namespace_index};{identifier_part}"
        else:
            resolved_node_id = configured_node_id
        return client.get_node_from_string(resolved_node_id)

    async def collect_once(self) -> OpcUaCollectionReport:
        """Read one bounded pass; source timestamps and local commit are mandatory."""
        client = self._make_client()
        # The client certificate must contain this exact URI in its URI SAN.
        # Setting the application URI explicitly avoids asyncua's demo default.
        client.application_uri = self.client_application_uri
        security_string = (
            "Basic256Sha256,SignAndEncrypt,"
            f"{self.client_certificate},{self.client_private_key},{self.trusted_server_certificate}"
        )
        await client.set_security_string(security_string)

        persisted = duplicates = rejected = observations_read = 0
        failure_types: list[str] = []
        async with client:
            for mapping in self.node_mappings:
                try:
                    node = await self._resolve_node(client, mapping.node_id)
                    data_value = await node.read_data_value()
                    status_code = getattr(data_value, "StatusCode", None)
                    is_good = getattr(status_code, "is_good", None)
                    if not callable(is_good) or not is_good():
                        raise ValueError("OPC UA source value does not have a Good status code")
                    variant = getattr(data_value, "Value", None)
                    if variant is None:
                        raise ValueError("OPC UA value is missing")
                    value = getattr(variant, "Value", None)
                    if isinstance(value, bool) or not isinstance(value, (int, float)):
                        raise ValueError("OPC UA value must be a scalar numeric measurement")
                    numeric = float(value)
                    if not math.isfinite(numeric):
                        raise ValueError("OPC UA value must be finite")
                    if mapping.minimum_value is not None and numeric < mapping.minimum_value:
                        raise ValueError("OPC UA value is below the configured engineering range")
                    if mapping.maximum_value is not None and numeric > mapping.maximum_value:
                        raise ValueError("OPC UA value is above the configured engineering range")

                    source_timestamp = getattr(data_value, "SourceTimestamp", None)
                    if not isinstance(source_timestamp, datetime):
                        raise ValueError("OPC UA source timestamp is required")
                    if source_timestamp.tzinfo is None or source_timestamp.utcoffset() is None:
                        raise ValueError("OPC UA source timestamp must be timezone-aware")
                    observed_at = source_timestamp.astimezone(timezone.utc)

                    # Stable event identity enables exact retries after a lost
                    # acknowledgement while changed content for the same source
                    # timestamp is surfaced as an outbox conflict.
                    identity = (
                        f"{mapping.domain.value}|{mapping.source_id}|{mapping.node_id}|"
                        f"{observed_at.isoformat()}"
                    )
                    event_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:40]
                    observation = Observation(
                        event_id=event_id,
                        domain=mapping.domain,
                        source_id=mapping.source_id,
                        metric=mapping.metric,
                        value=numeric,
                        unit=mapping.unit,
                        observed_at=observed_at,
                        quality=mapping.quality,
                        asset_id=mapping.asset_id,
                    )
                    observation.validate()
                    observations_read += 1
                    if self.outbox.enqueue(observation):
                        persisted += 1
                    else:
                        duplicates += 1
                except Exception as exc:
                    rejected += 1
                    failure_types.append(type(exc).__name__)

        return OpcUaCollectionReport(
            nodes_configured=len(self.node_mappings),
            observations_read=observations_read,
            observations_persisted=persisted,
            duplicates=duplicates,
            rejected=rejected,
            failure_types=tuple(failure_types),
        )
