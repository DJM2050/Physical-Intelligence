"""Named synthetic scenarios spanning robotics, telecom and facilities."""
from __future__ import annotations

from datetime import datetime, timezone

from .core import Domain, Observation


SCENARIOS: dict[str, dict[str, tuple[float, str]]] = {
    "baseline": {
        "robotics": (82.0, "percent"),
        "telecom": (38.0, "celsius"),
        "facilities": (23.0, "celsius"),
    },
    "degraded": {
        "robotics": (18.0, "percent"),
        "telecom": (49.0, "celsius"),
        "facilities": (29.0, "celsius"),
    },
    "critical": {
        "robotics": (5.0, "percent"),
        "telecom": (61.0, "celsius"),
        "facilities": (35.0, "celsius"),
    },
}


def build_scenario(name: str, now: datetime | None = None) -> list[Observation]:
    """Create repeatable synthetic events; no real device or site data is read."""
    if name not in SCENARIOS:
        raise ValueError(f"unknown scenario: {name}")
    observed_at = now or datetime.now(timezone.utc)
    if observed_at.tzinfo is None or observed_at.utcoffset() is None:
        raise ValueError("scenario timestamp must be timezone-aware")

    values = SCENARIOS[name]
    return [
        Observation(
            event_id=f"scenario-{name}-{domain.value}-001",
            domain=domain,
            source_id=f"{domain.value}-sim-01",
            metric=metric,
            value=value,
            unit=unit,
            observed_at=observed_at,
        )
        for domain, metric in (
            (Domain.ROBOTICS, "battery"),
            (Domain.TELECOM, "cabinet_temperature"),
            (Domain.FACILITIES, "inlet_temperature"),
        )
        for value, unit in (values[domain.value],)
    ]
