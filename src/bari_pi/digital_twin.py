"""Domain-aware telemetry projection for the BARI PI digital-twin layer.

This module is deterministic rules-based state projection, not a trained AI
model and not a full 3D physics simulator.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum

from .core import Domain, Observation


class RiskLevel(StrEnum):
    NORMAL = "normal"
    WARNING = "warning"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class MetricRule:
    unit: str
    warning_at: float
    critical_at: float
    direction: str
    recommendation: str


@dataclass(frozen=True)
class TwinState:
    domain: str
    asset_id: str
    metric: str
    value: float
    unit: str
    risk_level: RiskLevel
    recommendation: str
    observed_at: datetime
    evaluated_at: datetime


RULES: dict[tuple[Domain, str], MetricRule] = {
    (Domain.ROBOTICS, "battery"): MetricRule(
        unit="percent",
        warning_at=25.0,
        critical_at=10.0,
        direction="low",
        recommendation="Review battery health and schedule a supervised recharge.",
    ),
    (Domain.TELECOM, "cabinet_temperature"): MetricRule(
        unit="celsius",
        warning_at=45.0,
        critical_at=55.0,
        direction="high",
        recommendation="Inspect site cooling, airflow and cabinet environmental alarms.",
    ),
    (Domain.FACILITIES, "inlet_temperature"): MetricRule(
        unit="celsius",
        warning_at=27.0,
        critical_at=32.0,
        direction="high",
        recommendation="Review rack inlet temperature, cooling distribution and sensor placement.",
    ),
}


class DigitalTwinProjector:
    """Projects validated observations into a conservative asset state view."""

    def project(self, observation: Observation, now: datetime | None = None) -> TwinState:
        observation.validate()
        evaluated_at = now or datetime.now(timezone.utc)
        if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
            raise ValueError("evaluation time must be timezone-aware")

        rule = RULES.get((observation.domain, observation.metric))
        if rule is None or observation.unit.casefold() != rule.unit.casefold():
            level = RiskLevel.UNKNOWN
            recommendation = "No configured rule for this metric/unit; do not infer a safe state."
        elif rule.direction == "high":
            if observation.value >= rule.critical_at:
                level = RiskLevel.CRITICAL
            elif observation.value >= rule.warning_at:
                level = RiskLevel.WARNING
            else:
                level = RiskLevel.NORMAL
            recommendation = rule.recommendation if level != RiskLevel.NORMAL else "No threshold alert; continue monitoring."
        else:
            if observation.value <= rule.critical_at:
                level = RiskLevel.CRITICAL
            elif observation.value <= rule.warning_at:
                level = RiskLevel.WARNING
            else:
                level = RiskLevel.NORMAL
            recommendation = rule.recommendation if level != RiskLevel.NORMAL else "No threshold alert; continue monitoring."

        return TwinState(
            domain=observation.domain.value,
            asset_id=observation.asset_id or observation.source_id,
            metric=observation.metric,
            value=float(observation.value),
            unit=observation.unit,
            risk_level=level,
            recommendation=recommendation,
            observed_at=observation.observed_at,
            evaluated_at=evaluated_at,
        )
