"""SQLAlchemy persistence for observations, decision audits and simulated runs."""
from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Integer, String, Text, UniqueConstraint, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


class AssetRow(Base):
    __tablename__ = "assets"
    __table_args__ = (
        UniqueConstraint("domain", "site_id", "asset_tag", name="uq_assets_domain_site_tag"),
        CheckConstraint("status IN ('active', 'retired')", name="ck_assets_status"),
    )

    asset_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    domain: Mapped[str] = mapped_column(String(32), index=True)
    site_id: Mapped[str] = mapped_column(String(128), index=True)
    asset_tag: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(128))
    asset_type: Mapped[str] = mapped_column(String(64), index=True)
    parent_asset_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("assets.asset_id"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    location_json: Mapped[str] = mapped_column(Text, default="{}")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[str] = mapped_column(String(40), index=True)
    updated_at: Mapped[str] = mapped_column(String(40), index=True)
    retired_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    retirement_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)


class AssetChangeRow(Base):
    __tablename__ = "asset_change_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('created', 'updated', 'retired')",
            name="ck_asset_change_event_type",
        ),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    asset_id: Mapped[str] = mapped_column(String(36), ForeignKey("assets.asset_id"), index=True)
    event_type: Mapped[str] = mapped_column(String(16), index=True)
    occurred_at: Mapped[str] = mapped_column(String(40), index=True)
    changes_json: Mapped[str] = mapped_column(Text)


class ObservationRow(Base):
    __tablename__ = "observations"

    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    asset_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("assets.asset_id"), nullable=True, index=True)
    domain: Mapped[str] = mapped_column(String(32), index=True)
    source_id: Mapped[str] = mapped_column(String(128), index=True)
    metric: Mapped[str] = mapped_column(String(128), index=True)
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(32))
    observed_at: Mapped[str] = mapped_column(String(40), index=True)
    quality: Mapped[float] = mapped_column(Float)
    received_at: Mapped[str] = mapped_column(String(40), index=True)


class AuditRow(Base):
    __tablename__ = "decision_audit"

    audit_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    action: Mapped[str] = mapped_column(String(128))
    target_id: Mapped[str] = mapped_column(String(128), index=True)
    action_class: Mapped[str] = mapped_column(String(32))
    allowed: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str] = mapped_column(String(256))
    audit_digest: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[str] = mapped_column(String(40), index=True)


class ExecutionRow(Base):
    __tablename__ = "simulated_executions"

    execution_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    action: Mapped[str] = mapped_column(String(128))
    target_id: Mapped[str] = mapped_column(String(128), index=True)
    execution: Mapped[str] = mapped_column(String(24))
    audit_id: Mapped[str] = mapped_column(String(36), ForeignKey("decision_audit.audit_id"), index=True)
    created_at: Mapped[str] = mapped_column(String(40), index=True)


class RobotMissionRow(Base):
    __tablename__ = "robot_missions"

    mission_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    robot_id: Mapped[str] = mapped_column(String(128), index=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    distance_cells: Mapped[int] = mapped_column()
    battery_start_percent: Mapped[float] = mapped_column(Float)
    battery_remaining_estimate_percent: Mapped[float] = mapped_column(Float)
    path_json: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(String(512))
    created_at: Mapped[str] = mapped_column(String(40), index=True)


class InspectionRunRow(Base):
    __tablename__ = "inspection_runs"

    inspection_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    asset_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("assets.asset_id"), nullable=True, index=True)
    frame_id: Mapped[str] = mapped_column(String(128), index=True)
    domain: Mapped[str] = mapped_column(String(32), index=True)
    source_id: Mapped[str] = mapped_column(String(128), index=True)
    model_id: Mapped[str] = mapped_column(String(128))
    model_version: Mapped[str] = mapped_column(String(64))
    risk: Mapped[str] = mapped_column(String(32), index=True)
    findings_json: Mapped[str] = mapped_column(Text)
    explanation: Mapped[str] = mapped_column(String(512))
    evaluated_at: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), index=True)


class Ros2MissionRow(Base):
    __tablename__ = "ros2_simulated_missions"

    mission_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    robot_id: Mapped[str] = mapped_column(String(128), index=True)
    frame_id: Mapped[str] = mapped_column(String(32))
    target_x: Mapped[float] = mapped_column(Float)
    target_y: Mapped[float] = mapped_column(Float)
    target_yaw: Mapped[float] = mapped_column(Float)
    simulation_only: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(24), index=True)
    expires_at: Mapped[str] = mapped_column(String(40), index=True)
    claimed_by: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    result_message: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[str] = mapped_column(String(40), index=True)
    updated_at: Mapped[str] = mapped_column(String(40), index=True)


class Nav2MissionTelemetryRow(Base):
    __tablename__ = "nav2_mission_telemetry"
    __table_args__ = (
        UniqueConstraint("mission_id", "sequence", name="uq_nav2_telemetry_mission_sequence"),
    )

    telemetry_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    mission_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("ros2_simulated_missions.mission_id"), index=True
    )
    sequence: Mapped[int] = mapped_column(Integer)
    worker_id: Mapped[str] = mapped_column(String(128), index=True)
    observed_at: Mapped[str] = mapped_column(String(40), index=True)
    distance_remaining_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_time_remaining_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    navigation_time_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    number_of_recoveries: Mapped[int | None] = mapped_column(Integer, nullable=True)
    current_x: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_y: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_yaw_rad: Mapped[float | None] = mapped_column(Float, nullable=True)
    position_tracking_error_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    heading_tracking_error_rad: Mapped[float | None] = mapped_column(Float, nullable=True)
    received_at: Mapped[str] = mapped_column(String(40), index=True)


class AssetPoseSampleRow(Base):
    """Append-only timestamped pose sample reported by an asset-scoped device."""

    __tablename__ = "asset_pose_samples"
    __table_args__ = (
        CheckConstraint("quality >= 0.0 AND quality <= 1.0", name="ck_asset_pose_quality"),
    )

    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    asset_id: Mapped[str] = mapped_column(String(36), ForeignKey("assets.asset_id"), nullable=False, index=True)
    credential_id: Mapped[str] = mapped_column(String(36), ForeignKey("device_credentials.credential_id"), nullable=False, index=True)
    device_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    site_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    frame_id: Mapped[str] = mapped_column(String(128), nullable=False)
    position_x: Mapped[float] = mapped_column(Float, nullable=False)
    position_y: Mapped[float] = mapped_column(Float, nullable=False)
    position_z: Mapped[float] = mapped_column(Float, nullable=False)
    orientation_x: Mapped[float] = mapped_column(Float, nullable=False)
    orientation_y: Mapped[float] = mapped_column(Float, nullable=False)
    orientation_z: Mapped[float] = mapped_column(Float, nullable=False)
    orientation_w: Mapped[float] = mapped_column(Float, nullable=False)
    observed_at: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    received_at: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    quality: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)

class DeviceCredentialRow(Base):
    """Hashed, site/asset-scoped machine credential; raw tokens are never stored."""

    __tablename__ = "device_credentials"

    credential_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    site_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    asset_id: Mapped[str] = mapped_column(String(36), ForeignKey("assets.asset_id"), nullable=False, index=True)
    token_sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    expires_at: Mapped[str] = mapped_column(String(40), nullable=False)
    revoked_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_used_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class DeviceCredentialEventRow(Base):
    """Append-only application audit of device credential issuance and revocation."""

    __tablename__ = "device_credential_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('issued', 'revoked')",
            name="ck_device_credential_event_type",
        ),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    credential_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("device_credentials.credential_id"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(16), index=True)
    occurred_at: Mapped[str] = mapped_column(String(40), index=True)
    details_json: Mapped[str] = mapped_column(Text)


def build_database(database_url: str):
    """Build a DB engine. PostgreSQL uses the optional psycopg driver."""
    kwargs = {"pool_pre_ping": True}
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if database_url.endswith(":memory:") or database_url.endswith("/:memory:"):
            kwargs["poolclass"] = StaticPool
    engine = create_engine(database_url, **kwargs)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return engine, factory
