"""BARI PI HTTP API.

The API persists observations and decisions, but only exposes an in-memory
simulation executor. No route can address physical hardware.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import secrets
from typing import Any, Literal
import math
import os
from pathlib import Path
import uuid

from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.exceptions import RequestValidationError
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .analytics import aggregate_observation_timeseries, detect_observation_anomalies
from .anomaly import TelemetryPoint, analyze_robust_anomalies
from .core import ActionClass, Approval, Domain, Observation, PolicyEngine
from .db import AssetChangeRow, AssetPoseSampleRow, AssetRow, AuditRow, DeviceCredentialEventRow, DeviceCredentialRow, ExecutionRow, InspectionRunRow, Nav2MissionTelemetryRow, ObservationRow, RobotMissionRow, Ros2MissionRow, build_database
from .digital_twin import DigitalTwinProjector
from .scenarios import build_scenario
from .robotics_sim import GridPoint, MissionStatus, plan_navigation
from .vision import BoundingBox, Detection, InspectionFrame, evaluate_inspection
from .spatial import parse_spatial_geometry, parse_spatial_pose


class AssetCreateIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    domain: Domain
    site_id: str = Field(min_length=1, max_length=128)
    asset_tag: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    asset_type: str = Field(min_length=1, max_length=64)
    parent_asset_id: str | None = Field(default=None, min_length=36, max_length=36)
    location: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("parent_asset_id")
    @classmethod
    def parent_id_must_be_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return str(uuid.UUID(value))
        except ValueError as exc:
            raise ValueError("parent_asset_id must be a UUID") from exc

    @field_validator("location")
    @classmethod
    def location_must_be_bounded_json(cls, value: dict[str, Any]) -> dict[str, Any]:
        _validate_asset_json_object(value, 4096, "location")
        parse_spatial_pose(value)
        parse_spatial_geometry(value)
        return value

    @field_validator("metadata")
    @classmethod
    def metadata_must_be_bounded_json(cls, value: dict[str, Any]) -> dict[str, Any]:
        _validate_asset_json_object(value, 16384, "metadata")
        return value


class AssetUpdateIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=128)
    asset_type: str | None = Field(default=None, min_length=1, max_length=64)
    parent_asset_id: str | None = Field(default=None, min_length=36, max_length=36)
    location: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None

    @field_validator("parent_asset_id")
    @classmethod
    def parent_id_must_be_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return str(uuid.UUID(value))
        except ValueError as exc:
            raise ValueError("parent_asset_id must be a UUID") from exc

    @field_validator("location")
    @classmethod
    def location_must_be_bounded_json(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            _validate_asset_json_object(value, 4096, "location")
            parse_spatial_pose(value)
            parse_spatial_geometry(value)
        return value

    @field_validator("metadata")
    @classmethod
    def metadata_must_be_bounded_json(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            _validate_asset_json_object(value, 16384, "metadata")
        return value

    @model_validator(mode="after")
    def require_at_least_one_field(self):
        if not self.model_fields_set:
            raise ValueError("at least one asset field must be provided")
        return self


class AssetRetireIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    reason: str = Field(min_length=1, max_length=512)


class AssetOut(BaseModel):
    asset_id: str
    domain: str
    site_id: str
    asset_tag: str
    name: str
    asset_type: str
    parent_asset_id: str | None
    status: str
    location: dict[str, Any]
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    retired_at: datetime | None
    retirement_reason: str | None


class AssetListOut(BaseModel):
    total: int
    limit: int
    offset: int
    assets: list[AssetOut]


class SpatialPositionOut(BaseModel):
    x: float
    y: float
    z: float


class SpatialOrientationOut(BaseModel):
    x: float
    y: float
    z: float
    w: float


class SpatialPoseOut(BaseModel):
    frame_id: str
    position: SpatialPositionOut
    orientation: SpatialOrientationOut


class SpatialGeometryOut(BaseModel):
    primitive: Literal["box", "cylinder", "sphere"]
    dimensions: dict[str, float]

class AssetPoseSampleOut(BaseModel):
    event_id: str
    asset_id: str
    credential_id: str
    device_id: str
    site_id: str
    domain: str
    source_id: str
    observed_at: datetime
    received_at: datetime
    quality: float
    spatial_pose: SpatialPoseOut


class AssetPoseQualityOut(BaseModel):
    generated_at: datetime
    asset_id: str
    window_start: datetime
    lookback_hours: int
    sample_limit: int
    min_quality: float
    max_speed_threshold_mps: float
    sample_count: int
    valid_timestamp_count: int
    invalid_timestamp_count: int
    truncated: bool
    mean_quality: float | None
    below_quality_threshold_count: int
    frame_counts: dict[str, int]
    frame_transition_count: int
    interval_count: int
    mean_interval_seconds: float | None
    max_interval_seconds: float | None
    speed_sample_count: int
    mean_speed_mps: float | None
    max_speed_mps: float | None
    above_speed_threshold_count: int
    angular_rate_sample_count: int
    mean_angular_rate_rad_s: float | None
    max_angular_rate_rad_s: float | None
    interpretation: str

class AssetPoseListOut(BaseModel):
    generated_at: datetime
    asset_id: str
    frame_id: str | None
    total: int
    limit: int
    offset: int
    poses: list[AssetPoseSampleOut]

class SpatialSceneAssetOut(BaseModel):
    asset_id: str
    domain: str
    site_id: str
    asset_tag: str
    name: str
    asset_type: str
    parent_asset_id: str | None
    status: str
    placement_status: Literal["placed", "unplaced", "different_frame", "invalid"]
    declared_frame_id: str | None
    spatial_pose: SpatialPoseOut | None
    spatial_geometry: SpatialGeometryOut | None
    pose_source: Literal["telemetry", "asset_location", "none"]
    pose_observed_at: datetime | None
    pose_quality: float | None


class SpatialSceneOut(BaseModel):
    generated_at: datetime
    site_id: str
    frame_id: str
    include_retired: bool
    total: int
    limit: int
    offset: int
    returned_count: int
    placed_count: int
    unplaced_count: int
    different_frame_count: int
    invalid_pose_count: int
    assets: list[SpatialSceneAssetOut]

class AssetChangeOut(BaseModel):
    event_id: str
    asset_id: str
    event_type: str
    occurred_at: datetime
    changes: dict[str, Any]


class AssetTwinMetricOut(BaseModel):
    metric: str
    unit: str
    sample_count: int
    minimum: float
    maximum: float
    mean: float
    latest_value: float
    risk_level: str
    recommendation: str
    observed_at: datetime
    telemetry_age_seconds: float | None
    freshness: str


class AssetDigitalTwinOut(BaseModel):
    generated_at: datetime
    asset: AssetOut
    window_start: datetime
    lookback_hours: int
    stale_after_minutes: int
    minimum_quality: float
    observations_considered: int
    invalid_timestamp_count: int
    metric_count: int
    truncated: bool
    risk_counts: dict[str, int]
    inspection_count: int
    latest_inspection_risk: str | None
    metrics: list[AssetTwinMetricOut]
    interpretation: str


class AssetAnomalyPointOut(BaseModel):
    value: float
    observed_at: datetime
    score: float | None
    direction: str
    is_anomaly: bool
    reason: str


class AssetAnomalyMetricOut(BaseModel):
    metric: str
    unit: str
    baseline_count: int
    current_count: int
    minimum_baseline_samples: int
    baseline_median: float | None
    robust_scale: float | None
    scale_method: str
    baseline_status: str
    threshold: float
    anomaly_count: int
    anomalies: list[AssetAnomalyPointOut]


class AssetAnomalyOut(BaseModel):
    generated_at: datetime
    asset: AssetOut
    baseline_start: datetime
    baseline_end: datetime
    current_start: datetime
    current_end: datetime
    baseline_hours: int
    lookback_hours: int
    minimum_quality: float
    minimum_baseline_samples: int
    threshold: float
    baseline_sample_count: int
    current_sample_count: int
    metric_count: int
    anomaly_count: int
    invalid_timestamp_count: int
    truncated: bool
    metrics: list[AssetAnomalyMetricOut]
    interpretation: str


class DeviceCredentialCreateIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    device_id: str = Field(min_length=1, max_length=128)
    site_id: str = Field(min_length=1, max_length=128)
    domain: Domain
    source_id: str = Field(min_length=1, max_length=128)
    asset_id: str = Field(min_length=36, max_length=36)
    expires_at: datetime

    @field_validator("asset_id")
    @classmethod
    def asset_id_must_be_uuid(cls, value: str) -> str:
        try:
            return str(uuid.UUID(value))
        except ValueError as exc:
            raise ValueError("asset_id must be a UUID") from exc

    @field_validator("expires_at")
    @classmethod
    def expiry_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("expires_at must include a timezone offset")
        return value


class DeviceCredentialRotateIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    expires_at: datetime

    @field_validator("expires_at")
    @classmethod
    def expiry_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("expires_at must include a timezone offset")
        return value


class DevicePoseIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    event_id: str = Field(min_length=1, max_length=128)
    observed_at: datetime
    spatial_pose: dict[str, Any]
    quality: float = Field(default=1.0, ge=0.0, le=1.0)

    @field_validator("observed_at")
    @classmethod
    def timestamp_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("observed_at must include a timezone offset")
        return value

    @field_validator("spatial_pose")
    @classmethod
    def pose_must_be_valid(cls, value: dict[str, Any]) -> dict[str, Any]:
        parsed = parse_spatial_pose({"spatial_pose": value})
        if parsed is None:
            raise ValueError("spatial_pose is required")
        return parsed.as_dict()

    @field_validator("quality", mode="before")
    @classmethod
    def quality_must_be_finite(cls, value: Any) -> float:
        if isinstance(value, bool):
            raise ValueError("quality must be numeric, not boolean")
        try:
            numeric = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("quality must be numeric") from exc
        if not math.isfinite(numeric) or not 0.0 <= numeric <= 1.0:
            raise ValueError("quality must be finite and between 0 and 1")
        return numeric

class ObservationIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str = Field(min_length=1, max_length=128)
    asset_id: str | None = Field(default=None, min_length=36, max_length=36)
    domain: Domain
    source_id: str = Field(min_length=1, max_length=128)
    metric: str = Field(min_length=1, max_length=128)
    value: float
    unit: str = Field(min_length=1, max_length=32)
    observed_at: datetime
    quality: float = Field(default=1.0, ge=0.0, le=1.0)

    @field_validator("asset_id")
    @classmethod
    def asset_id_must_be_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return str(uuid.UUID(value))
        except ValueError as exc:
            raise ValueError("asset_id must be a UUID") from exc

    @field_validator("observed_at")
    @classmethod
    def timestamp_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("observed_at must include a timezone offset")
        return value

    @field_validator("value", mode="before")
    @classmethod
    def value_must_be_finite(cls, value):
        if isinstance(value, bool):
            raise ValueError("value must be numeric, not boolean")
        try:
            numeric = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("value must be numeric") from exc
        if not math.isfinite(numeric):
            raise ValueError("value must be finite")
        return numeric

    @field_validator("quality")
    @classmethod
    def quality_must_be_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("quality must be finite")
        return value


class ObservationOut(ObservationIn):
    received_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AssetObservationListOut(BaseModel):
    total: int
    limit: int
    offset: int
    observations: list[ObservationOut]


class ObservationBatchIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    events: list[ObservationIn] = Field(min_length=1, max_length=250)

    @model_validator(mode="after")
    def event_ids_must_be_unique(self):
        identifiers = [event.event_id for event in self.events]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("event_id values must be unique within a batch")
        return self


class ObservationBatchOut(BaseModel):
    batch_id: str
    received_count: int
    created_count: int
    duplicate_count: int
    observations: list[ObservationOut]


class ApprovalIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    approval_id: str = Field(min_length=1, max_length=128)
    action: str = Field(min_length=1, max_length=128)
    target_id: str = Field(min_length=1, max_length=128)
    approved_by: str = Field(min_length=1, max_length=128)
    expires_at: datetime

    @field_validator("expires_at")
    @classmethod
    def expiry_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("expires_at must include a timezone offset")
        return value


class ActionIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    action: str = Field(min_length=1, max_length=128)
    target_id: str = Field(min_length=1, max_length=128)
    action_class: ActionClass
    approval: ApprovalIn | None = None


class DecisionOut(BaseModel):
    allowed: bool
    reason: str
    action: str
    target_id: str
    audit_digest: str
    audit_id: str


class AuditOut(BaseModel):
    audit_id: str
    action: str
    target_id: str
    action_class: str
    allowed: bool
    reason: str
    audit_digest: str
    created_at: datetime


class ExecutionOut(BaseModel):
    execution_id: str
    action: str
    target_id: str
    execution: str
    audit_id: str
    created_at: datetime


class TwinStateOut(BaseModel):
    domain: str
    asset_id: str
    metric: str
    value: float
    unit: str
    risk_level: str
    recommendation: str
    observed_at: datetime
    evaluated_at: datetime


class TwinHistoryReportOut(BaseModel):
    generated_at: datetime
    start: datetime
    end: datetime
    returned_count: int
    truncated: bool
    states: list[TwinStateOut]
    interpretation: str


class ScenarioRunOut(BaseModel):
    run_id: str
    scenario_name: str
    generated_events: int
    states: list[TwinStateOut]
    created_at: datetime


class GridPointIn(BaseModel):
    x: int = Field(ge=0, le=199)
    y: int = Field(ge=0, le=199)


class RobotNavigationIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    robot_id: str = Field(min_length=1, max_length=128)
    width: int = Field(ge=1, le=200)
    height: int = Field(ge=1, le=200)
    start: GridPointIn
    goal: GridPointIn
    obstacles: list[GridPointIn] = Field(default_factory=list, max_length=5000)
    battery_percent: float = Field(default=100.0, ge=0.0, le=100.0)
    reserve_percent: float = Field(default=15.0, ge=0.0, le=100.0)
    drain_per_cell_percent: float = Field(default=0.4, ge=0.0, le=100.0)

    @field_validator("battery_percent", "reserve_percent", "drain_per_cell_percent")
    @classmethod
    def numeric_values_must_be_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("numeric mission parameters must be finite")
        return value


class RobotNavigationOut(BaseModel):
    mission_id: str
    robot_id: str
    status: str
    path: list[GridPointIn]
    distance_cells: int
    battery_start_percent: float
    battery_remaining_estimate_percent: float
    reason: str
    created_at: datetime


class BoundingBoxIn(BaseModel):
    x_min: float = Field(ge=0.0, le=1.0)
    y_min: float = Field(ge=0.0, le=1.0)
    x_max: float = Field(ge=0.0, le=1.0)
    y_max: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def min_coordinates_precede_max(self):
        if self.x_min >= self.x_max or self.y_min >= self.y_max:
            raise ValueError("bounding box minima must be less than maxima")
        return self


class DetectionIn(BaseModel):
    label: str = Field(min_length=1, max_length=96)
    confidence: float = Field(ge=0.0, le=1.0)
    bounding_box: BoundingBoxIn


class InspectionIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    frame_id: str = Field(min_length=1, max_length=128)
    asset_id: str | None = Field(default=None, min_length=36, max_length=36)
    domain: Domain
    source_id: str = Field(min_length=1, max_length=128)
    captured_at: datetime
    image_width: int = Field(ge=1, le=20000)
    image_height: int = Field(ge=1, le=20000)
    model_id: str = Field(min_length=1, max_length=128)
    model_version: str = Field(min_length=1, max_length=64)
    detections: list[DetectionIn] = Field(default_factory=list, max_length=500)
    minimum_confidence: float = Field(default=0.40, ge=0.0, le=1.0)

    @field_validator("asset_id")
    @classmethod
    def inspection_asset_id_must_be_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return str(uuid.UUID(value))
        except ValueError as exc:
            raise ValueError("asset_id must be a UUID") from exc

    @field_validator("captured_at")
    @classmethod
    def captured_timestamp_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("captured_at must include a timezone offset")
        return value

    @field_validator("minimum_confidence")
    @classmethod
    def minimum_confidence_must_be_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("minimum_confidence must be finite")
        return value


class InspectionFindingOut(BaseModel):
    label: str
    confidence: float
    severity: str
    recommendation: str
    bounding_box: BoundingBoxIn


class InspectionOut(BaseModel):
    inspection_id: str
    asset_id: str | None = None
    frame_id: str
    domain: str
    source_id: str
    model_id: str
    model_version: str
    risk: str
    findings: list[InspectionFindingOut]
    explanation: str
    evaluated_at: datetime
    created_at: datetime


class Ros2MissionCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    mission_id: str = Field(min_length=36, max_length=36)
    robot_id: str = Field(min_length=1, max_length=128)
    frame_id: str = Field(default="map", min_length=1, max_length=32)
    target_x: float = Field(ge=-10.0, le=10.0)
    target_y: float = Field(ge=-10.0, le=10.0)
    target_yaw: float = Field(ge=-3.141593, le=3.141593)
    simulation_only: StrictBool
    expires_at: datetime

    @field_validator("mission_id")
    @classmethod
    def mission_id_must_be_uuid(cls, value: str) -> str:
        try:
            return str(uuid.UUID(value))
        except ValueError as exc:
            raise ValueError("mission_id must be a UUID") from exc

    @field_validator("frame_id")
    @classmethod
    def frame_must_be_map(cls, value: str) -> str:
        if value != "map":
            raise ValueError("only the map frame is supported")
        return value

    @field_validator("target_x", "target_y", "target_yaw")
    @classmethod
    def coordinates_must_be_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("goal coordinates must be finite")
        return value

    @field_validator("expires_at")
    @classmethod
    def expiry_must_be_bounded_and_aware(cls, value: datetime) -> datetime:
        now = _utc_now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("expires_at must include a timezone offset")
        value = value.astimezone(timezone.utc)
        if value <= now or value > now + timedelta(minutes=30):
            raise ValueError("expires_at must be in the next 30 minutes")
        return value

    @field_validator("simulation_only")
    @classmethod
    def require_simulation_only(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("ROS 2 mission execution is restricted to simulation_only=true")
        return value


class ObservationTimeSeriesPointOut(BaseModel):
    domain: str
    source_id: str
    metric: str
    unit: str
    bucket_start: datetime
    sample_count: int
    minimum: float
    maximum: float
    mean: float
    latest_value: float


class ObservationTimeSeriesReportOut(BaseModel):
    generated_at: datetime
    start: datetime
    end: datetime
    bucket_minutes: int
    minimum_quality: float
    observations_considered: int
    series_count: int
    point_count: int
    returned_count: int
    truncated: bool
    points: list[ObservationTimeSeriesPointOut]
    interpretation: str


class ObservationAnomalyOut(BaseModel):
    event_id: str
    domain: str
    source_id: str
    metric: str
    value: float
    unit: str
    quality: float
    observed_at: datetime
    baseline_sample_count: int
    baseline_median: float
    baseline_mad: float
    baseline_robust_scale: float
    deviation_from_median: float
    robust_z_score: float | None
    direction: str
    severity: str
    explanation: str
    action: str


class ObservationAnomalyReportOut(BaseModel):
    generated_at: datetime
    baseline_start: datetime
    evaluation_start: datetime
    evaluation_end: datetime
    baseline_hours: int
    window_hours: int
    minimum_baseline_samples: int
    robust_score_threshold: float
    minimum_quality: float
    observations_considered: int
    baseline_observations_considered: int
    evaluation_observations_considered: int
    series_evaluated: int
    series_skipped_insufficient_baseline: int
    anomaly_count: int
    truncated: bool
    returned_count: int
    anomalies: list[ObservationAnomalyOut]
    interpretation: str


class Ros2MissionClaimIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    worker_id: str = Field(min_length=1, max_length=128)


class Ros2MissionStatusIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    worker_id: str = Field(min_length=1, max_length=128)
    status: str
    result_message: str = Field(default="", max_length=512)

    @field_validator("status")
    @classmethod
    def status_must_be_allowed(cls, value: str) -> str:
        if value not in {"running", "succeeded", "failed", "canceled"}:
            raise ValueError("unsupported ROS 2 mission status")
        return value


class Ros2MissionTelemetryIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    worker_id: str = Field(min_length=1, max_length=128)
    sequence: int = Field(ge=1, le=2_147_483_647)
    observed_at: datetime
    distance_remaining_m: float | None = None
    estimated_time_remaining_s: float | None = None
    navigation_time_s: float | None = None
    number_of_recoveries: int | None = Field(default=None, ge=0, le=32767)
    current_x: float | None = None
    current_y: float | None = None
    current_yaw_rad: float | None = None
    position_tracking_error_m: float | None = None
    heading_tracking_error_rad: float | None = None

    @field_validator("sequence", mode="before")
    @classmethod
    def sequence_must_be_integer(cls, value):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("sequence must be an integer")
        return value

    @field_validator("number_of_recoveries", mode="before")
    @classmethod
    def recoveries_must_be_integer(cls, value):
        if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
            raise ValueError("number_of_recoveries must be an integer")
        return value

    @field_validator(
        "distance_remaining_m", "estimated_time_remaining_s", "navigation_time_s",
        "current_x", "current_y", "current_yaw_rad",
        "position_tracking_error_m", "heading_tracking_error_rad",
        mode="before",
    )
    @classmethod
    def metric_must_be_finite(cls, value):
        if value is None:
            return value
        if isinstance(value, bool):
            raise ValueError("telemetry metrics must be numeric, not boolean")
        try:
            numeric = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("telemetry metrics must be numeric") from exc
        if not math.isfinite(numeric):
            raise ValueError("telemetry metrics must be finite")
        return numeric

    @field_validator("observed_at")
    @classmethod
    def observed_timestamp_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("observed_at must include a timezone offset")
        return value

    @model_validator(mode="after")
    def require_at_least_one_measurement(self):
        fields = (
            "distance_remaining_m", "estimated_time_remaining_s", "navigation_time_s",
            "number_of_recoveries", "current_x", "current_y", "current_yaw_rad",
            "position_tracking_error_m", "heading_tracking_error_rad",
        )
        if not any(getattr(self, field) is not None for field in fields):
            raise ValueError("at least one Nav2 telemetry measurement is required")
        return self


class Ros2MissionTelemetryOut(Ros2MissionTelemetryIn):
    telemetry_id: str
    mission_id: str
    received_at: datetime

    model_config = ConfigDict(from_attributes=True)


class Ros2MissionSummaryOut(BaseModel):
    mission_id: str
    robot_id: str
    mission_status: str
    simulation_only: bool
    telemetry_sample_count: int
    first_sequence: int | None
    last_sequence: int | None
    first_observed_at: datetime | None
    last_observed_at: datetime | None
    telemetry_span_seconds: float | None
    first_distance_remaining_m: float | None
    latest_distance_remaining_m: float | None
    distance_remaining_reduction_m: float | None
    max_number_of_recoveries: int | None
    latest_current_x: float | None
    latest_current_y: float | None
    latest_current_yaw_rad: float | None
    mean_abs_position_tracking_error_m: float | None
    max_abs_position_tracking_error_m: float | None
    mean_abs_heading_tracking_error_rad: float | None
    max_abs_heading_tracking_error_rad: float | None


class Ros2FleetRobotSummaryOut(BaseModel):
    robot_id: str
    mission_count: int
    telemetry_sample_count: int
    succeeded_missions: int
    failed_missions: int
    canceled_missions: int
    max_number_of_recoveries: int | None
    mean_abs_position_tracking_error_m: float | None
    max_abs_position_tracking_error_m: float | None
    mean_abs_heading_tracking_error_rad: float | None
    max_abs_heading_tracking_error_rad: float | None


class Ros2FleetSummaryOut(BaseModel):
    generated_at: datetime
    simulation_only: bool
    robot_id_filter: str | None
    status_filter: str | None
    created_after: datetime | None
    created_before: datetime | None
    mission_limit: int
    total_missions: int
    unique_robot_count: int
    missions_with_telemetry: int
    telemetry_sample_count: int
    status_counts: dict[str, int]
    max_number_of_recoveries: int | None
    mean_abs_position_tracking_error_m: float | None
    max_abs_position_tracking_error_m: float | None
    mean_abs_heading_tracking_error_rad: float | None
    max_abs_heading_tracking_error_rad: float | None
    robots: list[Ros2FleetRobotSummaryOut]


class Ros2MissionReplayOut(BaseModel):
    mission_id: str
    replay_mode: str
    read_only: bool
    source: str
    start_sequence: int
    end_sequence: int | None
    sample_count: int
    has_more: bool
    next_start_sequence: int | None
    samples: list[Ros2MissionTelemetryOut]


class Ros2MissionOut(BaseModel):
    mission_id: str
    robot_id: str
    frame_id: str
    target_x: float
    target_y: float
    target_yaw: float
    simulation_only: bool
    status: str
    expires_at: datetime
    claimed_by: str | None
    result_message: str
    created_at: datetime
    updated_at: datetime


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _validate_asset_json_object(value: dict[str, Any], max_bytes: int, field_name: str) -> None:
    if not isinstance(value, dict):
        raise ValueError(f"{field_name} must be a JSON object")
    try:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must contain finite JSON-compatible values") from exc
    if len(encoded.encode("utf-8")) > max_bytes:
        raise ValueError(f"{field_name} exceeds the {max_bytes}-byte limit")


def _record_asset_change(
    session: Session,
    asset: AssetRow,
    event_type: str,
    changes: dict[str, Any],
) -> None:
    _validate_asset_json_object(changes, 65536, "asset change event")
    session.add(AssetChangeRow(
        event_id=str(uuid.uuid4()),
        asset_id=asset.asset_id,
        event_type=event_type,
        occurred_at=_utc_now().isoformat(),
        changes_json=json.dumps(changes, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
    ))


def _asset_change_out(row: AssetChangeRow) -> AssetChangeOut:
    return AssetChangeOut(
        event_id=row.event_id,
        asset_id=row.asset_id,
        event_type=row.event_type,
        occurred_at=datetime.fromisoformat(row.occurred_at),
        changes=json.loads(row.changes_json),
    )


def _asset_out(row: AssetRow) -> AssetOut:
    return AssetOut(
        asset_id=row.asset_id,
        domain=row.domain,
        site_id=row.site_id,
        asset_tag=row.asset_tag,
        name=row.name,
        asset_type=row.asset_type,
        parent_asset_id=row.parent_asset_id,
        status=row.status,
        location=json.loads(row.location_json or "{}"),
        metadata=json.loads(row.metadata_json or "{}"),
        created_at=datetime.fromisoformat(row.created_at),
        updated_at=datetime.fromisoformat(row.updated_at),
        retired_at=datetime.fromisoformat(row.retired_at) if row.retired_at else None,
        retirement_reason=row.retirement_reason,
    )


def _asset_pose_out(row: AssetPoseSampleRow) -> AssetPoseSampleOut:
    return AssetPoseSampleOut(
        event_id=row.event_id,
        asset_id=row.asset_id,
        credential_id=row.credential_id,
        device_id=row.device_id,
        site_id=row.site_id,
        domain=row.domain,
        source_id=row.source_id,
        observed_at=datetime.fromisoformat(row.observed_at),
        received_at=datetime.fromisoformat(row.received_at),
        quality=row.quality,
        spatial_pose=SpatialPoseOut(
            frame_id=row.frame_id,
            position=SpatialPositionOut(
                x=row.position_x, y=row.position_y, z=row.position_z,
            ),
            orientation=SpatialOrientationOut(
                x=row.orientation_x, y=row.orientation_y,
                z=row.orientation_z, w=row.orientation_w,
            ),
        ),
    )

def _resolve_active_asset(
    session: Session,
    asset_id: str | None,
    *,
    domain: Domain,
    source_id: str,
) -> AssetRow | None:
    if asset_id is None:
        return None
    asset = session.get(AssetRow, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="asset_id is not registered")
    if asset.status != "active":
        raise HTTPException(status_code=409, detail="retired assets cannot receive new observations or inspections")
    if asset.domain != domain.value:
        raise HTTPException(status_code=409, detail="asset domain does not match the event domain")
    if asset.asset_tag != source_id:
        raise HTTPException(status_code=409, detail="source_id must match the registered asset_tag")
    return asset


def _observation_payload_matches(row: ObservationRow, payload: ObservationIn) -> bool:
    """Return true only when an existing event ID has identical normalized content."""
    try:
        stored_time = datetime.fromisoformat(row.observed_at)
        incoming_time = payload.observed_at
        if stored_time.tzinfo is None or stored_time.utcoffset() is None:
            return False
        same_time = stored_time.astimezone(timezone.utc) == incoming_time.astimezone(timezone.utc)
        return bool(
            row.asset_id == payload.asset_id
            and row.domain == payload.domain.value
            and row.source_id == payload.source_id
            and row.metric == payload.metric
            and math.isclose(row.value, payload.value, rel_tol=1e-12, abs_tol=1e-12)
            and row.unit == payload.unit
            and same_time
            and math.isclose(row.quality, payload.quality, rel_tol=1e-12, abs_tol=1e-12)
        )
    except (AttributeError, TypeError, ValueError, OverflowError):
        return False


def _device_pose_payload_matches(
    row: AssetPoseSampleRow,
    credential: DeviceCredentialRow,
    payload: DevicePoseIn,
) -> bool:
    pose = payload.spatial_pose
    position = pose["position"]
    orientation = pose["orientation"]
    try:
        stored_time = datetime.fromisoformat(row.observed_at)
        incoming_time = payload.observed_at
        if stored_time.tzinfo is None or stored_time.utcoffset() is None:
            return False
        return bool(
            row.asset_id == credential.asset_id
            and row.credential_id == credential.credential_id
            and row.device_id == credential.device_id
            and row.site_id == credential.site_id
            and row.domain == credential.domain
            and row.source_id == credential.source_id
            and row.frame_id == pose["frame_id"]
            and math.isclose(row.position_x, position["x"], rel_tol=1e-12, abs_tol=1e-12)
            and math.isclose(row.position_y, position["y"], rel_tol=1e-12, abs_tol=1e-12)
            and math.isclose(row.position_z, position["z"], rel_tol=1e-12, abs_tol=1e-12)
            and math.isclose(row.orientation_x, orientation["x"], rel_tol=1e-12, abs_tol=1e-12)
            and math.isclose(row.orientation_y, orientation["y"], rel_tol=1e-12, abs_tol=1e-12)
            and math.isclose(row.orientation_z, orientation["z"], rel_tol=1e-12, abs_tol=1e-12)
            and math.isclose(row.orientation_w, orientation["w"], rel_tol=1e-12, abs_tol=1e-12)
            and stored_time.astimezone(timezone.utc) == incoming_time.astimezone(timezone.utc)
            and math.isclose(row.quality, payload.quality, rel_tol=1e-12, abs_tol=1e-12)
        )
    except (AttributeError, TypeError, ValueError, OverflowError):
        return False

def create_app(
    database_url: str | None = None,
    api_key: str | None = None,
) -> FastAPI:
    """Create an API instance; configuration defaults to environment variables."""
    db_url = database_url or os.getenv("BARI_PI_DATABASE_URL", "sqlite:///./bari-pi.db")
    configured_key = api_key if api_key is not None else os.getenv("BARI_PI_API_KEY")
    engine, session_factory = build_database(db_url)

    app = FastAPI(
        title="BARI Physical Intelligence API",
        version="0.23.0",
        description="Governed observation, decision and simulation API. No physical actuation.",
    )
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.api_key = configured_key

    console_dir = Path(__file__).resolve().parent / "console"
    app.mount(
        "/console/assets",
        StaticFiles(directory=str(console_dir), check_dir=True),
        name="bari-pi-console-assets",
    )

    @app.get("/console", response_class=HTMLResponse, include_in_schema=False)
    def operator_console():
        # The console is only an unauthenticated static shell. Data APIs remain
        # protected by X-API-Key; the browser holds the key in memory only.
        page = (console_dir / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(
            content=page,
            headers={
                "Content-Security-Policy": (
                    "default-src 'none'; script-src 'self'; style-src 'self'; "
                    "connect-src 'self'; img-src 'self' data:; font-src 'self'; "
                    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
                ),
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-store",
            },
        )

    @app.exception_handler(RequestValidationError)
    async def safe_validation_error_handler(_request: Request, exc: RequestValidationError):
        # Do not echo attacker-controlled input or Pydantic exception objects.
        # In particular, JSON cannot encode NaN/Infinity from hostile payloads.
        safe_errors = [
            {key: error[key] for key in ("loc", "msg", "type") if key in error}
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": safe_errors})

    @app.on_event("startup")
    def startup() -> None:
        auto_create = os.getenv("BARI_PI_AUTO_CREATE_SCHEMA", "true").lower() in {"1", "true", "yes"}
        if auto_create:
            from .db import Base
            Base.metadata.create_all(bind=app.state.engine)

    @app.on_event("shutdown")
    def shutdown() -> None:
        app.state.engine.dispose()

    def session_dependency(request: Request):
        session = request.app.state.session_factory()
        try:
            yield session
        finally:
            session.close()

    def require_api_key(
        request: Request,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> None:
        expected = request.app.state.api_key
        if not expected:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="API authentication is not configured; set BARI_PI_API_KEY",
            )
        if not x_api_key or not hmac.compare_digest(x_api_key, expected):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")

    def persist_decision(
        session: Session,
        action: str,
        target_id: str,
        action_class: ActionClass,
        approval: ApprovalIn | None,
    ):
        approval_value = None
        if approval is not None:
            approval_value = Approval(
                approval_id=approval.approval_id,
                action=approval.action,
                target_id=approval.target_id,
                approved_by=approval.approved_by,
                expires_at=approval.expires_at,
            )
        decision = PolicyEngine().decide(
            action=action,
            target_id=target_id,
            action_class=action_class,
            approval=approval_value,
        )
        audit_id = str(uuid.uuid4())
        session.add(AuditRow(
            audit_id=audit_id,
            action=action,
            target_id=target_id,
            action_class=action_class.value,
            allowed=decision.allowed,
            reason=decision.reason,
            audit_digest=decision.audit_digest,
            created_at=_utc_now().isoformat(),
        ))
        session.commit()
        return decision, audit_id

    @app.get("/health")
    def health(session: Session = Depends(session_dependency)):
        try:
            session.execute(text("SELECT 1"))
            return {"status": "ok", "service": "bari-physical-intelligence-api"}
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Database unavailable") from exc

    def _validate_asset_parent(
        parent_asset_id: str | None,
        *,
        domain: Domain,
        site_id: str,
        current_asset_id: str | None = None,
        session: Session,
    ) -> None:
        if parent_asset_id is None:
            return
        visited = {current_asset_id} if current_asset_id else set()
        cursor_id: str | None = parent_asset_id
        depth = 0
        while cursor_id is not None:
            if cursor_id in visited:
                raise HTTPException(status_code=409, detail="asset hierarchy cycle detected")
            visited.add(cursor_id)
            parent = session.get(AssetRow, cursor_id)
            if parent is None:
                raise HTTPException(status_code=404, detail="parent asset is not registered")
            if parent.status != "active":
                raise HTTPException(status_code=409, detail="parent asset must be active")
            if parent.domain != domain.value or parent.site_id != site_id:
                raise HTTPException(status_code=409, detail="parent asset must share the same domain and site")
            cursor_id = parent.parent_asset_id
            depth += 1
            if depth > 50:
                raise HTTPException(status_code=422, detail="asset hierarchy exceeds the 50-level limit")

    @app.post(
        "/v1/assets",
        response_model=AssetOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_api_key)],
    )
    def create_asset(payload: AssetCreateIn, session: Session = Depends(session_dependency)):
        _validate_asset_parent(
            payload.parent_asset_id,
            domain=payload.domain,
            site_id=payload.site_id,
            session=session,
        )
        asset = AssetRow(
            asset_id=str(uuid.uuid4()),
            domain=payload.domain.value,
            site_id=payload.site_id,
            asset_tag=payload.asset_tag,
            name=payload.name,
            asset_type=payload.asset_type,
            parent_asset_id=payload.parent_asset_id,
            status="active",
            location_json=json.dumps(payload.location, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
            metadata_json=json.dumps(payload.metadata, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
            created_at=_utc_now().isoformat(),
            updated_at=_utc_now().isoformat(),
            retired_at=None,
            retirement_reason=None,
        )
        session.add(asset)
        try:
            session.flush()
            _record_asset_change(
                session,
                asset,
                "created",
                {"snapshot": {
                    "domain": asset.domain,
                    "site_id": asset.site_id,
                    "asset_tag": asset.asset_tag,
                    "name": asset.name,
                    "asset_type": asset.asset_type,
                    "parent_asset_id": asset.parent_asset_id,
                    "status": asset.status,
                    "location": payload.location,
                    "metadata": payload.metadata,
                }},
            )
            session.commit()
            session.refresh(asset)
        except IntegrityError as exc:
            session.rollback()
            raise HTTPException(
                status_code=409,
                detail="asset tag already exists for this domain and site",
            ) from exc
        return _asset_out(asset)

    @app.get(
        "/v1/assets",
        response_model=AssetListOut,
        dependencies=[Depends(require_api_key)],
    )
    def list_assets(
        domain: Domain | None = None,
        site_id: str | None = Query(default=None, min_length=1, max_length=128),
        asset_type: str | None = Query(default=None, min_length=1, max_length=64),
        status_filter: str | None = Query(default="active", alias="status", pattern="^(active|retired)$"),
        parent_asset_id: str | None = Query(default=None, min_length=36, max_length=36),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0, le=100_000),
        session: Session = Depends(session_dependency),
    ):
        statement = select(AssetRow)
        count_statement = select(func.count(AssetRow.asset_id))
        predicates = []
        if domain is not None:
            predicates.append(AssetRow.domain == domain.value)
        if site_id is not None:
            predicates.append(AssetRow.site_id == site_id)
        if asset_type is not None:
            predicates.append(AssetRow.asset_type == asset_type)
        if status_filter is not None:
            predicates.append(AssetRow.status == status_filter)
        if parent_asset_id is not None:
            predicates.append(AssetRow.parent_asset_id == parent_asset_id)
        for predicate in predicates:
            statement = statement.where(predicate)
            count_statement = count_statement.where(predicate)
        total = int(session.scalar(count_statement) or 0)
        statement = statement.order_by(AssetRow.site_id, AssetRow.asset_tag).offset(offset).limit(limit)
        rows = list(session.scalars(statement))
        return AssetListOut(
            total=total,
            limit=limit,
            offset=offset,
            assets=[_asset_out(row) for row in rows],
        )

    @app.get(
        "/v1/sites/{site_id}/spatial-scene",
        response_model=SpatialSceneOut,
        dependencies=[Depends(require_api_key)],
    )
    def read_site_spatial_scene(
        site_id: str,
        frame_id: str = Query(min_length=1, max_length=128),
        include_retired: bool = Query(default=False),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0, le=100_000),
        session: Session = Depends(session_dependency),
    ):
        """Return canonical asset poses in one explicitly declared site frame.

        No transform is inferred from asset hierarchy or from another frame.
        Counts describe this page; total is the full filtered asset count.
        """
        normalized_frame = frame_id.strip()
        normalized_site = site_id.strip()
        if not normalized_frame or not normalized_site:
            raise HTTPException(status_code=422, detail="site_id and frame_id must be non-empty")

        predicates = [AssetRow.site_id == normalized_site]
        if not include_retired:
            predicates.append(AssetRow.status == "active")
        total = int(session.scalar(
            select(func.count(AssetRow.asset_id)).where(*predicates)
        ) or 0)
        rows = list(session.scalars(
            select(AssetRow)
            .where(*predicates)
            .order_by(AssetRow.asset_tag, AssetRow.asset_id)
            .offset(offset)
            .limit(limit)
        ))

        latest_pose_by_asset: dict[str, AssetPoseSampleRow] = {}
        asset_ids = [row.asset_id for row in rows]
        if asset_ids:
            ranked_poses = select(
                AssetPoseSampleRow.event_id.label("event_id"),
                func.row_number().over(
                    partition_by=AssetPoseSampleRow.asset_id,
                    order_by=(
                        AssetPoseSampleRow.observed_at.desc(),
                        AssetPoseSampleRow.event_id.desc(),
                    ),
                ).label("pose_rank"),
            ).where(AssetPoseSampleRow.asset_id.in_(asset_ids)).subquery()
            latest_rows = list(session.scalars(
                select(AssetPoseSampleRow).where(
                    AssetPoseSampleRow.event_id.in_(
                        select(ranked_poses.c.event_id).where(ranked_poses.c.pose_rank == 1)
                    )
                )
            ))
            latest_pose_by_asset = {sample.asset_id: sample for sample in latest_rows}
        assets: list[SpatialSceneAssetOut] = []
        counts = {"placed": 0, "unplaced": 0, "different_frame": 0, "invalid": 0}
        for row in rows:
            pose = None
            geometry = None
            declared_frame_id = None
            pose_source = "none"
            pose_observed_at = None
            pose_quality = None
            try:
                location = json.loads(row.location_json)
                if not isinstance(location, dict):
                    raise ValueError("stored location is not an object")
                parsed_pose = parse_spatial_pose(location)
                parsed_geometry = parse_spatial_geometry(location)
                geometry = (
                    SpatialGeometryOut(**parsed_geometry.as_dict())
                    if parsed_geometry is not None
                    else None
                )
                latest_pose = latest_pose_by_asset.get(row.asset_id)
                if latest_pose is not None:
                    pose_source = "telemetry"
                    pose_observed_at = datetime.fromisoformat(latest_pose.observed_at)
                    pose_quality = latest_pose.quality
                    declared_frame_id = latest_pose.frame_id
                    if latest_pose.frame_id == normalized_frame:
                        placement_status = "placed"
                        pose = SpatialPoseOut(
                            frame_id=latest_pose.frame_id,
                            position=SpatialPositionOut(
                                x=latest_pose.position_x, y=latest_pose.position_y, z=latest_pose.position_z,
                            ),
                            orientation=SpatialOrientationOut(
                                x=latest_pose.orientation_x, y=latest_pose.orientation_y,
                                z=latest_pose.orientation_z, w=latest_pose.orientation_w,
                            ),
                        )
                    else:
                        placement_status = "different_frame"
                elif parsed_pose is None:
                    placement_status = "unplaced"
                else:
                    pose_source = "asset_location"
                    declared_frame_id = parsed_pose.frame_id
                    if parsed_pose.frame_id == normalized_frame:
                        placement_status = "placed"
                        pose_dict = parsed_pose.as_dict()
                        pose = SpatialPoseOut(
                            frame_id=pose_dict["frame_id"],
                            position=SpatialPositionOut(**pose_dict["position"]),
                            orientation=SpatialOrientationOut(**pose_dict["orientation"]),
                        )
                    else:
                        placement_status = "different_frame"
            except (TypeError, ValueError):
                placement_status = "invalid"
                pose_source = "none"
                pose_observed_at = None
                pose_quality = None

            counts[placement_status] += 1
            assets.append(SpatialSceneAssetOut(
                asset_id=row.asset_id,
                domain=row.domain,
                site_id=row.site_id,
                asset_tag=row.asset_tag,
                name=row.name,
                asset_type=row.asset_type,
                parent_asset_id=row.parent_asset_id,
                status=row.status,
                placement_status=placement_status,
                declared_frame_id=declared_frame_id,
                spatial_pose=pose,
                spatial_geometry=geometry,
                pose_source=pose_source,
                pose_observed_at=pose_observed_at,
                pose_quality=pose_quality,
            ))

        return SpatialSceneOut(
            generated_at=_utc_now(),
            site_id=normalized_site,
            frame_id=normalized_frame,
            include_retired=include_retired,
            total=total,
            limit=limit,
            offset=offset,
            returned_count=len(assets),
            placed_count=counts["placed"],
            unplaced_count=counts["unplaced"],
            different_frame_count=counts["different_frame"],
            invalid_pose_count=counts["invalid"],
            assets=assets,
        )

    @app.get(
        "/v1/assets/{asset_id}",
        response_model=AssetOut,
        dependencies=[Depends(require_api_key)],
    )
    def get_asset(asset_id: str, session: Session = Depends(session_dependency)):
        try:
            normalized_id = str(uuid.UUID(asset_id))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="asset not found") from exc
        asset = session.get(AssetRow, normalized_id)
        if asset is None:
            raise HTTPException(status_code=404, detail="asset not found")
        return _asset_out(asset)

    @app.get(
        "/v1/assets/{asset_id}/pose-history",
        response_model=AssetPoseListOut,
        dependencies=[Depends(require_api_key)],
    )
    def list_asset_pose_history(
        asset_id: str,
        frame_id: str | None = Query(default=None, min_length=1, max_length=128),
        start_at: datetime | None = Query(default=None, alias="start"),
        end_at: datetime | None = Query(default=None, alias="end"),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0, le=100_000),
        session: Session = Depends(session_dependency),
    ):
        """Read a bounded chronological pose history; no frame transforms are applied."""
        try:
            normalized_id = str(uuid.UUID(asset_id))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="asset not found") from exc
        if session.get(AssetRow, normalized_id) is None:
            raise HTTPException(status_code=404, detail="asset not found")
        normalized_frame = frame_id.strip() if frame_id is not None else None
        if frame_id is not None and not normalized_frame:
            raise HTTPException(status_code=422, detail="frame_id must be non-empty")
        for name, value in (("start", start_at), ("end", end_at)):
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise HTTPException(status_code=422, detail=f"{name} must include a timezone offset")
        if start_at is not None and end_at is not None:
            if end_at.astimezone(timezone.utc) <= start_at.astimezone(timezone.utc):
                raise HTTPException(status_code=422, detail="end must be later than start")

        predicates = [AssetPoseSampleRow.asset_id == normalized_id]
        if normalized_frame is not None:
            predicates.append(AssetPoseSampleRow.frame_id == normalized_frame)
        if start_at is not None:
            predicates.append(AssetPoseSampleRow.observed_at >= start_at.astimezone(timezone.utc).isoformat())
        if end_at is not None:
            predicates.append(AssetPoseSampleRow.observed_at < end_at.astimezone(timezone.utc).isoformat())
        total = int(session.scalar(
            select(func.count(AssetPoseSampleRow.event_id)).where(*predicates)
        ) or 0)
        rows = list(session.scalars(
            select(AssetPoseSampleRow)
            .where(*predicates)
            .order_by(AssetPoseSampleRow.observed_at, AssetPoseSampleRow.event_id)
            .offset(offset)
            .limit(limit)
        ))
        return AssetPoseListOut(
            generated_at=_utc_now(),
            asset_id=normalized_id,
            frame_id=normalized_frame,
            total=total,
            limit=limit,
            offset=offset,
            poses=[_asset_pose_out(row) for row in rows],
        )
    @app.get(
        "/v1/assets/{asset_id}/pose-quality",
        response_model=AssetPoseQualityOut,
        dependencies=[Depends(require_api_key)],
    )
    def read_asset_pose_quality(
        asset_id: str,
        lookback_hours: int = Query(default=24, ge=1, le=720),
        min_quality: float = Query(default=0.5, ge=0.0, le=1.0),
        max_speed_mps: float = Query(default=2.0, gt=0.0, le=1000.0),
        limit: int = Query(default=500, ge=1, le=5000),
        session: Session = Depends(session_dependency),
    ):
        """Summarize pose telemetry consistency; descriptive only, not a safety alarm."""
        try:
            normalized_id = str(uuid.UUID(asset_id))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="asset not found") from exc
        if session.get(AssetRow, normalized_id) is None:
            raise HTTPException(status_code=404, detail="asset not found")
        now = _utc_now()
        window_start = now - timedelta(hours=lookback_hours)
        all_count = int(session.scalar(
            select(func.count(AssetPoseSampleRow.event_id)).where(
                AssetPoseSampleRow.asset_id == normalized_id,
                AssetPoseSampleRow.observed_at >= window_start.isoformat(),
            )
        ) or 0)
        rows_desc = list(session.scalars(
            select(AssetPoseSampleRow)
            .where(
                AssetPoseSampleRow.asset_id == normalized_id,
                AssetPoseSampleRow.observed_at >= window_start.isoformat(),
            )
            .order_by(AssetPoseSampleRow.observed_at.desc(), AssetPoseSampleRow.event_id.desc())
            .limit(limit + 1)
        ))
        truncated = all_count > limit
        rows = list(reversed(rows_desc[:limit]))
        frame_counts: dict[str, int] = {}
        valid: list[tuple[AssetPoseSampleRow, datetime]] = []
        invalid_timestamp_count = 0
        for row in rows:
            frame_counts[row.frame_id] = frame_counts.get(row.frame_id, 0) + 1
            try:
                observed = datetime.fromisoformat(row.observed_at)
                if observed.tzinfo is None or observed.utcoffset() is None:
                    raise ValueError("pose timestamp is not timezone-aware")
                valid.append((row, observed.astimezone(timezone.utc)))
            except (TypeError, ValueError):
                invalid_timestamp_count += 1

        valid_qualities = [row.quality for row, _ in valid if math.isfinite(row.quality)]
        mean_quality = (sum(valid_qualities) / len(valid_qualities)) if valid_qualities else None
        below_quality_count = sum(1 for value in valid_qualities if value < min_quality)
        qualified = [(row, observed) for row, observed in valid if row.quality >= min_quality]

        intervals: list[float] = []
        speeds: list[float] = []
        angular_rates: list[float] = []
        frame_transitions = 0
        for (previous, previous_time), (current, current_time) in zip(qualified, qualified[1:]):
            delta = (current_time - previous_time).total_seconds()
            if delta <= 0:
                continue
            if current.frame_id != previous.frame_id:
                frame_transitions += 1
                continue
            intervals.append(delta)
            distance = math.sqrt(
                (current.position_x - previous.position_x) ** 2
                + (current.position_y - previous.position_y) ** 2
                + (current.position_z - previous.position_z) ** 2
            )
            speeds.append(distance / delta)
            dot = abs(
                previous.orientation_x * current.orientation_x
                + previous.orientation_y * current.orientation_y
                + previous.orientation_z * current.orientation_z
                + previous.orientation_w * current.orientation_w
            )
            dot = min(1.0, max(0.0, dot))
            angular_rates.append((2.0 * math.acos(dot)) / delta)

        mean_interval = sum(intervals) / len(intervals) if intervals else None
        mean_speed = sum(speeds) / len(speeds) if speeds else None
        mean_angular = sum(angular_rates) / len(angular_rates) if angular_rates else None
        return AssetPoseQualityOut(
            generated_at=now,
            asset_id=normalized_id,
            window_start=window_start,
            lookback_hours=lookback_hours,
            sample_limit=limit,
            min_quality=min_quality,
            max_speed_threshold_mps=max_speed_mps,
            sample_count=len(rows),
            valid_timestamp_count=len(valid),
            invalid_timestamp_count=invalid_timestamp_count,
            truncated=truncated,
            mean_quality=mean_quality,
            below_quality_threshold_count=below_quality_count,
            frame_counts=frame_counts,
            frame_transition_count=frame_transitions,
            interval_count=len(intervals),
            mean_interval_seconds=mean_interval,
            max_interval_seconds=max(intervals) if intervals else None,
            speed_sample_count=len(speeds),
            mean_speed_mps=mean_speed,
            max_speed_mps=max(speeds) if speeds else None,
            above_speed_threshold_count=sum(1 for value in speeds if value > max_speed_mps),
            angular_rate_sample_count=len(angular_rates),
            mean_angular_rate_rad_s=mean_angular,
            max_angular_rate_rad_s=max(angular_rates) if angular_rates else None,
            interpretation=(
                "Descriptive pose-stream consistency only. Same-frame displacement and quaternion changes are calculated "
                "between positive-time intervals with quality at or above the selected threshold. No localization "
                "accuracy, calibrated alarm or physical safety condition is inferred."
            ),
        )
    @app.get(
        "/v1/assets/{asset_id}/digital-twin",
        response_model=AssetDigitalTwinOut,
        dependencies=[Depends(require_api_key)],
    )
    def read_asset_digital_twin(
        asset_id: str,
        lookback_hours: int = Query(default=24, ge=1, le=720),
        stale_after_minutes: int = Query(default=60, ge=1, le=10080),
        min_quality: float = Query(default=0.5, ge=0.0, le=1.0),
        session: Session = Depends(session_dependency),
    ):
        """Return a bounded, read-only asset snapshot from telemetry and inspections."""
        try:
            normalized_id = str(uuid.UUID(asset_id))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="asset not found") from exc
        asset = session.get(AssetRow, normalized_id)
        if asset is None:
            raise HTTPException(status_code=404, detail="asset not found")

        now = _utc_now()
        window_start = now - timedelta(hours=lookback_hours)
        rows = list(session.scalars(
            select(ObservationRow)
            .where(
                ObservationRow.asset_id == normalized_id,
                ObservationRow.observed_at >= window_start.isoformat(),
                ObservationRow.quality >= min_quality,
            )
            .order_by(ObservationRow.observed_at.desc(), ObservationRow.event_id)
            .limit(5001)
        ))
        truncated = len(rows) > 5000
        rows = rows[:5000]
        grouped: dict[tuple[str, str], list[tuple[ObservationRow, datetime]]] = {}
        invalid_timestamps = 0
        for row in rows:
            try:
                observed = datetime.fromisoformat(row.observed_at)
                if observed.tzinfo is None or observed.utcoffset() is None:
                    raise ValueError("stored observation timestamp is not timezone-aware")
                observed = observed.astimezone(timezone.utc)
            except (TypeError, ValueError):
                invalid_timestamps += 1
                continue
            grouped.setdefault((row.metric, row.unit), []).append((row, observed))

        projector = DigitalTwinProjector()
        risk_counts = {"normal": 0, "warning": 0, "critical": 0, "unknown": 0}
        metrics: list[AssetTwinMetricOut] = []
        for (metric_name, unit), samples in sorted(grouped.items()):
            latest_row, latest_observed = samples[0]
            event = Observation(
                event_id=latest_row.event_id,
                asset_id=latest_row.asset_id,
                domain=Domain(latest_row.domain),
                source_id=latest_row.source_id,
                metric=latest_row.metric,
                value=latest_row.value,
                unit=latest_row.unit,
                observed_at=latest_observed,
                quality=latest_row.quality,
            )
            state = projector.project(event, now=now)
            risk_level = state.risk_level.value
            risk_counts[risk_level] = risk_counts.get(risk_level, 0) + 1
            age_seconds = (now - latest_observed).total_seconds()
            if age_seconds < 0:
                freshness = "future_dated"
                telemetry_age = None
            else:
                telemetry_age = age_seconds
                freshness = "stale" if age_seconds > stale_after_minutes * 60 else "fresh"
            values = [float(sample.value) for sample, _observed in samples]
            metrics.append(AssetTwinMetricOut(
                metric=metric_name,
                unit=unit,
                sample_count=len(samples),
                minimum=min(values),
                maximum=max(values),
                mean=sum(values) / len(values),
                latest_value=float(latest_row.value),
                risk_level=risk_level,
                recommendation=state.recommendation,
                observed_at=latest_observed,
                telemetry_age_seconds=telemetry_age,
                freshness=freshness,
            ))

        inspection_count = int(session.scalar(
            select(func.count(InspectionRunRow.inspection_id))
            .where(InspectionRunRow.asset_id == normalized_id)
        ) or 0)
        latest_inspection = session.scalar(
            select(InspectionRunRow)
            .where(InspectionRunRow.asset_id == normalized_id)
            .order_by(InspectionRunRow.created_at.desc(), InspectionRunRow.inspection_id)
            .limit(1)
        )
        observations_considered = len(rows)
        return AssetDigitalTwinOut(
            generated_at=now,
            asset=_asset_out(asset),
            window_start=window_start,
            lookback_hours=lookback_hours,
            stale_after_minutes=stale_after_minutes,
            minimum_quality=min_quality,
            observations_considered=observations_considered,
            invalid_timestamp_count=invalid_timestamps,
            metric_count=len(metrics),
            truncated=truncated,
            risk_counts=risk_counts,
            inspection_count=inspection_count,
            latest_inspection_risk=latest_inspection.risk if latest_inspection else None,
            metrics=metrics,
            interpretation=(
                "Read-only asset snapshot from stored observations and detector-result inspections. "
                "Risk levels use illustrative rules and are not calibrated alarms or safety decisions. "
                "Freshness is based on source observation time; it does not prove sensor health or connectivity."
            ),
        )

    @app.get(
        "/v1/assets/{asset_id}/anomalies",
        response_model=AssetAnomalyOut,
        dependencies=[Depends(require_api_key)],
    )
    def read_asset_anomalies(
        asset_id: str,
        lookback_hours: int = Query(default=24, ge=1, le=720),
        baseline_hours: int = Query(default=168, ge=24, le=8760),
        minimum_baseline_samples: int = Query(default=10, ge=3, le=1000),
        threshold: float = Query(default=3.5, ge=1.0, le=10.0),
        min_quality: float = Query(default=0.5, ge=0.0, le=1.0),
        session: Session = Depends(session_dependency),
    ):
        """Compare recent asset telemetry against a bounded robust historical baseline."""
        try:
            normalized_id = str(uuid.UUID(asset_id))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="asset not found") from exc
        asset = session.get(AssetRow, normalized_id)
        if asset is None:
            raise HTTPException(status_code=404, detail="asset not found")
        if not math.isfinite(threshold) or not math.isfinite(min_quality):
            raise HTTPException(status_code=422, detail="threshold and min_quality must be finite numbers")

        now = _utc_now()
        current_start = now - timedelta(hours=lookback_hours)
        baseline_start = current_start - timedelta(hours=baseline_hours)
        baseline_rows = list(session.scalars(
            select(ObservationRow)
            .where(
                ObservationRow.asset_id == normalized_id,
                ObservationRow.observed_at >= baseline_start.isoformat(),
                ObservationRow.observed_at < current_start.isoformat(),
                ObservationRow.quality >= min_quality,
            )
            .order_by(ObservationRow.observed_at.desc(), ObservationRow.event_id)
            .limit(20_001)
        ))
        current_rows = list(session.scalars(
            select(ObservationRow)
            .where(
                ObservationRow.asset_id == normalized_id,
                ObservationRow.observed_at >= current_start.isoformat(),
                ObservationRow.observed_at <= now.isoformat(),
                ObservationRow.quality >= min_quality,
            )
            .order_by(ObservationRow.observed_at.desc(), ObservationRow.event_id)
            .limit(5_001)
        ))
        truncated = len(baseline_rows) > 20_000 or len(current_rows) > 5_000
        baseline_rows = baseline_rows[:20_000]
        current_rows = current_rows[:5_000]

        baseline_groups: dict[tuple[str, str], list[TelemetryPoint]] = {}
        current_groups: dict[tuple[str, str], list[TelemetryPoint]] = {}
        invalid_timestamps = 0
        for row, destination in (
            *((row, baseline_groups) for row in baseline_rows),
            *((row, current_groups) for row in current_rows),
        ):
            try:
                observed = datetime.fromisoformat(row.observed_at)
                if observed.tzinfo is None or observed.utcoffset() is None:
                    raise ValueError("stored observation timestamp is not timezone-aware")
                observed = observed.astimezone(timezone.utc)
                point = TelemetryPoint(value=row.value, observed_at=observed)
            except (TypeError, ValueError):
                invalid_timestamps += 1
                continue
            destination.setdefault((row.metric, row.unit), []).append(point)

        all_metric_keys = sorted(set(baseline_groups) | set(current_groups))
        if len(all_metric_keys) > 100:
            truncated = True
            all_metric_keys = all_metric_keys[:100]

        metric_results: list[AssetAnomalyMetricOut] = []
        anomaly_count = 0
        for metric_name, unit in all_metric_keys:
            result = analyze_robust_anomalies(
                baseline_groups.get((metric_name, unit), []),
                current_groups.get((metric_name, unit), []),
                threshold=threshold,
                minimum_baseline_samples=minimum_baseline_samples,
            )
            anomaly_points = [
                AssetAnomalyPointOut(
                    value=point.value,
                    observed_at=point.observed_at,
                    score=point.score,
                    direction=point.direction,
                    is_anomaly=point.is_anomaly,
                    reason=point.reason,
                )
                for point in result.points
                if point.is_anomaly
            ]
            anomaly_count += len(anomaly_points)
            metric_results.append(AssetAnomalyMetricOut(
                metric=metric_name,
                unit=unit,
                baseline_count=result.baseline_count,
                current_count=result.current_count,
                minimum_baseline_samples=result.minimum_baseline_samples,
                baseline_median=result.baseline_median,
                robust_scale=result.robust_scale,
                scale_method=result.scale_method,
                baseline_status=result.baseline_status,
                threshold=result.threshold,
                anomaly_count=result.anomaly_count,
                anomalies=anomaly_points[:500],
            ))

        return AssetAnomalyOut(
            generated_at=now,
            asset=_asset_out(asset),
            baseline_start=baseline_start,
            baseline_end=current_start,
            current_start=current_start,
            current_end=now,
            baseline_hours=baseline_hours,
            lookback_hours=lookback_hours,
            minimum_quality=min_quality,
            minimum_baseline_samples=minimum_baseline_samples,
            threshold=threshold,
            baseline_sample_count=min(len(baseline_rows), 20_000),
            current_sample_count=min(len(current_rows), 5_000),
            metric_count=len(metric_results),
            anomaly_count=anomaly_count,
            invalid_timestamp_count=invalid_timestamps,
            truncated=truncated or any(item.anomaly_count > 500 for item in metric_results),
            metrics=metric_results,
            interpretation=(
                "Statistical deviation candidates from a prior per-asset metric/unit baseline using "
                "median absolute deviation with IQR fallback. Metrics with insufficient baseline "
                "remain unevaluated. Results are not trained predictive-maintenance predictions, "
                "calibrated alarms, fault diagnoses or safety decisions."
            ),
        )

    @app.get(
        "/v1/assets/{asset_id}/children",
        response_model=AssetListOut,
        dependencies=[Depends(require_api_key)],
    )
    def list_asset_children(
        asset_id: str,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0, le=100_000),
        status_filter: str | None = Query(default=None, alias="status", pattern="^(active|retired)$"),
        session: Session = Depends(session_dependency),
    ):
        try:
            normalized_id = str(uuid.UUID(asset_id))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="asset not found") from exc
        if session.get(AssetRow, normalized_id) is None:
            raise HTTPException(status_code=404, detail="asset not found")
        statement = select(AssetRow).where(AssetRow.parent_asset_id == normalized_id)
        count_statement = select(func.count(AssetRow.asset_id)).where(AssetRow.parent_asset_id == normalized_id)
        if status_filter is not None:
            statement = statement.where(AssetRow.status == status_filter)
            count_statement = count_statement.where(AssetRow.status == status_filter)
        total = int(session.scalar(count_statement) or 0)
        rows = list(session.scalars(
            statement.order_by(AssetRow.site_id, AssetRow.asset_tag).offset(offset).limit(limit)
        ))
        return AssetListOut(
            total=total, limit=limit, offset=offset,
            assets=[_asset_out(row) for row in rows],
        )

    @app.get(
        "/v1/assets/{asset_id}/history",
        response_model=list[AssetChangeOut],
        dependencies=[Depends(require_api_key)],
    )
    def asset_change_history(
        asset_id: str,
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(session_dependency),
    ):
        try:
            normalized_id = str(uuid.UUID(asset_id))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="asset not found") from exc
        if session.get(AssetRow, normalized_id) is None:
            raise HTTPException(status_code=404, detail="asset not found")
        rows = list(session.scalars(
            select(AssetChangeRow)
            .where(AssetChangeRow.asset_id == normalized_id)
            .order_by(AssetChangeRow.occurred_at, AssetChangeRow.event_id)
            .limit(limit)
        ))
        return [_asset_change_out(row) for row in rows]

    @app.get(
        "/v1/assets/{asset_id}/observations",
        response_model=AssetObservationListOut,
        dependencies=[Depends(require_api_key)],
    )
    def list_asset_observations(
        asset_id: str,
        metric: str | None = Query(default=None, min_length=1, max_length=128),
        start_at: datetime | None = None,
        end_at: datetime | None = None,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0, le=100_000),
        session: Session = Depends(session_dependency),
    ):
        try:
            normalized_id = str(uuid.UUID(asset_id))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="asset not found") from exc
        if session.get(AssetRow, normalized_id) is None:
            raise HTTPException(status_code=404, detail="asset not found")
        for name, value in (("start_at", start_at), ("end_at", end_at)):
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise HTTPException(status_code=422, detail=f"{name} must include a timezone offset")
        if start_at and end_at and start_at > end_at:
            raise HTTPException(status_code=422, detail="start_at must not be later than end_at")
        statement = select(ObservationRow).where(ObservationRow.asset_id == normalized_id)
        count_statement = select(func.count(ObservationRow.event_id)).where(
            ObservationRow.asset_id == normalized_id
        )
        if metric is not None:
            statement = statement.where(ObservationRow.metric == metric)
            count_statement = count_statement.where(ObservationRow.metric == metric)
        if start_at is not None:
            normalized_start = start_at.astimezone(timezone.utc).isoformat()
            statement = statement.where(ObservationRow.observed_at >= normalized_start)
            count_statement = count_statement.where(ObservationRow.observed_at >= normalized_start)
        if end_at is not None:
            normalized_end = end_at.astimezone(timezone.utc).isoformat()
            statement = statement.where(ObservationRow.observed_at <= normalized_end)
            count_statement = count_statement.where(ObservationRow.observed_at <= normalized_end)
        total = int(session.scalar(count_statement) or 0)
        rows = list(session.scalars(
            statement.order_by(ObservationRow.observed_at.desc(), ObservationRow.event_id)
            .offset(offset).limit(limit)
        ))
        return AssetObservationListOut(
            total=total,
            limit=limit,
            offset=offset,
            observations=[ObservationOut.model_validate(row) for row in rows],
        )

    @app.patch(
        "/v1/assets/{asset_id}",
        response_model=AssetOut,
        dependencies=[Depends(require_api_key)],
    )
    def update_asset(asset_id: str, payload: AssetUpdateIn, session: Session = Depends(session_dependency)):
        try:
            normalized_id = str(uuid.UUID(asset_id))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="asset not found") from exc
        asset = session.get(AssetRow, normalized_id)
        if asset is None:
            raise HTTPException(status_code=404, detail="asset not found")
        if asset.status != "active":
            raise HTTPException(status_code=409, detail="retired assets cannot be modified")
        before = {
            "name": asset.name,
            "asset_type": asset.asset_type,
            "parent_asset_id": asset.parent_asset_id,
            "location": json.loads(asset.location_json or "{}"),
            "metadata": json.loads(asset.metadata_json or "{}"),
        }
        supplied = payload.model_fields_set
        if "name" in supplied:
            if payload.name is None:
                raise HTTPException(status_code=422, detail="name cannot be null")
            asset.name = payload.name
        if "asset_type" in supplied:
            if payload.asset_type is None:
                raise HTTPException(status_code=422, detail="asset_type cannot be null")
            asset.asset_type = payload.asset_type
        if "parent_asset_id" in supplied:
            _validate_asset_parent(
                payload.parent_asset_id,
                domain=Domain(asset.domain),
                site_id=asset.site_id,
                current_asset_id=asset.asset_id,
                session=session,
            )
            asset.parent_asset_id = payload.parent_asset_id
        if "location" in supplied:
            if payload.location is None:
                raise HTTPException(status_code=422, detail="location must be a JSON object")
            asset.location_json = json.dumps(payload.location, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        if "metadata" in supplied:
            if payload.metadata is None:
                raise HTTPException(status_code=422, detail="metadata must be a JSON object")
            asset.metadata_json = json.dumps(payload.metadata, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        after = {
            "name": asset.name,
            "asset_type": asset.asset_type,
            "parent_asset_id": asset.parent_asset_id,
            "location": json.loads(asset.location_json or "{}"),
            "metadata": json.loads(asset.metadata_json or "{}"),
        }
        changes = {
            key: {"before": before[key], "after": after[key]}
            for key in before
            if before[key] != after[key]
        }
        if not changes:
            return _asset_out(asset)
        asset.updated_at = _utc_now().isoformat()
        _record_asset_change(session, asset, "updated", changes)
        session.commit()
        session.refresh(asset)
        return _asset_out(asset)

    @app.post(
        "/v1/assets/{asset_id}/retire",
        response_model=AssetOut,
        dependencies=[Depends(require_api_key)],
    )
    def retire_asset(asset_id: str, payload: AssetRetireIn, session: Session = Depends(session_dependency)):
        try:
            normalized_id = str(uuid.UUID(asset_id))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="asset not found") from exc
        asset = session.get(AssetRow, normalized_id)
        if asset is None:
            raise HTTPException(status_code=404, detail="asset not found")
        if asset.status == "retired":
            raise HTTPException(status_code=409, detail="asset is already retired")
        active_children = session.scalar(
            select(func.count(AssetRow.asset_id)).where(
                AssetRow.parent_asset_id == normalized_id,
                AssetRow.status == "active",
            )
        ) or 0
        if active_children:
            raise HTTPException(
                status_code=409,
                detail="retire active child assets before retiring their parent",
            )
        retired_at = _utc_now().isoformat()
        asset.status = "retired"
        asset.updated_at = retired_at
        asset.retired_at = retired_at
        asset.retirement_reason = payload.reason
        _record_asset_change(
            session,
            asset,
            "retired",
            {
                "status": {"before": "active", "after": "retired"},
                "retirement_reason": payload.reason,
                "retired_at": retired_at,
            },
        )
        session.commit()
        session.refresh(asset)
        return _asset_out(asset)

    @app.post(
        "/v1/device-credentials",
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_api_key)],
    )
    def issue_device_credential(
        payload: DeviceCredentialCreateIn,
        session: Session = Depends(session_dependency),
    ):
        """Issue a one-time machine token bound to one active asset and source."""
        asset = session.get(AssetRow, payload.asset_id)
        if asset is None:
            raise HTTPException(status_code=404, detail="asset_id is not registered")
        if asset.status != "active":
            raise HTTPException(status_code=409, detail="device credentials require an active asset")
        if (
            asset.site_id != payload.site_id
            or asset.domain != payload.domain.value
            or asset.asset_tag != payload.source_id
        ):
            raise HTTPException(status_code=409, detail="credential scope must match the registered asset")
        now = _utc_now()
        expires_at = payload.expires_at.astimezone(timezone.utc)
        if expires_at <= now or expires_at > now + timedelta(days=365):
            raise HTTPException(status_code=422, detail="credential expiry must be within the next 365 days")
        raw_token = secrets.token_urlsafe(32)
        row = DeviceCredentialRow(
            credential_id=str(uuid.uuid4()),
            device_id=payload.device_id,
            site_id=payload.site_id,
            domain=payload.domain.value,
            source_id=payload.source_id,
            asset_id=payload.asset_id,
            token_sha256=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
            created_at=now.isoformat(),
            expires_at=expires_at.isoformat(),
            revoked_at=None,
            last_used_at=None,
        )
        session.add(row)
        session.add(DeviceCredentialEventRow(
            event_id=str(uuid.uuid4()),
            credential_id=row.credential_id,
            event_type="issued",
            occurred_at=now.isoformat(),
            details_json=json.dumps({
                "device_id": row.device_id,
                "site_id": row.site_id,
                "domain": row.domain,
                "source_id": row.source_id,
                "asset_id": row.asset_id,
                "expires_at": row.expires_at,
            }, sort_keys=True),
        ))
        session.commit()
        return {
            "credential_id": row.credential_id,
            "device_id": row.device_id,
            "site_id": row.site_id,
            "domain": row.domain,
            "source_id": row.source_id,
            "asset_id": row.asset_id,
            "created_at": row.created_at,
            "expires_at": row.expires_at,
            "device_token": raw_token,
            "token_disclosure": "shown_once",
        }

    @app.get(
        "/v1/device-credentials",
        dependencies=[Depends(require_api_key)],
    )
    def list_device_credentials(
        device_id: str | None = Query(default=None, min_length=1, max_length=128),
        site_id: str | None = Query(default=None, min_length=1, max_length=128),
        asset_id: str | None = Query(default=None, min_length=36, max_length=36),
        status_filter: str | None = Query(
            default=None,
            alias="status",
            pattern="^(active|revoked|expired)$",
        ),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0, le=100000),
        session: Session = Depends(session_dependency),
    ):
        """List credential metadata only; secrets and token digests are never returned."""
        filters = []
        if device_id is not None:
            filters.append(DeviceCredentialRow.device_id == device_id)
        if site_id is not None:
            filters.append(DeviceCredentialRow.site_id == site_id)
        if asset_id is not None:
            try:
                asset_id = str(uuid.UUID(asset_id))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="asset_id must be a UUID") from exc
            filters.append(DeviceCredentialRow.asset_id == asset_id)

        now = _utc_now()
        now_iso = now.isoformat()
        if status_filter == "active":
            filters.extend([
                DeviceCredentialRow.revoked_at.is_(None),
                DeviceCredentialRow.expires_at > now_iso,
            ])
        elif status_filter == "expired":
            filters.extend([
                DeviceCredentialRow.revoked_at.is_(None),
                DeviceCredentialRow.expires_at <= now_iso,
            ])
        elif status_filter == "revoked":
            filters.append(DeviceCredentialRow.revoked_at.is_not(None))

        total = session.scalar(
            select(func.count()).select_from(DeviceCredentialRow).where(*filters)
        ) or 0
        rows = list(session.scalars(
            select(DeviceCredentialRow)
            .where(*filters)
            .order_by(DeviceCredentialRow.created_at.desc(), DeviceCredentialRow.credential_id)
            .limit(limit)
            .offset(offset)
        ))
        credentials = []
        for row in rows:
            if row.revoked_at is not None:
                state = "revoked"
            elif row.expires_at <= now_iso:
                state = "expired"
            else:
                state = "active"
            credentials.append({
                "credential_id": row.credential_id,
                "device_id": row.device_id,
                "site_id": row.site_id,
                "domain": row.domain,
                "source_id": row.source_id,
                "asset_id": row.asset_id,
                "created_at": row.created_at,
                "expires_at": row.expires_at,
                "revoked_at": row.revoked_at,
                "last_used_at": row.last_used_at,
                "status": state,
            })
        return {
            "generated_at": now_iso,
            "total": total,
            "limit": limit,
            "offset": offset,
            "credentials": credentials,
        }

    @app.post(
        "/v1/device-credentials/{credential_id}/rotate",
        dependencies=[Depends(require_api_key)],
    )
    def rotate_device_credential(
        credential_id: str,
        payload: DeviceCredentialRotateIn,
        session: Session = Depends(session_dependency),
    ):
        """Atomically revoke one active credential and issue its scoped replacement."""
        try:
            normalized_id = str(uuid.UUID(credential_id))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="credential_id must be a UUID") from exc

        previous = session.get(DeviceCredentialRow, normalized_id)
        if previous is None:
            raise HTTPException(status_code=404, detail="device credential not found")
        if previous.revoked_at is not None:
            raise HTTPException(status_code=409, detail="revoked device credentials cannot be rotated")
        asset = session.get(AssetRow, previous.asset_id)
        if asset is None or asset.status != "active":
            raise HTTPException(status_code=409, detail="credentials cannot be rotated for an inactive asset")

        now = _utc_now()
        expires_at = payload.expires_at.astimezone(timezone.utc)
        if expires_at <= now or expires_at > now + timedelta(days=365):
            raise HTTPException(status_code=422, detail="replacement expiry must be within the next 365 days")

        replacement_id = str(uuid.uuid4())
        raw_token = secrets.token_urlsafe(32)
        revoked_at = now.isoformat()

        # Conditional UPDATE makes rotation single-winner under concurrent requests.
        result = session.execute(
            update(DeviceCredentialRow)
            .where(
                DeviceCredentialRow.credential_id == normalized_id,
                DeviceCredentialRow.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at)
        )
        if result.rowcount != 1:
            session.rollback()
            raise HTTPException(status_code=409, detail="device credential was already revoked or rotated")

        replacement = DeviceCredentialRow(
            credential_id=replacement_id,
            device_id=previous.device_id,
            site_id=previous.site_id,
            domain=previous.domain,
            source_id=previous.source_id,
            asset_id=previous.asset_id,
            token_sha256=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
            created_at=revoked_at,
            expires_at=expires_at.isoformat(),
            revoked_at=None,
            last_used_at=None,
        )
        session.add(replacement)
        session.add_all([
            DeviceCredentialEventRow(
                event_id=str(uuid.uuid4()),
                credential_id=normalized_id,
                event_type="revoked",
                occurred_at=revoked_at,
                details_json=json.dumps({
                    "device_id": previous.device_id,
                    "reason": "rotated",
                    "replacement_credential_id": replacement_id,
                }, sort_keys=True),
            ),
            DeviceCredentialEventRow(
                event_id=str(uuid.uuid4()),
                credential_id=replacement_id,
                event_type="issued",
                occurred_at=revoked_at,
                details_json=json.dumps({
                    "device_id": replacement.device_id,
                    "site_id": replacement.site_id,
                    "domain": replacement.domain,
                    "source_id": replacement.source_id,
                    "asset_id": replacement.asset_id,
                    "expires_at": replacement.expires_at,
                    "rotation_of": normalized_id,
                }, sort_keys=True),
            ),
        ])
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise HTTPException(status_code=409, detail="credential rotation conflicted; retry after checking credential state") from exc

        return {
            "previous_credential_id": normalized_id,
            "credential_id": replacement.credential_id,
            "device_id": replacement.device_id,
            "site_id": replacement.site_id,
            "domain": replacement.domain,
            "source_id": replacement.source_id,
            "asset_id": replacement.asset_id,
            "created_at": replacement.created_at,
            "expires_at": replacement.expires_at,
            "device_token": raw_token,
            "token_disclosure": "shown_once",
        }

    @app.post(
        "/v1/device-credentials/{credential_id}/revoke",
        dependencies=[Depends(require_api_key)],
    )
    def revoke_device_credential(
        credential_id: str,
        session: Session = Depends(session_dependency),
    ):
        try:
            normalized_id = str(uuid.UUID(credential_id))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="credential_id must be a UUID") from exc
        row = session.get(DeviceCredentialRow, normalized_id)
        if row is None:
            raise HTTPException(status_code=404, detail="device credential not found")
        if row.revoked_at is None:
            row.revoked_at = _utc_now().isoformat()
            session.add(DeviceCredentialEventRow(
                event_id=str(uuid.uuid4()),
                credential_id=row.credential_id,
                event_type="revoked",
                occurred_at=row.revoked_at,
                details_json=json.dumps({"device_id": row.device_id}, sort_keys=True),
            ))
            session.commit()
        return {
            "credential_id": row.credential_id,
            "device_id": row.device_id,
            "revoked_at": row.revoked_at,
            "status": "revoked",
        }

    @app.get(
        "/v1/device-credentials/{credential_id}/history",
        dependencies=[Depends(require_api_key)],
    )
    def device_credential_history(
        credential_id: str,
        session: Session = Depends(session_dependency),
    ):
        try:
            normalized_id = str(uuid.UUID(credential_id))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="credential_id must be a UUID") from exc
        if session.get(DeviceCredentialRow, normalized_id) is None:
            raise HTTPException(status_code=404, detail="device credential not found")
        rows = list(session.scalars(
            select(DeviceCredentialEventRow)
            .where(DeviceCredentialEventRow.credential_id == normalized_id)
            .order_by(DeviceCredentialEventRow.occurred_at, DeviceCredentialEventRow.event_id)
        ))
        return [
            {
                "event_id": row.event_id,
                "credential_id": row.credential_id,
                "event_type": row.event_type,
                "occurred_at": row.occurred_at,
                "details": json.loads(row.details_json),
            }
            for row in rows
        ]

    def require_device_credential(
        x_device_token: str | None = Header(default=None, alias="X-Device-Token"),
        session: Session = Depends(session_dependency),
    ) -> DeviceCredentialRow:
        if not x_device_token or len(x_device_token) > 512:
            raise HTTPException(status_code=401, detail="valid X-Device-Token is required")
        token_digest = hashlib.sha256(x_device_token.encode("utf-8")).hexdigest()
        row = session.scalar(
            select(DeviceCredentialRow).where(DeviceCredentialRow.token_sha256 == token_digest)
        )
        if row is None or row.revoked_at is not None:
            raise HTTPException(status_code=401, detail="device credential is invalid or revoked")
        try:
            expiry = datetime.fromisoformat(row.expires_at)
            if expiry.tzinfo is None or expiry.utcoffset() is None or expiry <= _utc_now():
                raise ValueError("expired")
        except (TypeError, ValueError):
            raise HTTPException(status_code=401, detail="device credential is expired or invalid")
        return row

    @app.post(
        "/v1/device-observations",
        response_model=ObservationOut,
        status_code=status.HTTP_201_CREATED,
    )
    def ingest_device_observation(
        payload: ObservationIn,
        response: Response,
        credential: DeviceCredentialRow = Depends(require_device_credential),
        session: Session = Depends(session_dependency),
    ):
        """Accept telemetry only inside the credential's exact asset/domain/source scope."""
        if (
            payload.asset_id != credential.asset_id
            or payload.domain.value != credential.domain
            or payload.source_id != credential.source_id
        ):
            raise HTTPException(status_code=403, detail="observation is outside the device credential scope")
        existing = session.get(ObservationRow, payload.event_id)
        if existing is not None:
            if _observation_payload_matches(existing, payload):
                credential.last_used_at = _utc_now().isoformat()
                session.commit()
                response.status_code = status.HTTP_200_OK
                return existing
            raise HTTPException(status_code=409, detail="event_id already exists with different content")
        _resolve_active_asset(
            session, payload.asset_id, domain=payload.domain, source_id=payload.source_id
        )
        row = ObservationRow(
            event_id=payload.event_id,
            asset_id=payload.asset_id,
            domain=payload.domain.value,
            source_id=payload.source_id,
            metric=payload.metric,
            value=payload.value,
            unit=payload.unit,
            observed_at=payload.observed_at.astimezone(timezone.utc).isoformat(),
            quality=payload.quality,
            received_at=_utc_now().isoformat(),
        )
        credential.last_used_at = _utc_now().isoformat()
        session.add(row)
        try:
            session.commit()
            session.refresh(row)
        except IntegrityError as exc:
            session.rollback()
            existing = session.get(ObservationRow, payload.event_id)
            if existing is not None and _observation_payload_matches(existing, payload):
                response.status_code = status.HTTP_200_OK
                return existing
            raise HTTPException(status_code=409, detail="event_id already exists with different content") from exc
        return row

    @app.post(
        "/v1/device-observations/batch",
        response_model=ObservationBatchOut,
        status_code=status.HTTP_201_CREATED,
    )
    def ingest_device_observation_batch(
        payload: ObservationBatchIn,
        credential: DeviceCredentialRow = Depends(require_device_credential),
        session: Session = Depends(session_dependency),
    ):
        """Atomically ingest up to 250 events inside one device credential scope."""
        for event in payload.events:
            if (
                event.asset_id != credential.asset_id
                or event.domain.value != credential.domain
                or event.source_id != credential.source_id
            ):
                raise HTTPException(
                    status_code=403,
                    detail="batch contains an observation outside the device credential scope",
                )

        identifiers = [event.event_id for event in payload.events]
        existing_rows = list(
            session.scalars(select(ObservationRow).where(ObservationRow.event_id.in_(identifiers)))
        )
        existing_by_id = {row.event_id: row for row in existing_rows}
        for event in payload.events:
            if event.event_id not in existing_by_id:
                _resolve_active_asset(
                    session, event.asset_id, domain=event.domain, source_id=event.source_id
                )
        conflicts = [
            event.event_id
            for event in payload.events
            if event.event_id in existing_by_id
            and not _observation_payload_matches(existing_by_id[event.event_id], event)
        ]
        if conflicts:
            raise HTTPException(
                status_code=409,
                detail={"message": "batch contains event IDs with different stored content", "event_ids": conflicts},
            )

        now = _utc_now().isoformat()
        new_rows = [
            ObservationRow(
                event_id=event.event_id,
                asset_id=event.asset_id,
                domain=event.domain.value,
                source_id=event.source_id,
                metric=event.metric,
                value=event.value,
                unit=event.unit,
                observed_at=event.observed_at.astimezone(timezone.utc).isoformat(),
                quality=event.quality,
                received_at=now,
            )
            for event in payload.events
            if event.event_id not in existing_by_id
        ]
        if new_rows:
            session.add_all(new_rows)
        credential.last_used_at = now
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise HTTPException(
                status_code=409,
                detail="concurrent event conflict; retry the device batch with the same event IDs",
            ) from exc
        for row in new_rows:
            session.refresh(row)
            existing_by_id[row.event_id] = row

        ordered = [existing_by_id[event.event_id] for event in payload.events]
        return ObservationBatchOut(
            batch_id=str(uuid.uuid4()),
            received_count=len(payload.events),
            created_count=len(new_rows),
            duplicate_count=len(payload.events) - len(new_rows),
            observations=ordered,
        )

    @app.post(
        "/v1/device-poses",
        response_model=AssetPoseSampleOut,
        status_code=status.HTTP_201_CREATED,
    )
    def ingest_device_pose(
        payload: DevicePoseIn,
        response: Response,
        credential: DeviceCredentialRow = Depends(require_device_credential),
        session: Session = Depends(session_dependency),
    ):
        """Persist a device-authenticated spatial pose for its bound asset."""
        asset = _resolve_active_asset(
            session, credential.asset_id,
            domain=Domain(credential.domain), source_id=credential.source_id,
        )
        if asset is None or asset.site_id != credential.site_id:
            raise HTTPException(status_code=409, detail="device credential asset scope is no longer valid")
        existing = session.get(AssetPoseSampleRow, payload.event_id)
        if existing is not None:
            if _device_pose_payload_matches(existing, credential, payload):
                credential.last_used_at = _utc_now().isoformat()
                session.commit()
                response.status_code = status.HTTP_200_OK
                return _asset_pose_out(existing)
            raise HTTPException(status_code=409, detail="pose event_id already exists with different content")

        pose = payload.spatial_pose
        position = pose["position"]
        orientation = pose["orientation"]
        now = _utc_now().isoformat()
        row = AssetPoseSampleRow(
            event_id=payload.event_id,
            asset_id=credential.asset_id,
            credential_id=credential.credential_id,
            device_id=credential.device_id,
            site_id=credential.site_id,
            domain=credential.domain,
            source_id=credential.source_id,
            frame_id=pose["frame_id"],
            position_x=position["x"],
            position_y=position["y"],
            position_z=position["z"],
            orientation_x=orientation["x"],
            orientation_y=orientation["y"],
            orientation_z=orientation["z"],
            orientation_w=orientation["w"],
            observed_at=payload.observed_at.astimezone(timezone.utc).isoformat(),
            received_at=now,
            quality=payload.quality,
        )
        credential.last_used_at = now
        session.add(row)
        try:
            session.commit()
            session.refresh(row)
        except IntegrityError as exc:
            session.rollback()
            existing = session.get(AssetPoseSampleRow, payload.event_id)
            if existing is not None and _device_pose_payload_matches(existing, credential, payload):
                response.status_code = status.HTTP_200_OK
                return _asset_pose_out(existing)
            raise HTTPException(status_code=409, detail="pose event_id already exists with different content") from exc
        return _asset_pose_out(row)
    @app.post(
        "/v1/observations",
        response_model=ObservationOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_api_key)],
    )
    def ingest_observation(
        payload: ObservationIn,
        response: Response,
        session: Session = Depends(session_dependency),
    ):
        existing = session.get(ObservationRow, payload.event_id)
        if existing is not None:
            if _observation_payload_matches(existing, payload):
                response.status_code = status.HTTP_200_OK
                return existing
            raise HTTPException(status_code=409, detail="event_id already exists with different content")

        _resolve_active_asset(
            session, payload.asset_id, domain=payload.domain, source_id=payload.source_id
        )
        row = ObservationRow(
            event_id=payload.event_id,
            asset_id=payload.asset_id,
            domain=payload.domain.value,
            source_id=payload.source_id,
            metric=payload.metric,
            value=payload.value,
            unit=payload.unit,
            observed_at=payload.observed_at.astimezone(timezone.utc).isoformat(),
            quality=payload.quality,
            received_at=_utc_now().isoformat(),
        )
        session.add(row)
        try:
            session.commit()
            session.refresh(row)
        except IntegrityError as exc:
            session.rollback()
            existing = session.get(ObservationRow, payload.event_id)
            if existing is not None and _observation_payload_matches(existing, payload):
                response.status_code = status.HTTP_200_OK
                return existing
            raise HTTPException(status_code=409, detail="event_id already exists with different content") from exc
        return row

    @app.post(
        "/v1/observations/batch",
        response_model=ObservationBatchOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_api_key)],
    )
    def ingest_observation_batch(
        payload: ObservationBatchIn,
        session: Session = Depends(session_dependency),
    ):
        """Atomically accept up to 250 observations with exact-content idempotency."""
        identifiers = [event.event_id for event in payload.events]
        existing_rows = list(session.scalars(
            select(ObservationRow).where(ObservationRow.event_id.in_(identifiers))
        ))
        existing_by_id = {row.event_id: row for row in existing_rows}
        for event in payload.events:
            if event.event_id not in existing_by_id:
                _resolve_active_asset(
                    session, event.asset_id, domain=event.domain, source_id=event.source_id
                )
        conflicts = [
            event.event_id
            for event in payload.events
            if event.event_id in existing_by_id
            and not _observation_payload_matches(existing_by_id[event.event_id], event)
        ]
        if conflicts:
            raise HTTPException(
                status_code=409,
                detail={"message": "batch contains event IDs with different stored content", "event_ids": conflicts},
            )

        now = _utc_now().isoformat()
        new_rows = []
        for event in payload.events:
            if event.event_id in existing_by_id:
                continue
            new_rows.append(ObservationRow(
                event_id=event.event_id,
                asset_id=event.asset_id,
                domain=event.domain.value,
                source_id=event.source_id,
                metric=event.metric,
                value=event.value,
                unit=event.unit,
                observed_at=event.observed_at.astimezone(timezone.utc).isoformat(),
                quality=event.quality,
                received_at=now,
            ))
        if new_rows:
            session.add_all(new_rows)
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise HTTPException(
                    status_code=409,
                    detail="concurrent event conflict; retry the batch with the same event IDs",
                ) from exc
            for row in new_rows:
                session.refresh(row)
                existing_by_id[row.event_id] = row

        ordered = [existing_by_id[event.event_id] for event in payload.events]
        return ObservationBatchOut(
            batch_id=str(uuid.uuid4()),
            received_count=len(payload.events),
            created_count=len(new_rows),
            duplicate_count=len(payload.events) - len(new_rows),
            observations=ordered,
        )

    @app.get(
        "/v1/observations",
        response_model=list[ObservationOut],
        dependencies=[Depends(require_api_key)],
    )
    def list_observations(
        domain: Domain | None = None,
        source_id: str | None = Query(default=None, min_length=1, max_length=128),
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(session_dependency),
    ):
        statement = select(ObservationRow).order_by(ObservationRow.received_at.desc()).limit(limit)
        if domain is not None:
            statement = statement.where(ObservationRow.domain == domain.value)
        if source_id is not None:
            statement = statement.where(ObservationRow.source_id == source_id)
        return list(session.scalars(statement))

    @app.get(
        "/v1/analytics/timeseries",
        response_model=ObservationTimeSeriesReportOut,
        dependencies=[Depends(require_api_key)],
    )
    def read_observation_timeseries(
        domain: Domain | None = None,
        source_id: str | None = Query(default=None, min_length=1, max_length=128),
        metric: str | None = Query(default=None, min_length=1, max_length=128),
        start: datetime | None = None,
        end: datetime | None = None,
        bucket_minutes: int = Query(default=60, ge=1, le=1440),
        min_quality: float = Query(default=0.5, ge=0.0, le=1.0),
        limit: int = Query(default=5000, ge=1, le=5000),
        session: Session = Depends(session_dependency),
    ):
        """Return descriptive UTC buckets over a bounded historical range."""
        now = _utc_now()
        range_end = end or now
        range_start = start or (range_end - timedelta(hours=24))
        if (
            range_start.tzinfo is None or range_start.utcoffset() is None
            or range_end.tzinfo is None or range_end.utcoffset() is None
        ):
            raise HTTPException(status_code=422, detail="start and end must include timezone offsets")
        range_start = range_start.astimezone(timezone.utc)
        range_end = range_end.astimezone(timezone.utc)
        if range_end > now:
            raise HTTPException(status_code=422, detail="end must not be in the future")
        if range_end <= range_start:
            raise HTTPException(status_code=422, detail="end must be after start")
        if range_end - range_start > timedelta(days=31):
            raise HTTPException(status_code=422, detail="time-series range cannot exceed 31 days")

        statement = (
            select(ObservationRow)
            .where(ObservationRow.received_at >= range_start.isoformat())
            .order_by(ObservationRow.received_at.desc())
            .limit(20_001)
        )
        if domain is not None:
            statement = statement.where(ObservationRow.domain == domain.value)
        if source_id is not None:
            statement = statement.where(ObservationRow.source_id == source_id)
        if metric is not None:
            statement = statement.where(ObservationRow.metric == metric)
        rows = list(session.scalars(statement))
        truncated = len(rows) > 20_000
        try:
            return aggregate_observation_timeseries(
                rows[:20_000],
                start=range_start,
                end=range_end,
                bucket_minutes=bucket_minutes,
                min_quality=min_quality,
                limit=limit,
                truncated=truncated,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get(
        "/v1/analytics/anomalies",
        response_model=ObservationAnomalyReportOut,
        dependencies=[Depends(require_api_key)],
    )
    def read_observation_anomalies(
        domain: Domain | None = None,
        source_id: str | None = Query(default=None, min_length=1, max_length=128),
        metric: str | None = Query(default=None, min_length=1, max_length=128),
        window_hours: int = Query(default=24, ge=1, le=168),
        baseline_hours: int = Query(default=168, ge=24, le=2160),
        min_samples: int = Query(default=5, ge=3, le=100),
        threshold: float = Query(default=3.5, ge=2.0, le=10.0),
        min_quality: float = Query(default=0.5, ge=0.0, le=1.0),
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(session_dependency),
    ):
        """Return explainable robust-statistical deviations; never issue actions."""
        now = _utc_now()
        oldest = now - timedelta(hours=window_hours + baseline_hours)
        statement = (
            select(ObservationRow)
            .where(ObservationRow.received_at >= oldest.isoformat())
            .order_by(ObservationRow.received_at.desc())
            .limit(20_001)
        )
        if domain is not None:
            statement = statement.where(ObservationRow.domain == domain.value)
        if source_id is not None:
            statement = statement.where(ObservationRow.source_id == source_id)
        if metric is not None:
            statement = statement.where(ObservationRow.metric == metric)
        rows = list(session.scalars(statement))
        truncated = len(rows) > 20_000
        return detect_observation_anomalies(
            rows[:20_000],
            now=now,
            window_hours=window_hours,
            baseline_hours=baseline_hours,
            min_samples=min_samples,
            threshold=threshold,
            min_quality=min_quality,
            limit=limit,
            truncated=truncated,
        )

    @app.get(
        "/v1/twin/state",
        response_model=list[TwinStateOut],
        dependencies=[Depends(require_api_key)],
    )
    def read_twin_state(
        domain: Domain | None = None,
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(session_dependency),
    ):
        statement = select(ObservationRow).order_by(ObservationRow.received_at.desc()).limit(limit)
        if domain is not None:
            statement = statement.where(ObservationRow.domain == domain.value)
        projector = DigitalTwinProjector()
        states = []
        for row in session.scalars(statement):
            event = Observation(
                event_id=row.event_id,
                domain=Domain(row.domain),
                source_id=row.source_id,
                metric=row.metric,
                value=row.value,
                unit=row.unit,
                observed_at=datetime.fromisoformat(row.observed_at),
                quality=row.quality,
                asset_id=row.asset_id,
            )
            state = projector.project(event)
            states.append(TwinStateOut(
                domain=state.domain,
                asset_id=state.asset_id,
                metric=state.metric,
                value=state.value,
                unit=state.unit,
                risk_level=state.risk_level.value,
                recommendation=state.recommendation,
                observed_at=state.observed_at,
                evaluated_at=state.evaluated_at,
            ))
        return states

    @app.get(
        "/v1/twin/history",
        response_model=TwinHistoryReportOut,
        dependencies=[Depends(require_api_key)],
    )
    def read_twin_history(
        domain: Domain | None = None,
        source_id: str | None = Query(default=None, min_length=1, max_length=128),
        metric: str | None = Query(default=None, min_length=1, max_length=128),
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = Query(default=500, ge=1, le=500),
        session: Session = Depends(session_dependency),
    ):
        """Replay historical rules-based twin projections in observation-time order."""
        now = _utc_now()
        range_end = end or now
        range_start = start or (range_end - timedelta(hours=24))
        if (
            range_start.tzinfo is None or range_start.utcoffset() is None
            or range_end.tzinfo is None or range_end.utcoffset() is None
        ):
            raise HTTPException(status_code=422, detail="start and end must include timezone offsets")
        range_start = range_start.astimezone(timezone.utc)
        range_end = range_end.astimezone(timezone.utc)
        if range_end > now:
            raise HTTPException(status_code=422, detail="end must not be in the future")
        if range_end <= range_start:
            raise HTTPException(status_code=422, detail="end must be after start")
        if range_end - range_start > timedelta(days=31):
            raise HTTPException(status_code=422, detail="twin history range cannot exceed 31 days")

        statement = (
            select(ObservationRow)
            .where(ObservationRow.received_at >= range_start.isoformat())
            .order_by(ObservationRow.received_at.desc())
            .limit(20_001)
        )
        if domain is not None:
            statement = statement.where(ObservationRow.domain == domain.value)
        if source_id is not None:
            statement = statement.where(ObservationRow.source_id == source_id)
        if metric is not None:
            statement = statement.where(ObservationRow.metric == metric)

        rows = list(session.scalars(statement))
        was_truncated = len(rows) > 20_000
        projector = DigitalTwinProjector()
        history = []
        for row in rows[:20_000]:
            try:
                observed_at = datetime.fromisoformat(row.observed_at)
                if observed_at.tzinfo is None or observed_at.utcoffset() is None:
                    continue
                observed_at = observed_at.astimezone(timezone.utc)
                if not range_start <= observed_at < range_end:
                    continue
                event = Observation(
                    event_id=row.event_id,
                    domain=Domain(row.domain),
                    source_id=row.source_id,
                    metric=row.metric,
                    value=row.value,
                    unit=row.unit,
                    observed_at=observed_at,
                    quality=row.quality,
                    asset_id=row.asset_id,
                )
                state = projector.project(event, now=now)
                history.append(TwinStateOut(
                    domain=state.domain,
                    asset_id=state.asset_id,
                    metric=state.metric,
                    value=state.value,
                    unit=state.unit,
                    risk_level=state.risk_level.value,
                    recommendation=state.recommendation,
                    observed_at=state.observed_at,
                    evaluated_at=state.evaluated_at,
                ))
            except (TypeError, ValueError):
                continue

        history.sort(key=lambda item: item.observed_at)
        was_truncated = was_truncated or len(history) > limit
        returned = history[:limit]
        return TwinHistoryReportOut(
            generated_at=now,
            start=range_start,
            end=range_end,
            returned_count=len(returned),
            truncated=was_truncated,
            states=returned,
            interpretation=(
                "Historical rules-based projections from persisted observations. "
                "Thresholds are illustrative and are not calibrated alarms or safety decisions."
            ),
        )

    @app.post(
        "/v1/simulations/scenarios/{scenario_name}",
        response_model=ScenarioRunOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_api_key)],
    )
    def run_simulation_scenario(
        scenario_name: str,
        session: Session = Depends(session_dependency),
    ):
        created_at = _utc_now()
        try:
            events = build_scenario(scenario_name, created_at)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="Unknown simulation scenario") from exc

        run_id = str(uuid.uuid4())
        records = []
        states = []
        projector = DigitalTwinProjector()
        for event in events:
            event_id = f"{run_id}-{event.event_id}"
            records.append(ObservationRow(
                event_id=event_id,
                domain=event.domain.value,
                source_id=event.source_id,
                metric=event.metric,
                value=event.value,
                unit=event.unit,
                observed_at=event.observed_at.isoformat(),
                quality=event.quality,
                received_at=created_at.isoformat(),
            ))
            state = projector.project(event, created_at)
            states.append(TwinStateOut(
                domain=state.domain,
                asset_id=state.asset_id,
                metric=state.metric,
                value=state.value,
                unit=state.unit,
                risk_level=state.risk_level.value,
                recommendation=state.recommendation,
                observed_at=state.observed_at,
                evaluated_at=state.evaluated_at,
            ))

        session.add_all(records)
        session.commit()
        return ScenarioRunOut(
            run_id=run_id,
            scenario_name=scenario_name,
            generated_events=len(records),
            states=states,
            created_at=created_at,
        )

    @app.post(
        "/v1/simulations/robot-navigation",
        response_model=RobotNavigationOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_api_key)],
    )
    def simulate_robot_navigation(
        payload: RobotNavigationIn,
        session: Session = Depends(session_dependency),
    ):
        start = GridPoint(payload.start.x, payload.start.y)
        goal = GridPoint(payload.goal.x, payload.goal.y)
        obstacles = {GridPoint(point.x, point.y) for point in payload.obstacles}
        try:
            plan = plan_navigation(
                robot_id=payload.robot_id,
                width=payload.width,
                height=payload.height,
                start=start,
                goal=goal,
                obstacles=obstacles,
                battery_percent=payload.battery_percent,
                reserve_percent=payload.reserve_percent,
                drain_per_cell_percent=payload.drain_per_cell_percent,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        mission_id = str(uuid.uuid4())
        created_at = _utc_now()
        path_points = [{"x": point.x, "y": point.y} for point in plan.path]
        session.add(RobotMissionRow(
            mission_id=mission_id,
            robot_id=payload.robot_id,
            status=plan.status.value,
            distance_cells=plan.distance_cells,
            battery_start_percent=plan.battery_start_percent,
            battery_remaining_estimate_percent=plan.battery_remaining_estimate_percent,
            path_json=json.dumps(path_points, separators=(",", ":")),
            reason=plan.reason,
            created_at=created_at.isoformat(),
        ))
        session.commit()
        return RobotNavigationOut(
            mission_id=mission_id,
            robot_id=payload.robot_id,
            status=plan.status.value,
            path=path_points,
            distance_cells=plan.distance_cells,
            battery_start_percent=plan.battery_start_percent,
            battery_remaining_estimate_percent=plan.battery_remaining_estimate_percent,
            reason=plan.reason,
            created_at=created_at,
        )

    @app.get(
        "/v1/simulations/robot-missions",
        response_model=list[RobotNavigationOut],
        dependencies=[Depends(require_api_key)],
    )
    def list_robot_missions(
        robot_id: str | None = Query(default=None, min_length=1, max_length=128),
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(session_dependency),
    ):
        statement = select(RobotMissionRow).order_by(RobotMissionRow.created_at.desc()).limit(limit)
        if robot_id is not None:
            statement = statement.where(RobotMissionRow.robot_id == robot_id)
        rows = list(session.scalars(statement))
        return [
            RobotNavigationOut(
                mission_id=row.mission_id,
                robot_id=row.robot_id,
                status=row.status,
                path=json.loads(row.path_json),
                distance_cells=row.distance_cells,
                battery_start_percent=row.battery_start_percent,
                battery_remaining_estimate_percent=row.battery_remaining_estimate_percent,
                reason=row.reason,
                created_at=datetime.fromisoformat(row.created_at),
            )
            for row in rows
        ]

    @app.post(
        "/v1/inspections/evaluate",
        response_model=InspectionOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_api_key)],
    )
    def evaluate_inspection_frame(
        payload: InspectionIn,
        session: Session = Depends(session_dependency),
    ):
        _resolve_active_asset(
            session, payload.asset_id, domain=payload.domain, source_id=payload.source_id
        )
        detections = tuple(
            Detection(
                label=item.label,
                confidence=item.confidence,
                bounding_box=BoundingBox(
                    x_min=item.bounding_box.x_min,
                    y_min=item.bounding_box.y_min,
                    x_max=item.bounding_box.x_max,
                    y_max=item.bounding_box.y_max,
                ),
            )
            for item in payload.detections
        )
        frame = InspectionFrame(
            frame_id=payload.frame_id,
            domain=payload.domain,
            source_id=payload.source_id,
            captured_at=payload.captured_at,
            image_width=payload.image_width,
            image_height=payload.image_height,
            model_id=payload.model_id,
            model_version=payload.model_version,
            detections=detections,
        )
        try:
            result = evaluate_inspection(frame, minimum_confidence=payload.minimum_confidence)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        inspection_id = str(uuid.uuid4())
        created_at = _utc_now()
        findings_data = [
            {
                "label": item.label,
                "confidence": item.confidence,
                "severity": item.severity.value,
                "recommendation": item.recommendation,
                "bounding_box": {
                    "x_min": item.bounding_box.x_min,
                    "y_min": item.bounding_box.y_min,
                    "x_max": item.bounding_box.x_max,
                    "y_max": item.bounding_box.y_max,
                },
            }
            for item in result.findings
        ]
        session.add(InspectionRunRow(
            inspection_id=inspection_id,
            asset_id=payload.asset_id,
            frame_id=result.frame_id,
            domain=result.domain,
            source_id=result.source_id,
            model_id=result.model_id,
            model_version=result.model_version,
            risk=result.risk.value,
            findings_json=json.dumps(findings_data, separators=(",", ":")),
            explanation=result.explanation,
            evaluated_at=result.evaluated_at.isoformat(),
            created_at=created_at.isoformat(),
        ))
        session.commit()
        return InspectionOut(
            inspection_id=inspection_id,
            asset_id=payload.asset_id,
            frame_id=result.frame_id,
            domain=result.domain,
            source_id=result.source_id,
            model_id=result.model_id,
            model_version=result.model_version,
            risk=result.risk.value,
            findings=findings_data,
            explanation=result.explanation,
            evaluated_at=result.evaluated_at,
            created_at=created_at,
        )

    @app.get(
        "/v1/inspections",
        response_model=list[InspectionOut],
        dependencies=[Depends(require_api_key)],
    )
    def list_inspections(
        domain: Domain | None = None,
        source_id: str | None = Query(default=None, min_length=1, max_length=128),
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(session_dependency),
    ):
        statement = select(InspectionRunRow).order_by(InspectionRunRow.created_at.desc()).limit(limit)
        if domain is not None:
            statement = statement.where(InspectionRunRow.domain == domain.value)
        if source_id is not None:
            statement = statement.where(InspectionRunRow.source_id == source_id)
        rows = list(session.scalars(statement))
        return [
            InspectionOut(
                inspection_id=row.inspection_id,
                asset_id=row.asset_id,
                frame_id=row.frame_id,
                domain=row.domain,
                source_id=row.source_id,
                model_id=row.model_id,
                model_version=row.model_version,
                risk=row.risk,
                findings=json.loads(row.findings_json),
                explanation=row.explanation,
                evaluated_at=datetime.fromisoformat(row.evaluated_at),
                created_at=datetime.fromisoformat(row.created_at),
            )
            for row in rows
        ]

    @app.post(
        "/v1/ros2/simulated-missions",
        response_model=Ros2MissionOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_api_key)],
    )
    def create_ros2_simulated_mission(
        payload: Ros2MissionCreate,
        session: Session = Depends(session_dependency),
    ):
        now = _utc_now()
        row = Ros2MissionRow(
            mission_id=payload.mission_id,
            robot_id=payload.robot_id,
            frame_id=payload.frame_id,
            target_x=payload.target_x,
            target_y=payload.target_y,
            target_yaw=payload.target_yaw,
            simulation_only=True,
            status="queued",
            expires_at=payload.expires_at.astimezone(timezone.utc).isoformat(),
            claimed_by=None,
            result_message="",
            created_at=now.isoformat(),
            updated_at=now.isoformat(),
        )
        session.add(row)
        try:
            session.commit()
            session.refresh(row)
        except IntegrityError as exc:
            session.rollback()
            raise HTTPException(status_code=409, detail="mission_id already exists") from exc
        return Ros2MissionOut(
            mission_id=row.mission_id,
            robot_id=row.robot_id,
            frame_id=row.frame_id,
            target_x=row.target_x,
            target_y=row.target_y,
            target_yaw=row.target_yaw,
            simulation_only=row.simulation_only,
            status=row.status,
            expires_at=datetime.fromisoformat(row.expires_at),
            claimed_by=row.claimed_by,
            result_message=row.result_message,
            created_at=datetime.fromisoformat(row.created_at),
            updated_at=datetime.fromisoformat(row.updated_at),
        )

    @app.get(
        "/v1/ros2/simulated-missions",
        response_model=list[Ros2MissionOut],
        dependencies=[Depends(require_api_key)],
    )
    def list_ros2_simulated_missions(
        mission_status: str | None = Query(default=None, alias="status"),
        robot_id: str | None = Query(default=None, min_length=1, max_length=128),
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(session_dependency),
    ):
        allowed_statuses = {"queued", "claimed", "running", "succeeded", "failed", "canceled"}
        if mission_status is not None and mission_status not in allowed_statuses:
            raise HTTPException(status_code=422, detail="unsupported mission status filter")
        statement = select(Ros2MissionRow).order_by(Ros2MissionRow.created_at.asc()).limit(limit)
        if mission_status is not None:
            statement = statement.where(Ros2MissionRow.status == mission_status)
            if mission_status == "queued":
                statement = statement.where(Ros2MissionRow.expires_at > _utc_now().isoformat())
        if robot_id is not None:
            statement = statement.where(Ros2MissionRow.robot_id == robot_id)
        rows = list(session.scalars(statement))
        return [
            Ros2MissionOut(
                mission_id=row.mission_id,
                robot_id=row.robot_id,
                frame_id=row.frame_id,
                target_x=row.target_x,
                target_y=row.target_y,
                target_yaw=row.target_yaw,
                simulation_only=row.simulation_only,
                status=row.status,
                expires_at=datetime.fromisoformat(row.expires_at),
                claimed_by=row.claimed_by,
                result_message=row.result_message,
                created_at=datetime.fromisoformat(row.created_at),
                updated_at=datetime.fromisoformat(row.updated_at),
            )
            for row in rows
        ]

    @app.get(
        "/v1/ros2/simulated-missions/{mission_id}",
        response_model=Ros2MissionOut,
        dependencies=[Depends(require_api_key)],
    )
    def get_ros2_simulated_mission(
        mission_id: str,
        session: Session = Depends(session_dependency),
    ):
        row = session.get(Ros2MissionRow, mission_id)
        if row is None:
            raise HTTPException(status_code=404, detail="mission not found")
        return Ros2MissionOut(
            mission_id=row.mission_id,
            robot_id=row.robot_id,
            frame_id=row.frame_id,
            target_x=row.target_x,
            target_y=row.target_y,
            target_yaw=row.target_yaw,
            simulation_only=row.simulation_only,
            status=row.status,
            expires_at=datetime.fromisoformat(row.expires_at),
            claimed_by=row.claimed_by,
            result_message=row.result_message,
            created_at=datetime.fromisoformat(row.created_at),
            updated_at=datetime.fromisoformat(row.updated_at),
        )

    @app.post(
        "/v1/ros2/simulated-missions/{mission_id}/claim",
        response_model=Ros2MissionOut,
        dependencies=[Depends(require_api_key)],
    )
    def claim_ros2_simulated_mission(
        mission_id: str,
        payload: Ros2MissionClaimIn,
        session: Session = Depends(session_dependency),
    ):
        now = _utc_now()
        result = session.execute(
            update(Ros2MissionRow)
            .where(
                Ros2MissionRow.mission_id == mission_id,
                Ros2MissionRow.status == "queued",
                Ros2MissionRow.simulation_only.is_(True),
                Ros2MissionRow.expires_at > now.isoformat(),
            )
            .values(
                status="claimed",
                claimed_by=payload.worker_id,
                updated_at=now.isoformat(),
            )
        )
        session.commit()
        if result.rowcount != 1:
            raise HTTPException(status_code=409, detail="mission unavailable, expired, or already claimed")
        row = session.get(Ros2MissionRow, mission_id)
        return Ros2MissionOut(
            mission_id=row.mission_id,
            robot_id=row.robot_id,
            frame_id=row.frame_id,
            target_x=row.target_x,
            target_y=row.target_y,
            target_yaw=row.target_yaw,
            simulation_only=row.simulation_only,
            status=row.status,
            expires_at=datetime.fromisoformat(row.expires_at),
            claimed_by=row.claimed_by,
            result_message=row.result_message,
            created_at=datetime.fromisoformat(row.created_at),
            updated_at=datetime.fromisoformat(row.updated_at),
        )

    @app.post(
        "/v1/ros2/simulated-missions/{mission_id}/status",
        response_model=Ros2MissionOut,
        dependencies=[Depends(require_api_key)],
    )
    def update_ros2_simulated_mission_status(
        mission_id: str,
        payload: Ros2MissionStatusIn,
        session: Session = Depends(session_dependency),
    ):
        row = session.get(Ros2MissionRow, mission_id)
        if row is None:
            raise HTTPException(status_code=404, detail="mission not found")
        if row.claimed_by != payload.worker_id:
            raise HTTPException(status_code=403, detail="mission is not claimed by this worker")
        allowed_transitions = {
            "claimed": {"running", "failed", "canceled"},
            "running": {"succeeded", "failed", "canceled"},
        }
        if payload.status not in allowed_transitions.get(row.status, set()):
            raise HTTPException(status_code=409, detail="invalid mission status transition")
        row.status = payload.status
        row.result_message = payload.result_message
        row.updated_at = _utc_now().isoformat()
        session.commit()
        session.refresh(row)
        return Ros2MissionOut(
            mission_id=row.mission_id,
            robot_id=row.robot_id,
            frame_id=row.frame_id,
            target_x=row.target_x,
            target_y=row.target_y,
            target_yaw=row.target_yaw,
            simulation_only=row.simulation_only,
            status=row.status,
            expires_at=datetime.fromisoformat(row.expires_at),
            claimed_by=row.claimed_by,
            result_message=row.result_message,
            created_at=datetime.fromisoformat(row.created_at),
            updated_at=datetime.fromisoformat(row.updated_at),
        )

    @app.post(
        "/v1/ros2/simulated-missions/{mission_id}/telemetry",
        response_model=Ros2MissionTelemetryOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_api_key)],
    )
    def record_ros2_mission_telemetry(
        mission_id: str,
        payload: Ros2MissionTelemetryIn,
        session: Session = Depends(session_dependency),
    ):
        mission = session.get(Ros2MissionRow, mission_id)
        if mission is None:
            raise HTTPException(status_code=404, detail="mission not found")
        if not mission.simulation_only:
            raise HTTPException(status_code=409, detail="telemetry is restricted to simulation missions")
        if mission.claimed_by != payload.worker_id:
            raise HTTPException(status_code=403, detail="mission is not claimed by this worker")

        observed_at = payload.observed_at.astimezone(timezone.utc).isoformat()
        telemetry_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"bari-nav2-telemetry:{mission_id}:{payload.sequence}"))
        metric_fields = (
            "distance_remaining_m", "estimated_time_remaining_s", "navigation_time_s",
            "number_of_recoveries", "current_x", "current_y", "current_yaw_rad",
            "position_tracking_error_m", "heading_tracking_error_rad",
        )
        values = {field: getattr(payload, field) for field in metric_fields}

        def to_output(row: Nav2MissionTelemetryRow):
            return Ros2MissionTelemetryOut(
                telemetry_id=row.telemetry_id,
                mission_id=row.mission_id,
                worker_id=row.worker_id,
                sequence=row.sequence,
                observed_at=datetime.fromisoformat(row.observed_at),
                distance_remaining_m=row.distance_remaining_m,
                estimated_time_remaining_s=row.estimated_time_remaining_s,
                navigation_time_s=row.navigation_time_s,
                number_of_recoveries=row.number_of_recoveries,
                current_x=row.current_x,
                current_y=row.current_y,
                current_yaw_rad=row.current_yaw_rad,
                position_tracking_error_m=row.position_tracking_error_m,
                heading_tracking_error_rad=row.heading_tracking_error_rad,
                received_at=datetime.fromisoformat(row.received_at),
            )

        def matches_existing(row: Nav2MissionTelemetryRow) -> bool:
            return (
                row.mission_id == mission_id
                and row.worker_id == payload.worker_id
                and row.sequence == payload.sequence
                and row.observed_at == observed_at
                and all(getattr(row, field) == value for field, value in values.items())
            )

        existing = session.get(Nav2MissionTelemetryRow, telemetry_id)
        if existing is not None:
            if matches_existing(existing):
                return to_output(existing)
            raise HTTPException(status_code=409, detail="telemetry sequence already exists with different content")
        if mission.status != "running":
            raise HTTPException(status_code=409, detail="telemetry can only be recorded for a running mission")

        now = _utc_now()
        row = Nav2MissionTelemetryRow(
            telemetry_id=telemetry_id,
            mission_id=mission_id,
            worker_id=payload.worker_id,
            sequence=payload.sequence,
            observed_at=observed_at,
            **values,
            received_at=now.isoformat(),
        )
        session.add(row)
        try:
            session.commit()
            session.refresh(row)
        except IntegrityError as exc:
            session.rollback()
            existing = session.get(Nav2MissionTelemetryRow, telemetry_id)
            if existing is not None and matches_existing(existing):
                return to_output(existing)
            raise HTTPException(status_code=409, detail="telemetry sequence conflicts with an existing sample") from exc
        return to_output(row)

    @app.get(
        "/v1/ros2/fleet/summary",
        response_model=Ros2FleetSummaryOut,
        dependencies=[Depends(require_api_key)],
    )
    def summarize_ros2_fleet(
        robot_id: str | None = Query(default=None, min_length=1, max_length=128),
        mission_status: str | None = Query(default=None, alias="status"),
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        limit: int = Query(default=200, ge=1, le=500),
        session: Session = Depends(session_dependency),
    ):
        allowed_statuses = {"queued", "claimed", "running", "succeeded", "failed", "canceled"}
        if mission_status is not None and mission_status not in allowed_statuses:
            raise HTTPException(status_code=422, detail="unsupported mission status filter")
        for label, value in (("created_after", created_after), ("created_before", created_before)):
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise HTTPException(status_code=422, detail=f"{label} must include a timezone offset")
        after_utc = created_after.astimezone(timezone.utc) if created_after else None
        before_utc = created_before.astimezone(timezone.utc) if created_before else None
        if after_utc and before_utc and after_utc > before_utc:
            raise HTTPException(status_code=422, detail="created_after must not be later than created_before")

        mission_query = (
            select(Ros2MissionRow)
            .where(Ros2MissionRow.simulation_only.is_(True))
            .order_by(Ros2MissionRow.created_at.desc())
            .limit(limit)
        )
        if robot_id is not None:
            mission_query = mission_query.where(Ros2MissionRow.robot_id == robot_id)
        if mission_status is not None:
            mission_query = mission_query.where(Ros2MissionRow.status == mission_status)
        if after_utc is not None:
            mission_query = mission_query.where(Ros2MissionRow.created_at >= after_utc.isoformat())
        if before_utc is not None:
            mission_query = mission_query.where(Ros2MissionRow.created_at <= before_utc.isoformat())

        missions = list(session.scalars(mission_query))
        mission_ids = [mission.mission_id for mission in missions]
        telemetry_by_mission = {}
        if mission_ids:
            grouped = session.execute(
                select(
                    Nav2MissionTelemetryRow.mission_id,
                    func.count(Nav2MissionTelemetryRow.telemetry_id),
                    func.max(Nav2MissionTelemetryRow.number_of_recoveries),
                    func.sum(func.abs(Nav2MissionTelemetryRow.position_tracking_error_m)),
                    func.count(Nav2MissionTelemetryRow.position_tracking_error_m),
                    func.max(func.abs(Nav2MissionTelemetryRow.position_tracking_error_m)),
                    func.sum(func.abs(Nav2MissionTelemetryRow.heading_tracking_error_rad)),
                    func.count(Nav2MissionTelemetryRow.heading_tracking_error_rad),
                    func.max(func.abs(Nav2MissionTelemetryRow.heading_tracking_error_rad)),
                )
                .where(Nav2MissionTelemetryRow.mission_id.in_(mission_ids))
                .group_by(Nav2MissionTelemetryRow.mission_id)
            ).all()
            for row in grouped:
                telemetry_by_mission[row[0]] = {
                    "sample_count": int(row[1] or 0),
                    "max_recoveries": row[2],
                    "position_sum": float(row[3] or 0.0),
                    "position_count": int(row[4] or 0),
                    "position_max": row[5],
                    "heading_sum": float(row[6] or 0.0),
                    "heading_count": int(row[7] or 0),
                    "heading_max": row[8],
                }

        status_counts = {key: 0 for key in sorted(allowed_statuses)}
        robot_metrics = {}
        total_samples = 0
        missions_with_telemetry = 0
        fleet_max_recoveries = None
        fleet_position_sum = 0.0
        fleet_position_count = 0
        fleet_position_max = None
        fleet_heading_sum = 0.0
        fleet_heading_count = 0
        fleet_heading_max = None

        for mission in missions:
            status_counts[mission.status] = status_counts.get(mission.status, 0) + 1
            stats = telemetry_by_mission.get(mission.mission_id, {
                "sample_count": 0,
                "max_recoveries": None,
                "position_sum": 0.0,
                "position_count": 0,
                "position_max": None,
                "heading_sum": 0.0,
                "heading_count": 0,
                "heading_max": None,
            })
            total_samples += stats["sample_count"]
            if stats["sample_count"]:
                missions_with_telemetry += 1
            if stats["max_recoveries"] is not None:
                fleet_max_recoveries = (
                    stats["max_recoveries"] if fleet_max_recoveries is None
                    else max(fleet_max_recoveries, stats["max_recoveries"])
                )
            fleet_position_sum += stats["position_sum"]
            fleet_position_count += stats["position_count"]
            if stats["position_max"] is not None:
                fleet_position_max = (
                    stats["position_max"] if fleet_position_max is None
                    else max(fleet_position_max, stats["position_max"])
                )
            fleet_heading_sum += stats["heading_sum"]
            fleet_heading_count += stats["heading_count"]
            if stats["heading_max"] is not None:
                fleet_heading_max = (
                    stats["heading_max"] if fleet_heading_max is None
                    else max(fleet_heading_max, stats["heading_max"])
                )

            robot = robot_metrics.setdefault(mission.robot_id, {
                "mission_count": 0,
                "telemetry_sample_count": 0,
                "succeeded_missions": 0,
                "failed_missions": 0,
                "canceled_missions": 0,
                "max_number_of_recoveries": None,
                "position_sum": 0.0,
                "position_count": 0,
                "position_max": None,
                "heading_sum": 0.0,
                "heading_count": 0,
                "heading_max": None,
            })
            robot["mission_count"] += 1
            robot["telemetry_sample_count"] += stats["sample_count"]
            if mission.status in {"succeeded", "failed", "canceled"}:
                robot[f"{mission.status}_missions"] += 1
            if stats["max_recoveries"] is not None:
                current = robot["max_number_of_recoveries"]
                robot["max_number_of_recoveries"] = (
                    stats["max_recoveries"] if current is None else max(current, stats["max_recoveries"])
                )
            robot["position_sum"] += stats["position_sum"]
            robot["position_count"] += stats["position_count"]
            if stats["position_max"] is not None:
                current = robot["position_max"]
                robot["position_max"] = stats["position_max"] if current is None else max(current, stats["position_max"])
            robot["heading_sum"] += stats["heading_sum"]
            robot["heading_count"] += stats["heading_count"]
            if stats["heading_max"] is not None:
                current = robot["heading_max"]
                robot["heading_max"] = stats["heading_max"] if current is None else max(current, stats["heading_max"])

        robot_outputs = []
        for identifier, metrics in sorted(robot_metrics.items()):
            robot_outputs.append(Ros2FleetRobotSummaryOut(
                robot_id=identifier,
                mission_count=metrics["mission_count"],
                telemetry_sample_count=metrics["telemetry_sample_count"],
                succeeded_missions=metrics["succeeded_missions"],
                failed_missions=metrics["failed_missions"],
                canceled_missions=metrics["canceled_missions"],
                max_number_of_recoveries=metrics["max_number_of_recoveries"],
                mean_abs_position_tracking_error_m=(
                    metrics["position_sum"] / metrics["position_count"] if metrics["position_count"] else None
                ),
                max_abs_position_tracking_error_m=metrics["position_max"],
                mean_abs_heading_tracking_error_rad=(
                    metrics["heading_sum"] / metrics["heading_count"] if metrics["heading_count"] else None
                ),
                max_abs_heading_tracking_error_rad=metrics["heading_max"],
            ))

        return Ros2FleetSummaryOut(
            generated_at=_utc_now(),
            simulation_only=True,
            robot_id_filter=robot_id,
            status_filter=mission_status,
            created_after=after_utc,
            created_before=before_utc,
            mission_limit=limit,
            total_missions=len(missions),
            unique_robot_count=len(robot_metrics),
            missions_with_telemetry=missions_with_telemetry,
            telemetry_sample_count=total_samples,
            status_counts=status_counts,
            max_number_of_recoveries=fleet_max_recoveries,
            mean_abs_position_tracking_error_m=(
                fleet_position_sum / fleet_position_count if fleet_position_count else None
            ),
            max_abs_position_tracking_error_m=fleet_position_max,
            mean_abs_heading_tracking_error_rad=(
                fleet_heading_sum / fleet_heading_count if fleet_heading_count else None
            ),
            max_abs_heading_tracking_error_rad=fleet_heading_max,
            robots=robot_outputs,
        )

    @app.get(
        "/v1/ros2/simulated-missions/{mission_id}/replay",
        response_model=Ros2MissionReplayOut,
        dependencies=[Depends(require_api_key)],
    )
    def replay_ros2_mission_telemetry(
        mission_id: str,
        start_sequence: int = Query(default=1, ge=1, le=2_147_483_647),
        end_sequence: int | None = Query(default=None, ge=1, le=2_147_483_647),
        limit: int = Query(default=200, ge=1, le=500),
        session: Session = Depends(session_dependency),
    ):
        if session.get(Ros2MissionRow, mission_id) is None:
            raise HTTPException(status_code=404, detail="mission not found")
        if end_sequence is not None and end_sequence < start_sequence:
            raise HTTPException(status_code=422, detail="end_sequence must be greater than or equal to start_sequence")
        statement = (
            select(Nav2MissionTelemetryRow)
            .where(
                Nav2MissionTelemetryRow.mission_id == mission_id,
                Nav2MissionTelemetryRow.sequence >= start_sequence,
            )
            .order_by(Nav2MissionTelemetryRow.sequence.asc())
            .limit(limit + 1)
        )
        if end_sequence is not None:
            statement = statement.where(Nav2MissionTelemetryRow.sequence <= end_sequence)
        rows = list(session.scalars(statement))
        has_more = len(rows) > limit
        page = rows[:limit]
        samples = [
            Ros2MissionTelemetryOut(
                telemetry_id=row.telemetry_id,
                mission_id=row.mission_id,
                worker_id=row.worker_id,
                sequence=row.sequence,
                observed_at=datetime.fromisoformat(row.observed_at),
                distance_remaining_m=row.distance_remaining_m,
                estimated_time_remaining_s=row.estimated_time_remaining_s,
                navigation_time_s=row.navigation_time_s,
                number_of_recoveries=row.number_of_recoveries,
                current_x=row.current_x,
                current_y=row.current_y,
                current_yaw_rad=row.current_yaw_rad,
                position_tracking_error_m=row.position_tracking_error_m,
                heading_tracking_error_rad=row.heading_tracking_error_rad,
                received_at=datetime.fromisoformat(row.received_at),
            )
            for row in page
        ]
        return Ros2MissionReplayOut(
            mission_id=mission_id,
            replay_mode="historical_read_only",
            read_only=True,
            source="persisted_nav2_feedback",
            start_sequence=start_sequence,
            end_sequence=end_sequence,
            sample_count=len(samples),
            has_more=has_more,
            next_start_sequence=(page[-1].sequence + 1 if has_more and page else None),
            samples=samples,
        )

    @app.get(
        "/v1/ros2/simulated-missions/{mission_id}/summary",
        response_model=Ros2MissionSummaryOut,
        dependencies=[Depends(require_api_key)],
    )
    def summarize_ros2_simulated_mission(
        mission_id: str,
        session: Session = Depends(session_dependency),
    ):
        mission = session.get(Ros2MissionRow, mission_id)
        if mission is None:
            raise HTTPException(status_code=404, detail="mission not found")

        metrics = session.execute(
            select(
                func.count(Nav2MissionTelemetryRow.telemetry_id),
                func.min(Nav2MissionTelemetryRow.sequence),
                func.max(Nav2MissionTelemetryRow.sequence),
                func.max(Nav2MissionTelemetryRow.number_of_recoveries),
                func.avg(func.abs(Nav2MissionTelemetryRow.position_tracking_error_m)),
                func.max(func.abs(Nav2MissionTelemetryRow.position_tracking_error_m)),
                func.avg(func.abs(Nav2MissionTelemetryRow.heading_tracking_error_rad)),
                func.max(func.abs(Nav2MissionTelemetryRow.heading_tracking_error_rad)),
            ).where(Nav2MissionTelemetryRow.mission_id == mission_id)
        ).one()
        sample_count, first_sequence, last_sequence, max_recoveries, mean_position_error, max_position_error, mean_heading_error, max_heading_error = metrics

        first_sample = session.scalar(
            select(Nav2MissionTelemetryRow)
            .where(Nav2MissionTelemetryRow.mission_id == mission_id)
            .order_by(Nav2MissionTelemetryRow.sequence.asc())
            .limit(1)
        )
        latest_sample = session.scalar(
            select(Nav2MissionTelemetryRow)
            .where(Nav2MissionTelemetryRow.mission_id == mission_id)
            .order_by(Nav2MissionTelemetryRow.sequence.desc())
            .limit(1)
        )
        first_distance_sample = session.scalar(
            select(Nav2MissionTelemetryRow)
            .where(
                Nav2MissionTelemetryRow.mission_id == mission_id,
                Nav2MissionTelemetryRow.distance_remaining_m.is_not(None),
            )
            .order_by(Nav2MissionTelemetryRow.sequence.asc())
            .limit(1)
        )
        latest_distance_sample = session.scalar(
            select(Nav2MissionTelemetryRow)
            .where(
                Nav2MissionTelemetryRow.mission_id == mission_id,
                Nav2MissionTelemetryRow.distance_remaining_m.is_not(None),
            )
            .order_by(Nav2MissionTelemetryRow.sequence.desc())
            .limit(1)
        )

        first_observed = datetime.fromisoformat(first_sample.observed_at) if first_sample else None
        last_observed = datetime.fromisoformat(latest_sample.observed_at) if latest_sample else None
        span_seconds = (
            (last_observed - first_observed).total_seconds()
            if first_observed is not None and last_observed is not None
            else None
        )
        first_distance = first_distance_sample.distance_remaining_m if first_distance_sample else None
        latest_distance = latest_distance_sample.distance_remaining_m if latest_distance_sample else None
        distance_reduction = (
            first_distance - latest_distance
            if first_distance is not None and latest_distance is not None
            else None
        )

        return Ros2MissionSummaryOut(
            mission_id=mission.mission_id,
            robot_id=mission.robot_id,
            mission_status=mission.status,
            simulation_only=mission.simulation_only,
            telemetry_sample_count=sample_count,
            first_sequence=first_sequence,
            last_sequence=last_sequence,
            first_observed_at=first_observed,
            last_observed_at=last_observed,
            telemetry_span_seconds=span_seconds,
            first_distance_remaining_m=first_distance,
            latest_distance_remaining_m=latest_distance,
            distance_remaining_reduction_m=distance_reduction,
            max_number_of_recoveries=max_recoveries,
            latest_current_x=latest_sample.current_x if latest_sample else None,
            latest_current_y=latest_sample.current_y if latest_sample else None,
            latest_current_yaw_rad=latest_sample.current_yaw_rad if latest_sample else None,
            mean_abs_position_tracking_error_m=mean_position_error,
            max_abs_position_tracking_error_m=max_position_error,
            mean_abs_heading_tracking_error_rad=mean_heading_error,
            max_abs_heading_tracking_error_rad=max_heading_error,
        )

    @app.get(
        "/v1/ros2/simulated-missions/{mission_id}/telemetry",
        response_model=list[Ros2MissionTelemetryOut],
        dependencies=[Depends(require_api_key)],
    )
    def list_ros2_mission_telemetry(
        mission_id: str,
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(session_dependency),
    ):
        if session.get(Ros2MissionRow, mission_id) is None:
            raise HTTPException(status_code=404, detail="mission not found")
        statement = (
            select(Nav2MissionTelemetryRow)
            .where(Nav2MissionTelemetryRow.mission_id == mission_id)
            .order_by(Nav2MissionTelemetryRow.sequence.asc())
            .limit(limit)
        )
        rows = list(session.scalars(statement))
        return [
            Ros2MissionTelemetryOut(
                telemetry_id=row.telemetry_id,
                mission_id=row.mission_id,
                worker_id=row.worker_id,
                sequence=row.sequence,
                observed_at=datetime.fromisoformat(row.observed_at),
                distance_remaining_m=row.distance_remaining_m,
                estimated_time_remaining_s=row.estimated_time_remaining_s,
                navigation_time_s=row.navigation_time_s,
                number_of_recoveries=row.number_of_recoveries,
                current_x=row.current_x,
                current_y=row.current_y,
                current_yaw_rad=row.current_yaw_rad,
                position_tracking_error_m=row.position_tracking_error_m,
                heading_tracking_error_rad=row.heading_tracking_error_rad,
                received_at=datetime.fromisoformat(row.received_at),
            )
            for row in rows
        ]

    @app.post(
        "/v1/actions/evaluate",
        response_model=DecisionOut,
        dependencies=[Depends(require_api_key)],
    )
    def evaluate_action(payload: ActionIn, session: Session = Depends(session_dependency)):
        decision, audit_id = persist_decision(
            session, payload.action, payload.target_id, payload.action_class, payload.approval
        )
        return DecisionOut(
            allowed=decision.allowed,
            reason=decision.reason,
            action=decision.action,
            target_id=decision.target_id,
            audit_digest=decision.audit_digest,
            audit_id=audit_id,
        )

    @app.post(
        "/v1/simulations/actions",
        response_model=ExecutionOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_api_key)],
    )
    def execute_simulated_action(payload: ActionIn, session: Session = Depends(session_dependency)):
        decision, audit_id = persist_decision(
            session, payload.action, payload.target_id, payload.action_class, payload.approval
        )
        if not decision.allowed:
            raise HTTPException(status_code=403, detail=decision.reason)

        execution_id = str(uuid.uuid4())
        created_at = _utc_now().isoformat()
        row = ExecutionRow(
            execution_id=execution_id,
            action=payload.action,
            target_id=payload.target_id,
            execution="SIMULATED",
            audit_id=audit_id,
            created_at=created_at,
        )
        session.add(row)
        session.commit()
        return ExecutionOut(
            execution_id=execution_id,
            action=payload.action,
            target_id=payload.target_id,
            execution="SIMULATED",
            audit_id=audit_id,
            created_at=created_at,
        )

    @app.get(
        "/v1/audit",
        response_model=list[AuditOut],
        dependencies=[Depends(require_api_key)],
    )
    def list_audit(
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(session_dependency),
    ):
        statement = select(AuditRow).order_by(AuditRow.created_at.desc()).limit(limit)
        return list(session.scalars(statement))

    @app.get(
        "/v1/simulations/executions",
        response_model=list[ExecutionOut],
        dependencies=[Depends(require_api_key)],
    )
    def list_executions(
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(session_dependency),
    ):
        statement = select(ExecutionRow).order_by(ExecutionRow.created_at.desc()).limit(limit)
        return list(session.scalars(statement))

    @app.get(
        "/metrics",
        response_class=PlainTextResponse,
        dependencies=[Depends(require_api_key)],
    )
    def prometheus_metrics(session: Session = Depends(session_dependency)):
        """Expose bounded, read-only simulation aggregates for Prometheus scraping."""
        asset_count = session.scalar(select(func.count(AssetRow.asset_id))) or 0
        asset_domain_status_rows = session.execute(
            select(AssetRow.domain, AssetRow.status, func.count(AssetRow.asset_id))
            .group_by(AssetRow.domain, AssetRow.status)
        ).all()
        observation_count = session.scalar(select(func.count(ObservationRow.event_id))) or 0
        observation_domain_rows = session.execute(
            select(ObservationRow.domain, func.count(ObservationRow.event_id))
            .group_by(ObservationRow.domain)
        ).all()
        inspection_count = session.scalar(select(func.count(InspectionRunRow.inspection_id))) or 0
        inspection_domain_risk_rows = session.execute(
            select(
                InspectionRunRow.domain,
                InspectionRunRow.risk,
                func.count(InspectionRunRow.inspection_id),
            )
            .group_by(InspectionRunRow.domain, InspectionRunRow.risk)
        ).all()
        mission_count = session.scalar(
            select(func.count(Ros2MissionRow.mission_id)).where(Ros2MissionRow.simulation_only.is_(True))
        ) or 0
        status_rows = session.execute(
            select(Ros2MissionRow.status, func.count(Ros2MissionRow.mission_id))
            .where(Ros2MissionRow.simulation_only.is_(True))
            .group_by(Ros2MissionRow.status)
        ).all()
        pose_stats = session.execute(
            select(
                func.count(AssetPoseSampleRow.event_id),
                func.count(func.distinct(AssetPoseSampleRow.asset_id)),
                func.avg(AssetPoseSampleRow.quality),
            )
        ).one()
        pose_sample_count, pose_asset_count, pose_mean_quality = pose_stats
        telemetry_stats = session.execute(
            select(
                func.count(Nav2MissionTelemetryRow.telemetry_id),
                func.max(Nav2MissionTelemetryRow.number_of_recoveries),
                func.avg(func.abs(Nav2MissionTelemetryRow.position_tracking_error_m)),
                func.max(func.abs(Nav2MissionTelemetryRow.position_tracking_error_m)),
                func.avg(func.abs(Nav2MissionTelemetryRow.heading_tracking_error_rad)),
                func.max(func.abs(Nav2MissionTelemetryRow.heading_tracking_error_rad)),
            )
            .join(Ros2MissionRow, Ros2MissionRow.mission_id == Nav2MissionTelemetryRow.mission_id)
            .where(Ros2MissionRow.simulation_only.is_(True))
        ).one()
        sample_count, max_recoveries, mean_position, max_position, mean_heading, max_heading = telemetry_stats
        lines = [
            "# HELP bari_pi_assets_total Canonical registered assets across robotics, telecom and facilities.",
            "# TYPE bari_pi_assets_total gauge",
            f"bari_pi_assets_total {asset_count}",
            "# HELP bari_pi_assets_by_domain_and_status Registered assets by fixed domain and lifecycle status.",
            "# TYPE bari_pi_assets_by_domain_and_status gauge",
        ]
        known_asset_domains = ("robotics", "telecom", "facilities")
        known_asset_statuses = ("active", "retired")
        asset_counts = {
            (str(domain), str(asset_status)): int(count)
            for domain, asset_status, count in asset_domain_status_rows
        }
        for domain_name in known_asset_domains:
            for asset_status in known_asset_statuses:
                lines.append(
                    f'bari_pi_assets_by_domain_and_status{{domain="{domain_name}",status="{asset_status}"}} '
                    f'{asset_counts.pop((domain_name, asset_status), 0)}'
                )
        lines.append(
            f'bari_pi_assets_by_domain_and_status{{domain="other",status="other"}} {sum(asset_counts.values())}'
        )
        lines.extend([
            "# HELP bari_pi_observations_total Persisted observations across robotics, telecom and facilities.",
            "# TYPE bari_pi_observations_total gauge",
            f"bari_pi_observations_total {observation_count}",
            "# HELP bari_pi_observations_by_domain Persisted observations by fixed domain label.",
            "# TYPE bari_pi_observations_by_domain gauge",
        ])
        known_domains = ("robotics", "telecom", "facilities")
        observation_counts = {str(key): int(value) for key, value in observation_domain_rows}
        for domain_name in known_domains:
            lines.append(
                f'bari_pi_observations_by_domain{{domain="{domain_name}"}} '
                f'{observation_counts.pop(domain_name, 0)}'
            )
        lines.append(
            f'bari_pi_observations_by_domain{{domain="other"}} {sum(observation_counts.values())}'
        )
        lines.extend([
            "# HELP bari_pi_inspection_runs_total Persisted detector-result inspection evaluations.",
            "# TYPE bari_pi_inspection_runs_total gauge",
            f"bari_pi_inspection_runs_total {inspection_count}",
            "# HELP bari_pi_inspection_runs_by_domain_and_risk Persisted inspection evaluations by bounded domain and risk.",
            "# TYPE bari_pi_inspection_runs_by_domain_and_risk gauge",
        ])
        known_risks = ("normal", "warning", "critical", "unknown")
        inspection_counts = {
            (str(domain), str(risk)): int(count)
            for domain, risk, count in inspection_domain_risk_rows
        }
        for domain_name in known_domains:
            for risk_name in known_risks:
                lines.append(
                    f'bari_pi_inspection_runs_by_domain_and_risk{{domain="{domain_name}",risk="{risk_name}"}} '
                    f'{inspection_counts.pop((domain_name, risk_name), 0)}'
                )
        other_inspection_count = sum(inspection_counts.values())
        lines.append(
            f'bari_pi_inspection_runs_by_domain_and_risk{{domain="other",risk="other"}} '
            f'{other_inspection_count}'
        )
        lines.extend([
            "# HELP bari_pi_simulated_missions_total Persisted simulation-only ROS 2 missions.",
            "# TYPE bari_pi_simulated_missions_total gauge",
            f"bari_pi_simulated_missions_total {mission_count}",
            "# HELP bari_pi_simulated_missions_by_status Persisted simulation-only missions by bounded status.",
            "# TYPE bari_pi_simulated_missions_by_status gauge",
        ])
        known_statuses = ("queued", "claimed", "running", "succeeded", "failed", "canceled", "expired")
        status_counts = {str(key): int(value) for key, value in status_rows}
        for status_name in known_statuses:
            lines.append(f'bari_pi_simulated_missions_by_status{{status="{status_name}"}} {status_counts.pop(status_name, 0)}')
        other_count = sum(status_counts.values())
        lines.append(f'bari_pi_simulated_missions_by_status{{status="other"}} {other_count}')
        lines.extend([
            "# HELP bari_pi_asset_pose_samples_total Persisted device-authenticated spatial pose samples.",
            "# TYPE bari_pi_asset_pose_samples_total gauge",
            f"bari_pi_asset_pose_samples_total {pose_sample_count or 0}",
            "# HELP bari_pi_assets_with_pose_total Canonical assets with at least one persisted device pose sample.",
            "# TYPE bari_pi_assets_with_pose_total gauge",
            f"bari_pi_assets_with_pose_total {pose_asset_count or 0}",
        ])
        if pose_mean_quality is not None:
            lines.extend([
                "# HELP bari_pi_asset_pose_quality_mean Mean quality value across persisted pose samples.",
                "# TYPE bari_pi_asset_pose_quality_mean gauge",
                f"bari_pi_asset_pose_quality_mean {float(pose_mean_quality):.12g}",
            ])
        lines.extend([
            "# HELP bari_pi_nav2_telemetry_samples_total Persisted Nav2 telemetry samples for simulation missions.",
            "# TYPE bari_pi_nav2_telemetry_samples_total gauge",
            f"bari_pi_nav2_telemetry_samples_total {sample_count or 0}",
            "# HELP bari_pi_nav2_max_recoveries Maximum observed Nav2 recovery count across simulation telemetry.",
            "# TYPE bari_pi_nav2_max_recoveries gauge",
            f"bari_pi_nav2_max_recoveries {max_recoveries or 0}",
        ])
        optional_metrics = (
            ("bari_pi_nav2_position_tracking_error_mean_abs_meters", mean_position,
             "Mean absolute Nav2 position tracking error in meters."),
            ("bari_pi_nav2_position_tracking_error_max_abs_meters", max_position,
             "Maximum absolute Nav2 position tracking error in meters."),
            ("bari_pi_nav2_heading_tracking_error_mean_abs_radians", mean_heading,
             "Mean absolute Nav2 heading tracking error in radians."),
            ("bari_pi_nav2_heading_tracking_error_max_abs_radians", max_heading,
             "Maximum absolute Nav2 heading tracking error in radians."),
        )
        for metric_name, metric_value, help_text in optional_metrics:
            lines.extend([f"# HELP {metric_name} {help_text}", f"# TYPE {metric_name} gauge"])
            if metric_value is not None:
                lines.append(f"{metric_name} {float(metric_value):.12g}")
        return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4; charset=utf-8")

    return app


def run() -> None:
    import uvicorn
    uvicorn.run(
        "bari_pi.api:create_app",
        factory=True,
        host=os.getenv("BARI_PI_HOST", "127.0.0.1"),
        port=int(os.getenv("BARI_PI_PORT", "8000")),
    )
