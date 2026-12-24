"""ROS 2/Nav2 mission contract shared by the BARI worker and test suite."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
import uuid
from typing import Any, Mapping


@dataclass(frozen=True)
class Nav2Mission:
    mission_id: str
    robot_id: str
    frame_id: str
    target_x: float
    target_y: float
    target_yaw: float
    expires_at: datetime
    simulation_only: bool

    @classmethod
    def from_api(cls, payload: Mapping[str, Any], now: datetime | None = None) -> "Nav2Mission":
        required = {
            "mission_id", "robot_id", "frame_id", "target_x", "target_y",
            "target_yaw", "expires_at", "simulation_only", "status",
        }
        missing = required - set(payload)
        if missing:
            raise ValueError(f"mission is missing required fields: {sorted(missing)}")
        if payload["simulation_only"] is not True:
            raise ValueError("mission is not explicitly simulation-only")
        if payload["status"] != "claimed":
            raise ValueError("Nav2 worker only accepts a mission claimed by its worker identity")
        mission_id = str(payload["mission_id"])
        try:
            mission_id = str(uuid.UUID(mission_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("mission_id must be a UUID") from exc
        robot_id = payload["robot_id"]
        if not isinstance(robot_id, str) or not robot_id.strip() or len(robot_id) > 128:
            raise ValueError("robot_id must be a non-empty string of at most 128 characters")
        if payload["frame_id"] != "map":
            raise ValueError("only the map frame is supported by this simulation worker")

        coordinates = []
        for field in ("target_x", "target_y", "target_yaw"):
            value = payload[field]
            if isinstance(value, bool):
                raise ValueError(f"{field} must be numeric")
            try:
                numeric = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{field} must be numeric") from exc
            if not math.isfinite(numeric):
                raise ValueError(f"{field} must be finite")
            coordinates.append(numeric)

        target_x, target_y, target_yaw = coordinates
        if not -10.0 <= target_x <= 10.0 or not -10.0 <= target_y <= 10.0:
            raise ValueError("goal coordinates must be inside the configured simulation bounds")
        if not -math.pi <= target_yaw <= math.pi:
            raise ValueError("target_yaw must be between -pi and pi")

        raw_expiry = payload["expires_at"]
        try:
            expires_at = raw_expiry if isinstance(raw_expiry, datetime) else datetime.fromisoformat(
                str(raw_expiry).replace("Z", "+00:00")
            )
        except ValueError as exc:
            raise ValueError("expires_at must be an ISO 8601 timestamp") from exc
        if expires_at.tzinfo is None or expires_at.utcoffset() is None:
            raise ValueError("expires_at must be timezone-aware")
        expires_at = expires_at.astimezone(timezone.utc)
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("validation clock must be timezone-aware")
        if expires_at <= current.astimezone(timezone.utc):
            raise ValueError("mission has expired")

        return cls(
            mission_id=mission_id,
            robot_id=robot_id,
            frame_id="map",
            target_x=target_x,
            target_y=target_y,
            target_yaw=target_yaw,
            expires_at=expires_at,
            simulation_only=True,
        )
