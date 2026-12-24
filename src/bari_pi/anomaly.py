"""Robust, deterministic telemetry deviation analysis for asset digital twins.

This module identifies statistical outliers against a prior baseline. It is not
a trained predictive-maintenance model, calibrated alarm or safety function.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
from statistics import median
from typing import Sequence


@dataclass(frozen=True)
class TelemetryPoint:
    value: float
    observed_at: datetime

    def __post_init__(self) -> None:
        if isinstance(self.value, bool) or not isinstance(self.value, (int, float)):
            raise ValueError("telemetry value must be numeric and not boolean")
        if not math.isfinite(float(self.value)):
            raise ValueError("telemetry value must be finite")
        if not isinstance(self.observed_at, datetime):
            raise ValueError("observed_at must be a datetime")
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("observed_at must be timezone-aware")


@dataclass(frozen=True)
class AnomalyPoint:
    value: float
    observed_at: datetime
    score: float | None
    direction: str
    is_anomaly: bool
    reason: str


@dataclass(frozen=True)
class RobustAnomalyResult:
    baseline_count: int
    current_count: int
    minimum_baseline_samples: int
    threshold: float
    baseline_median: float | None
    robust_scale: float | None
    scale_method: str
    baseline_status: str
    anomaly_count: int
    points: tuple[AnomalyPoint, ...]


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("percentile requires at least one value")
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def analyze_robust_anomalies(
    baseline: Sequence[TelemetryPoint],
    current: Sequence[TelemetryPoint],
    *,
    threshold: float = 3.5,
    minimum_baseline_samples: int = 10,
) -> RobustAnomalyResult:
    """Score current points using modified Z-scores based on median/MAD.

    When MAD is zero, IQR provides a robust fallback. A truly constant baseline
    yields a deterministic zero-variance rule: equal readings score 0, while a
    different value is flagged with a null numeric score and explicit reason.
    """
    if not isinstance(baseline, Sequence) or isinstance(baseline, (str, bytes)):
        raise ValueError("baseline must be a sequence of TelemetryPoint values")
    if not isinstance(current, Sequence) or isinstance(current, (str, bytes)):
        raise ValueError("current must be a sequence of TelemetryPoint values")
    if type(minimum_baseline_samples) is not int or not 3 <= minimum_baseline_samples <= 1000:
        raise ValueError("minimum_baseline_samples must be an integer from 3 to 1000")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise ValueError("threshold must be numeric and not boolean")
    if not math.isfinite(float(threshold)) or not 1.0 <= float(threshold) <= 10.0:
        raise ValueError("threshold must be finite and between 1 and 10")
    if len(baseline) > 20_000 or len(current) > 5_000:
        raise ValueError("telemetry analysis input exceeds bounded sample limits")
    if any(not isinstance(item, TelemetryPoint) for item in (*baseline, *current)):
        raise ValueError("all samples must be TelemetryPoint values")

    baseline_values = [float(item.value) for item in baseline]
    ordered_baseline = sorted(baseline_values)
    if len(ordered_baseline) < minimum_baseline_samples:
        return RobustAnomalyResult(
            baseline_count=len(ordered_baseline),
            current_count=len(current),
            minimum_baseline_samples=minimum_baseline_samples,
            threshold=float(threshold),
            baseline_median=None,
            robust_scale=None,
            scale_method="none",
            baseline_status="insufficient_baseline",
            anomaly_count=0,
            points=tuple(
                AnomalyPoint(
                    value=float(item.value),
                    observed_at=item.observed_at.astimezone(timezone.utc),
                    score=None,
                    direction="unknown",
                    is_anomaly=False,
                    reason="insufficient_baseline",
                )
                for item in sorted(current, key=lambda point: point.observed_at)
            ),
        )

    center = float(median(ordered_baseline))
    absolute_deviations = [abs(value - center) for value in ordered_baseline]
    mad = float(median(absolute_deviations))
    robust_scale = 1.4826 * mad
    scale_method = "mad"
    if robust_scale <= 1e-12:
        q1 = _percentile(ordered_baseline, 0.25)
        q3 = _percentile(ordered_baseline, 0.75)
        iqr_scale = (q3 - q1) / 1.349
        if iqr_scale > 1e-12:
            robust_scale = iqr_scale
            scale_method = "iqr"
        else:
            robust_scale = 0.0
            scale_method = "zero_variance"

    points: list[AnomalyPoint] = []
    for item in sorted(current, key=lambda point: point.observed_at):
        value = float(item.value)
        deviation = value - center
        if deviation > 0:
            direction = "high"
        elif deviation < 0:
            direction = "low"
        else:
            direction = "normal"

        if scale_method == "zero_variance":
            is_anomaly = deviation != 0.0
            score = None if is_anomaly else 0.0
            reason = "zero_variance_baseline_deviation" if is_anomaly else "within_constant_baseline"
        elif mad > 1e-12:
            score = 0.67448975 * deviation / mad
            is_anomaly = abs(score) >= float(threshold)
            reason = "robust_mad_threshold_exceeded" if is_anomaly else "within_robust_baseline"
        else:
            score = deviation / robust_scale
            is_anomaly = abs(score) >= float(threshold)
            reason = "robust_iqr_threshold_exceeded" if is_anomaly else "within_robust_baseline"

        points.append(AnomalyPoint(
            value=value,
            observed_at=item.observed_at.astimezone(timezone.utc),
            score=float(score) if score is not None else None,
            direction=direction,
            is_anomaly=is_anomaly,
            reason=reason,
        ))

    return RobustAnomalyResult(
        baseline_count=len(ordered_baseline),
        current_count=len(points),
        minimum_baseline_samples=minimum_baseline_samples,
        threshold=float(threshold),
        baseline_median=center,
        robust_scale=float(robust_scale),
        scale_method=scale_method,
        baseline_status="ready",
        anomaly_count=sum(1 for point in points if point.is_anomaly),
        points=tuple(points),
    )
