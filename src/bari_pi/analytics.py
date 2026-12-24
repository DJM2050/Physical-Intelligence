"""Bounded, explainable analytics for persisted BARI PI observations.

This module intentionally uses transparent robust statistics only. It does not
make control decisions, issue commands, or certify asset condition.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from statistics import median
from typing import Iterable


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("percentile requires at least one value")
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _as_utc(value: str | datetime) -> datetime:
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("observation timestamps must include a timezone offset")
    return parsed.astimezone(timezone.utc)


def detect_observation_anomalies(
    observations: Iterable[object],
    *,
    now: datetime,
    window_hours: int = 24,
    baseline_hours: int = 168,
    min_samples: int = 5,
    threshold: float = 3.5,
    min_quality: float = 0.5,
    limit: int = 100,
    truncated: bool = False,
) -> dict:
    """Compare recent observations to a prior per-asset robust baseline.

    Series identity is domain + source + metric + unit. Baseline and evaluation
    windows do not overlap. Low-quality readings and future timestamps are
    excluded. A zero-dispersion baseline yields a review finding without
    inventing a normalized score.
    """
    if not 1 <= window_hours <= 168 or not 24 <= baseline_hours <= 2160:
        raise ValueError("window and baseline hours are outside supported bounds")
    if not 3 <= min_samples <= 100 or not 1 <= limit <= 500:
        raise ValueError("sample count and result limit are outside supported bounds")
    if not math.isfinite(threshold) or not 2.0 <= threshold <= 10.0:
        raise ValueError("threshold must be finite and between 2 and 10")
    if not math.isfinite(min_quality) or not 0.0 <= min_quality <= 1.0:
        raise ValueError("minimum quality must be between 0 and 1")

    now_utc = _as_utc(now)
    current_start = now_utc - timedelta(hours=window_hours)
    baseline_start = current_start - timedelta(hours=baseline_hours)

    series: dict[tuple[str, str, str, str], dict[str, list[tuple[datetime, object]]]] = {}
    samples_considered = 0
    baseline_samples_considered = 0

    for row in observations:
        try:
            observed_at = _as_utc(row.observed_at)
            quality = float(row.quality)
            value = float(row.value)
        except (AttributeError, TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(value) or not math.isfinite(quality):
            continue
        if observed_at > now_utc or quality < min_quality:
            continue
        if not all(map(lambda x: isinstance(x, str) and x, (row.domain, row.source_id, row.metric, row.unit))):
            continue
        key = (row.domain, row.source_id, row.metric, row.unit)
        bucket = "baseline" if baseline_start <= observed_at < current_start else (
            "current" if current_start <= observed_at <= now_utc else None
        )
        if bucket is None:
            continue
        series.setdefault(key, {"baseline": [], "current": []})[bucket].append((observed_at, row))
        if bucket == "baseline":
            baseline_samples_considered += 1
        else:
            samples_considered += 1

    findings: list[dict] = []
    evaluated_series = 0
    skipped_series = 0

    for (domain, source_id, metric, unit), buckets in series.items():
        baseline_rows = buckets["baseline"]
        if len(baseline_rows) < min_samples:
            skipped_series += 1
            continue
        evaluated_series += 1
        baseline_values = [float(row.value) for _, row in baseline_rows]
        baseline_median = median(baseline_values)
        deviations = [abs(value - baseline_median) for value in baseline_values]
        mad = median(deviations)
        q1 = _percentile(baseline_values, 0.25)
        q3 = _percentile(baseline_values, 0.75)
        robust_scale = max(1.4826 * mad, (q3 - q1) / 1.349)
        epsilon = max(1e-12, abs(baseline_median) * 1e-9)

        for observed_at, row in buckets["current"]:
            value = float(row.value)
            delta = value - baseline_median
            if robust_scale <= epsilon:
                if abs(delta) <= epsilon:
                    continue
                score = None
                severity = "review"
                explanation = (
                    "The reading differs from a zero-dispersion historical baseline; "
                    "a normalized anomaly score is unavailable."
                )
            else:
                score = delta / robust_scale
                if abs(score) < threshold:
                    continue
                severity = "high" if abs(score) >= threshold * 2 else "medium"
                explanation = (
                    f"The reading is {abs(score):.2f} robust scale units "
                    f"{'above' if delta > 0 else 'below'} the historical median."
                )
            findings.append({
                "event_id": row.event_id,
                "domain": domain,
                "source_id": source_id,
                "metric": metric,
                "value": value,
                "unit": unit,
                "quality": float(row.quality),
                "observed_at": observed_at,
                "baseline_sample_count": len(baseline_values),
                "baseline_median": float(baseline_median),
                "baseline_mad": float(mad),
                "baseline_robust_scale": float(robust_scale),
                "deviation_from_median": float(delta),
                "robust_z_score": float(score) if score is not None else None,
                "direction": "above_baseline" if delta > 0 else "below_baseline",
                "severity": severity,
                "explanation": explanation,
                "action": "Review the source reading and operating context; no control action was taken.",
            })

    findings.sort(
        key=lambda item: (
            item["robust_z_score"] is None,
            abs(item["robust_z_score"] or 0.0),
            item["observed_at"],
        ),
        reverse=True,
    )
    return {
        "generated_at": now_utc,
        "baseline_start": baseline_start,
        "evaluation_start": current_start,
        "evaluation_end": now_utc,
        "baseline_hours": baseline_hours,
        "window_hours": window_hours,
        "minimum_baseline_samples": min_samples,
        "robust_score_threshold": threshold,
        "minimum_quality": min_quality,
        "observations_considered": samples_considered + baseline_samples_considered,
        "baseline_observations_considered": baseline_samples_considered,
        "evaluation_observations_considered": samples_considered,
        "series_evaluated": evaluated_series,
        "series_skipped_insufficient_baseline": skipped_series,
        "anomaly_count": len(findings),
        "truncated": bool(truncated or len(findings) > limit),
        "returned_count": min(len(findings), limit),
        "anomalies": findings[:limit],
        "interpretation": (
            "Statistical review signals only. Results depend on data quality and the selected "
            "baseline; they are not alarms, diagnoses, maintenance instructions or safety decisions."
        ),
    }


def aggregate_observation_timeseries(
    observations: Iterable[object],
    *,
    start: datetime,
    end: datetime,
    bucket_minutes: int = 60,
    min_quality: float = 0.5,
    limit: int = 5000,
    truncated: bool = False,
) -> dict:
    """Aggregate persisted observations into bounded UTC time buckets."""
    if not 1 <= bucket_minutes <= 1440:
        raise ValueError("bucket_minutes must be between 1 and 1440")
    if not math.isfinite(min_quality) or not 0.0 <= min_quality <= 1.0:
        raise ValueError("minimum quality must be between 0 and 1")
    if not 1 <= limit <= 5000:
        raise ValueError("time-series limit must be between 1 and 5000")
    start_utc = _as_utc(start)
    end_utc = _as_utc(end)
    if end_utc <= start_utc:
        raise ValueError("end must be after start")

    bucket_seconds = bucket_minutes * 60
    buckets: dict[tuple[str, str, str, str, int], dict] = {}
    series_keys: set[tuple[str, str, str, str]] = set()
    observations_considered = 0

    for row in observations:
        try:
            observed_at = _as_utc(row.observed_at)
            quality = float(row.quality)
            value = float(row.value)
        except (AttributeError, TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(value) or not math.isfinite(quality) or quality < min_quality:
            continue
        if not start_utc <= observed_at < end_utc:
            continue
        identity = (row.domain, row.source_id, row.metric, row.unit)
        if not all(isinstance(part, str) and part for part in identity):
            continue
        bucket_epoch = int(observed_at.timestamp()) // bucket_seconds * bucket_seconds
        key = (*identity, bucket_epoch)
        group = buckets.setdefault(key, {"values": [], "latest": (observed_at, value)})
        group["values"].append(value)
        if observed_at >= group["latest"][0]:
            group["latest"] = (observed_at, value)
        series_keys.add(identity)
        observations_considered += 1

    points = []
    for (domain, source_id, metric, unit, bucket_epoch), aggregate in buckets.items():
        values = aggregate["values"]
        points.append({
            "domain": domain,
            "source_id": source_id,
            "metric": metric,
            "unit": unit,
            "bucket_start": datetime.fromtimestamp(bucket_epoch, tz=timezone.utc),
            "sample_count": len(values),
            "minimum": min(values),
            "maximum": max(values),
            "mean": sum(values) / len(values),
            "latest_value": aggregate["latest"][1],
        })
    points.sort(key=lambda item: (
        item["domain"], item["source_id"], item["metric"], item["unit"], item["bucket_start"]
    ))
    was_truncated = bool(truncated or len(points) > limit)
    return {
        "generated_at": datetime.now(timezone.utc),
        "start": start_utc,
        "end": end_utc,
        "bucket_minutes": bucket_minutes,
        "minimum_quality": min_quality,
        "observations_considered": observations_considered,
        "series_count": len(series_keys),
        "point_count": len(points),
        "returned_count": min(len(points), limit),
        "truncated": was_truncated,
        "points": points[:limit],
        "interpretation": (
            "Descriptive aggregates of persisted observations. Buckets are UTC and start-inclusive, "
            "end-exclusive. They are not forecasts, calibrated alarms or safety signals."
        ),
    }
