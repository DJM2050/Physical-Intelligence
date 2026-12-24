"""Validated site-frame spatial poses for the asset digital twin.

The current contract stores absolute poses in a declared site coordinate frame.
It deliberately does not infer parent-relative transforms or map frame conversions.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any


_MAX_POSITION_METERS = 10_000_000.0
_QUATERNION_NORM_TOLERANCE = 0.01


def _finite_number(value: Any, field: str, *, bound: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite number")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"{field} must be a finite number")
    if bound is not None and abs(numeric) > bound:
        raise ValueError(f"{field} exceeds the supported magnitude")
    return numeric


@dataclass(frozen=True)
class SpatialPose:
    """Absolute pose expressed in one declared site coordinate frame."""

    frame_id: str
    x: float
    y: float
    z: float
    qx: float
    qy: float
    qz: float
    qw: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "frame_id": self.frame_id,
            "position": {"x": self.x, "y": self.y, "z": self.z},
            "orientation": {"x": self.qx, "y": self.qy, "z": self.qz, "w": self.qw},
        }


@dataclass(frozen=True)
class SpatialGeometry:
    """Bounded primitive geometry expressed in meters."""

    primitive: str
    dimensions: dict[str, float]

    def as_dict(self) -> dict[str, Any]:
        return {"primitive": self.primitive, "dimensions": dict(self.dimensions)}


def parse_spatial_geometry(location: Any) -> SpatialGeometry | None:
    """Parse an optional box, cylinder or sphere geometry descriptor."""
    if not isinstance(location, dict):
        raise ValueError("location must be an object")
    if "spatial_geometry" not in location:
        return None
    raw = location["spatial_geometry"]
    if not isinstance(raw, dict) or not isinstance(raw.get("primitive"), str):
        raise ValueError("location.spatial_geometry must contain a primitive")
    primitive = raw["primitive"]
    if primitive == "box":
        if set(raw) != {"primitive", "dimensions"}:
            raise ValueError("box geometry must contain only primitive and dimensions")
        dimensions = raw["dimensions"]
        if not isinstance(dimensions, dict) or set(dimensions) != {"x", "y", "z"}:
            raise ValueError("box dimensions must contain exactly x, y and z")
        values = {axis: _finite_number(dimensions[axis], "box dimension", bound=1000.0) for axis in ("x", "y", "z")}
    elif primitive == "cylinder":
        if set(raw) != {"primitive", "radius", "height"}:
            raise ValueError("cylinder geometry must contain only primitive, radius and height")
        values = {
            "radius": _finite_number(raw["radius"], "cylinder radius", bound=1000.0),
            "height": _finite_number(raw["height"], "cylinder height", bound=1000.0),
        }
    elif primitive == "sphere":
        if set(raw) != {"primitive", "radius"}:
            raise ValueError("sphere geometry must contain only primitive and radius")
        values = {"radius": _finite_number(raw["radius"], "sphere radius", bound=1000.0)}
    else:
        raise ValueError("spatial_geometry primitive must be box, cylinder or sphere")
    if any(value <= 0 for value in values.values()):
        raise ValueError("spatial geometry dimensions must be greater than zero")
    return SpatialGeometry(primitive=primitive, dimensions=values)


def parse_spatial_pose(location: Any) -> SpatialPose | None:
    """Parse optional location.spatial_pose and reject ambiguous/unsafe values."""
    if not isinstance(location, dict):
        raise ValueError("location must be an object")
    if "spatial_pose" not in location:
        return None

    raw = location["spatial_pose"]
    if not isinstance(raw, dict):
        raise ValueError("location.spatial_pose must be an object")
    if set(raw) != {"frame_id", "position", "orientation"}:
        raise ValueError("spatial_pose must contain only frame_id, position and orientation")

    frame_id = raw["frame_id"]
    if not isinstance(frame_id, str) or not frame_id.strip() or len(frame_id) > 128:
        raise ValueError("spatial_pose.frame_id must be a non-empty identifier up to 128 characters")

    position = raw["position"]
    if not isinstance(position, dict) or set(position) != {"x", "y", "z"}:
        raise ValueError("spatial_pose.position must contain exactly x, y and z")
    x = _finite_number(position["x"], "position.x", bound=_MAX_POSITION_METERS)
    y = _finite_number(position["y"], "position.y", bound=_MAX_POSITION_METERS)
    z = _finite_number(position["z"], "position.z", bound=_MAX_POSITION_METERS)

    orientation = raw["orientation"]
    if not isinstance(orientation, dict) or set(orientation) != {"x", "y", "z", "w"}:
        raise ValueError("spatial_pose.orientation must contain exactly x, y, z and w")
    qx = _finite_number(orientation["x"], "orientation.x")
    qy = _finite_number(orientation["y"], "orientation.y")
    qz = _finite_number(orientation["z"], "orientation.z")
    qw = _finite_number(orientation["w"], "orientation.w")
    norm = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if norm == 0.0 or abs(norm - 1.0) > _QUATERNION_NORM_TOLERANCE:
        raise ValueError("spatial_pose.orientation quaternion must be normalized")

    # Normalize the small accepted rounding error so downstream consumers
    # always receive a unit quaternion.
    return SpatialPose(
        frame_id=frame_id.strip(),
        x=x,
        y=y,
        z=z,
        qx=qx / norm,
        qy=qy / norm,
        qz=qz / norm,
        qw=qw / norm,
    )
