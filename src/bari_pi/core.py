"""Validated event contracts and fail-closed policy controls."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
import hashlib
import json
import math
import uuid


class Domain(StrEnum):
    ROBOTICS = "robotics"
    TELECOM = "telecom"
    FACILITIES = "facilities"


class ActionClass(StrEnum):
    OBSERVE = "observe"
    RECOMMEND = "recommend"
    CONSEQUENTIAL = "consequential"


@dataclass(frozen=True)
class Observation:
    event_id: str
    domain: Domain
    source_id: str
    metric: str
    value: float
    unit: str
    observed_at: datetime
    quality: float = 1.0
    asset_id: str | None = None

    def validate(self) -> None:
        if (
            not isinstance(self.event_id, str) or not self.event_id.strip() or len(self.event_id) > 128
            or not isinstance(self.source_id, str) or not self.source_id.strip() or len(self.source_id) > 128
        ):
            raise ValueError("event_id and source_id are required and bounded to 128 characters")
        if (
            not isinstance(self.metric, str) or not self.metric.strip() or len(self.metric) > 128
            or not isinstance(self.unit, str) or not self.unit.strip() or len(self.unit) > 32
        ):
            raise ValueError("metric and unit are required and must be bounded")
        if isinstance(self.value, bool) or not isinstance(self.value, (int, float)):
            raise ValueError("value must be numeric")
        if not math.isfinite(float(self.value)):
            raise ValueError("value must be finite")
        if (
            isinstance(self.quality, bool)
            or not isinstance(self.quality, (int, float))
            or not math.isfinite(float(self.quality))
            or not 0.0 <= float(self.quality) <= 1.0
        ):
            raise ValueError("quality must be finite and between 0 and 1")
        if self.asset_id is not None:
            if not isinstance(self.asset_id, str) or len(self.asset_id) != 36:
                raise ValueError("asset_id must be a UUID string when provided")
            try:
                if str(uuid.UUID(self.asset_id)) != self.asset_id.lower():
                    raise ValueError("asset_id must use canonical UUID formatting")
            except ValueError as exc:
                raise ValueError("asset_id must be a UUID string when provided") from exc
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("observed_at must be timezone-aware")


@dataclass(frozen=True)
class Approval:
    approval_id: str
    action: str
    target_id: str
    approved_by: str
    expires_at: datetime


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    action: str
    target_id: str
    audit_digest: str


def _digest(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class PolicyEngine:
    """Deterministic policy gate. Never delegates authorization to an AI model."""

    def decide(
        self,
        action: str,
        target_id: str,
        action_class: ActionClass,
        approval: Approval | None = None,
        now: datetime | None = None,
    ) -> Decision:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("policy evaluation time must be timezone-aware")
        if not action.strip() or not target_id.strip():
            raise ValueError("action and target_id are required")

        allowed = action_class != ActionClass.CONSEQUENTIAL
        reason = "non-consequential simulation action"

        if action_class == ActionClass.CONSEQUENTIAL:
            expiry_is_aware = bool(
                approval
                and approval.expires_at.tzinfo is not None
                and approval.expires_at.utcoffset() is not None
            )
            allowed = bool(
                approval
                and approval.approval_id.strip()
                and approval.approved_by.strip()
                and approval.action == action
                and approval.target_id == target_id
                and expiry_is_aware
                and current < approval.expires_at
            )
            reason = "exact-scope approval accepted" if allowed else "approval missing, expired, or scope mismatch"

        payload = {
            "allowed": allowed,
            "reason": reason,
            "action": action,
            "target_id": target_id,
            "evaluated_at": current.isoformat(),
        }
        return Decision(allowed, reason, action, target_id, _digest(payload))


class SimulationExecutor:
    """In-memory-only executor. Deliberately has no hardware/network adapter."""

    def __init__(self) -> None:
        self.executed: list[dict[str, str]] = []

    def execute(self, decision: Decision) -> dict[str, str]:
        if not decision.allowed:
            raise PermissionError(decision.reason)
        record = {
            "action": decision.action,
            "target_id": decision.target_id,
            "audit_digest": decision.audit_digest,
            "execution": "SIMULATED",
        }
        self.executed.append(record)
        return record
