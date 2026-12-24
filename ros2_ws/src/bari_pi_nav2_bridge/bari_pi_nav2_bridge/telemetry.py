"""Translate Nav2 action feedback into bounded, ROS-independent API telemetry."""
from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any


def _finite_number(value: Any, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} must be numeric")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"{field} must be finite")
    return result


def _duration_seconds(value: Any, field: str) -> float | None:
    if value is None:
        return None
    seconds = getattr(value, "sec", None)
    nanoseconds = getattr(value, "nanosec", None)
    if isinstance(seconds, bool) or isinstance(nanoseconds, bool):
        raise ValueError(f"{field} must be a ROS duration")
    if not isinstance(seconds, int) or not isinstance(nanoseconds, int):
        raise ValueError(f"{field} must be a ROS duration")
    if seconds < 0 or not 0 <= nanoseconds < 1_000_000_000:
        raise ValueError(f"{field} must be a non-negative ROS duration")
    return seconds + nanoseconds / 1_000_000_000


def _pose_values(current_pose: Any) -> tuple[float | None, float | None, float | None]:
    if current_pose is None:
        return None, None, None
    pose = getattr(current_pose, "pose", None)
    if pose is None:
        return None, None, None
    position = getattr(pose, "position", None)
    orientation = getattr(pose, "orientation", None)
    if position is None:
        return None, None, None
    x = _finite_number(getattr(position, "x", None), "current_x")
    y = _finite_number(getattr(position, "y", None), "current_y")
    if orientation is None:
        return x, y, None
    qx = _finite_number(getattr(orientation, "x", 0.0), "orientation.x")
    qy = _finite_number(getattr(orientation, "y", 0.0), "orientation.y")
    qz = _finite_number(getattr(orientation, "z", 0.0), "orientation.z")
    qw = _finite_number(getattr(orientation, "w", 1.0), "orientation.w")
    yaw = math.atan2(2.0 * (qw * qz + qx * qy), 1.0 - 2.0 * (qy * qy + qz * qz))
    return x, y, yaw


def nav2_feedback_to_device_pose_payload(
    feedback: Any,
    *,
    event_id: str,
    quality: float = 1.0,
    observed_at: datetime | None = None,
) -> dict[str, Any]:
    """Convert Nav2 current_pose into an asset-scoped device pose contract.

    The frame is taken directly from PoseStamped.header.frame_id. No map/odom
    transform is inferred. The timestamp defaults to host UTC because ROS
    simulation time is not necessarily a wall-clock timestamp.
    """
    if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > 128:
        raise ValueError("event_id must contain 1-128 non-whitespace characters")
    if isinstance(quality, bool):
        raise ValueError("quality must be numeric, not boolean")
    try:
        quality_value = float(quality)
    except (TypeError, ValueError) as exc:
        raise ValueError("quality must be numeric") from exc
    if not math.isfinite(quality_value) or not 0.0 <= quality_value <= 1.0:
        raise ValueError("quality must be finite and between 0 and 1")

    timestamp = observed_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("observed_at must be timezone-aware")

    current_pose = getattr(feedback, "current_pose", None)
    if current_pose is None:
        raise ValueError("Nav2 feedback does not contain current_pose")
    header = getattr(current_pose, "header", None)
    frame_id = getattr(header, "frame_id", None) if header is not None else None
    if not isinstance(frame_id, str) or not frame_id.strip() or len(frame_id) > 128:
        raise ValueError("Nav2 current_pose must provide a non-empty header.frame_id")
    pose = getattr(current_pose, "pose", None)
    position = getattr(pose, "position", None) if pose is not None else None
    orientation = getattr(pose, "orientation", None) if pose is not None else None
    if position is None or orientation is None:
        raise ValueError("Nav2 current_pose must provide position and orientation")

    x = _finite_number(getattr(position, "x", None), "position.x")
    y = _finite_number(getattr(position, "y", None), "position.y")
    z = _finite_number(getattr(position, "z", None), "position.z")
    qx = _finite_number(getattr(orientation, "x", None), "orientation.x")
    qy = _finite_number(getattr(orientation, "y", None), "orientation.y")
    qz = _finite_number(getattr(orientation, "z", None), "orientation.z")
    qw = _finite_number(getattr(orientation, "w", None), "orientation.w")
    norm = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if norm == 0.0 or abs(norm - 1.0) > 0.01:
        raise ValueError("Nav2 orientation quaternion must be normalized")

    return {
        "event_id": event_id.strip(),
        "observed_at": timestamp.astimezone(timezone.utc).isoformat(),
        "quality": quality_value,
        "spatial_pose": {
            "frame_id": frame_id.strip(),
            "position": {"x": x, "y": y, "z": z},
            "orientation": {
                "x": qx / norm,
                "y": qy / norm,
                "z": qz / norm,
                "w": qw / norm,
            },
        },
    }

def nav2_feedback_to_payload(
    feedback: Any,
    *,
    worker_id: str,
    sequence: int,
    observed_at: datetime | None = None,
) -> dict[str, Any]:
    """Convert one NavigateToPose feedback value to the BARI telemetry contract."""
    if not isinstance(worker_id, str) or not worker_id.strip() or len(worker_id) > 128:
        raise ValueError("worker_id must contain 1-128 non-whitespace characters")
    if isinstance(sequence, bool) or not isinstance(sequence, int) or not 1 <= sequence <= 2_147_483_647:
        raise ValueError("sequence must be a positive 32-bit integer")
    timestamp = observed_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("observed_at must be timezone-aware")

    current_x, current_y, current_yaw = _pose_values(getattr(feedback, "current_pose", None))
    recoveries = getattr(feedback, "number_of_recoveries", None)
    if recoveries is not None:
        if isinstance(recoveries, bool) or not isinstance(recoveries, int) or not 0 <= recoveries <= 32767:
            raise ValueError("number_of_recoveries must be an integer from 0 to 32767")

    payload = {
        "worker_id": worker_id,
        "sequence": sequence,
        "observed_at": timestamp.astimezone(timezone.utc).isoformat(),
        "distance_remaining_m": _finite_number(getattr(feedback, "distance_remaining", None), "distance_remaining"),
        "estimated_time_remaining_s": _duration_seconds(
            getattr(feedback, "estimated_time_remaining", None), "estimated_time_remaining"
        ),
        "navigation_time_s": _duration_seconds(
            getattr(feedback, "navigation_time", None), "navigation_time"
        ),
        "number_of_recoveries": recoveries,
        "current_x": current_x,
        "current_y": current_y,
        "current_yaw_rad": current_yaw,
        "position_tracking_error_m": _finite_number(
            getattr(feedback, "position_tracking_error", None), "position_tracking_error"
        ),
        "heading_tracking_error_rad": _finite_number(
            getattr(feedback, "heading_tracking_error", None), "heading_tracking_error"
        ),
    }
    if not any(value is not None for key, value in payload.items() if key not in {"worker_id", "sequence", "observed_at"}):
        raise ValueError("Nav2 feedback contains no supported telemetry values")
    return payload
