"""Deterministic synthetic scenarios across BARI PI domains."""
from datetime import datetime, timezone
from .core import Domain, Observation


def demo_observations() -> list[Observation]:
    now = datetime.now(timezone.utc)
    return [
        Observation("evt-robot-001", Domain.ROBOTICS, "robot-sim-01", "battery", 72.0, "percent", now),
        Observation("evt-telecom-001", Domain.TELECOM, "site-sim-01", "cabinet_temperature", 39.5, "celsius", now),
        Observation("evt-facility-001", Domain.FACILITIES, "rack-sim-01", "inlet_temperature", 27.0, "celsius", now),
    ]
