"""Vendor-neutral computer-vision finding evaluation for BARI PI.

This module consumes detector outputs; it does not load images or execute a
trained object-detection model. Detector inference is an injected integration
boundary. Rules turn validated detections into explainable inspection findings.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
import math

from .core import Domain


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"
    UNCLASSIFIED = "unclassified"


class InspectionRisk(StrEnum):
    NORMAL = "normal"
    WARNING = "warning"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class BoundingBox:
    x_min: float
    y_min: float
    x_max: float
    y_max: float

    def validate(self) -> None:
        coords = (self.x_min, self.y_min, self.x_max, self.y_max)
        if not all(math.isfinite(value) for value in coords):
            raise ValueError("bounding box coordinates must be finite")
        if any(value < 0 or value > 1 for value in coords):
            raise ValueError("bounding box coordinates must be normalized to 0..1")
        if self.x_min >= self.x_max or self.y_min >= self.y_max:
            raise ValueError("bounding box minimum coordinates must be below maximum coordinates")


@dataclass(frozen=True)
class Detection:
    label: str
    confidence: float
    bounding_box: BoundingBox

    def validate(self) -> None:
        if not self.label.strip() or len(self.label) > 96:
            raise ValueError("detection label is required and must be at most 96 characters")
        if not math.isfinite(self.confidence) or not 0 <= self.confidence <= 1:
            raise ValueError("detection confidence must be finite and between 0 and 1")
        self.bounding_box.validate()


@dataclass(frozen=True)
class InspectionFrame:
    frame_id: str
    domain: Domain
    source_id: str
    captured_at: datetime
    image_width: int
    image_height: int
    model_id: str
    model_version: str
    detections: tuple[Detection, ...]

    def validate(self) -> None:
        if not self.frame_id.strip() or len(self.frame_id) > 128:
            raise ValueError("frame_id is required and must be at most 128 characters")
        if not self.source_id.strip() or len(self.source_id) > 128:
            raise ValueError("source_id is required and must be at most 128 characters")
        if not self.model_id.strip() or len(self.model_id) > 128:
            raise ValueError("model_id is required and must be at most 128 characters")
        if not self.model_version.strip() or len(self.model_version) > 64:
            raise ValueError("model_version is required and must be at most 64 characters")
        if not 1 <= self.image_width <= 20_000 or not 1 <= self.image_height <= 20_000:
            raise ValueError("image dimensions must be between 1 and 20000 pixels")
        if self.captured_at.tzinfo is None or self.captured_at.utcoffset() is None:
            raise ValueError("captured_at must be timezone-aware")
        if len(self.detections) > 500:
            raise ValueError("at most 500 detections are allowed per frame")
        for detection in self.detections:
            detection.validate()


@dataclass(frozen=True)
class InspectionFinding:
    label: str
    confidence: float
    severity: Severity
    recommendation: str
    bounding_box: BoundingBox


@dataclass(frozen=True)
class InspectionResult:
    frame_id: str
    domain: str
    source_id: str
    model_id: str
    model_version: str
    risk: InspectionRisk
    findings: tuple[InspectionFinding, ...]
    evaluated_at: datetime
    explanation: str


@dataclass(frozen=True)
class FindingRule:
    minimum_confidence: float
    severity: Severity
    recommendation: str


RULES: dict[tuple[Domain, str], FindingRule] = {
    (Domain.TELECOM, "corrosion"): FindingRule(
        0.65, Severity.WARNING,
        "Create a human-reviewed corrosion inspection and assess the affected structure.",
    ),
    (Domain.TELECOM, "damaged_cable"): FindingRule(
        0.65, Severity.CRITICAL,
        "Escalate for qualified cable inspection; do not infer serviceability from the image alone.",
    ),
    (Domain.TELECOM, "missing_hardware"): FindingRule(
        0.70, Severity.CRITICAL,
        "Verify the missing component against the approved site bill of materials.",
    ),
    (Domain.TELECOM, "antenna_misalignment"): FindingRule(
        0.65, Severity.WARNING,
        "Request an RF/field-engineering alignment assessment before any adjustment.",
    ),
    (Domain.TELECOM, "vegetation_encroachment"): FindingRule(
        0.70, Severity.WARNING,
        "Review site clearance and access requirements with the authorized field team.",
    ),
    (Domain.FACILITIES, "hot_spot"): FindingRule(
        0.70, Severity.CRITICAL,
        "Verify the suspected hot spot with calibrated thermal instrumentation and site procedures.",
    ),
    (Domain.FACILITIES, "smoke"): FindingRule(
        0.45, Severity.CRITICAL,
        "Follow the facility fire/life-safety response procedure and qualified human assessment.",
    ),
    (Domain.FACILITIES, "water_leak"): FindingRule(
        0.60, Severity.CRITICAL,
        "Escalate for facility inspection and protect electrical assets under approved procedures.",
    ),
    (Domain.FACILITIES, "blocked_vent"): FindingRule(
        0.65, Severity.WARNING,
        "Review airflow obstruction and cooling distribution with facilities operations.",
    ),
    (Domain.FACILITIES, "door_open"): FindingRule(
        0.80, Severity.WARNING,
        "Verify physical access status against the facility access-control and visitor logs.",
    ),
    (Domain.ROBOTICS, "person_in_restricted_zone"): FindingRule(
        0.60, Severity.CRITICAL,
        "Treat as a potential safety-zone incursion; defer to independent safety sensors and stop controls.",
    ),
    (Domain.ROBOTICS, "obstacle"): FindingRule(
        0.60, Severity.WARNING,
        "Re-evaluate the simulated route and require onboard obstacle-safety systems before motion.",
    ),
    (Domain.ROBOTICS, "wheel_damage"): FindingRule(
        0.70, Severity.WARNING,
        "Request a supervised robot maintenance inspection before mission dispatch.",
    ),
    (Domain.ROBOTICS, "localization_marker_missing"): FindingRule(
        0.70, Severity.WARNING,
        "Verify localization infrastructure and navigation confidence before mission planning.",
    ),
}


def evaluate_inspection(
    frame: InspectionFrame,
    *,
    minimum_confidence: float = 0.40,
    evaluated_at: datetime | None = None,
) -> InspectionResult:
    """Convert validated model detections into domain-specific findings."""
    frame.validate()
    if not math.isfinite(minimum_confidence) or not 0 <= minimum_confidence <= 1:
        raise ValueError("minimum_confidence must be finite and between 0 and 1")
    evaluation_time = evaluated_at or datetime.now().astimezone()
    if evaluation_time.tzinfo is None or evaluation_time.utcoffset() is None:
        raise ValueError("evaluated_at must be timezone-aware")

    findings: list[InspectionFinding] = []
    for detection in frame.detections:
        if detection.confidence < minimum_confidence:
            continue
        rule = RULES.get((frame.domain, detection.label))
        if rule is None:
            findings.append(InspectionFinding(
                label=detection.label,
                confidence=detection.confidence,
                severity=Severity.UNCLASSIFIED,
                recommendation="No configured domain rule; request human review and do not infer a safe condition.",
                bounding_box=detection.bounding_box,
            ))
            continue
        if detection.confidence < rule.minimum_confidence:
            continue
        findings.append(InspectionFinding(
            label=detection.label,
            confidence=detection.confidence,
            severity=rule.severity,
            recommendation=rule.recommendation,
            bounding_box=detection.bounding_box,
        ))

    if any(item.severity == Severity.CRITICAL for item in findings):
        risk = InspectionRisk.CRITICAL
        explanation = "One or more critical inspection findings require qualified human review."
    elif any(item.severity == Severity.WARNING for item in findings):
        risk = InspectionRisk.WARNING
        explanation = "One or more warning findings require human review."
    elif any(item.severity == Severity.UNCLASSIFIED for item in findings):
        risk = InspectionRisk.UNKNOWN
        explanation = "Unclassified detections were found; no safe-state conclusion is available."
    else:
        risk = InspectionRisk.NORMAL
        explanation = "No configured finding exceeded its confidence threshold; this is not proof of a safe asset."

    return InspectionResult(
        frame_id=frame.frame_id,
        domain=frame.domain.value,
        source_id=frame.source_id,
        model_id=frame.model_id,
        model_version=frame.model_version,
        risk=risk,
        findings=tuple(findings),
        evaluated_at=evaluation_time,
        explanation=explanation,
    )
