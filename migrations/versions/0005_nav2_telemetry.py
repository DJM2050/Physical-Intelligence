"""Persist idempotent Nav2 execution telemetry for simulated missions."""
from alembic import op
import sqlalchemy as sa

revision = "0005_nav2_telemetry"
down_revision = "0004_ros2_missions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "nav2_mission_telemetry",
        sa.Column("telemetry_id", sa.String(length=36), primary_key=True),
        sa.Column(
            "mission_id",
            sa.String(length=36),
            sa.ForeignKey("ros2_simulated_missions.mission_id"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.String(length=128), nullable=False),
        sa.Column("observed_at", sa.String(length=40), nullable=False),
        sa.Column("distance_remaining_m", sa.Float(), nullable=True),
        sa.Column("estimated_time_remaining_s", sa.Float(), nullable=True),
        sa.Column("navigation_time_s", sa.Float(), nullable=True),
        sa.Column("number_of_recoveries", sa.Integer(), nullable=True),
        sa.Column("current_x", sa.Float(), nullable=True),
        sa.Column("current_y", sa.Float(), nullable=True),
        sa.Column("current_yaw_rad", sa.Float(), nullable=True),
        sa.Column("position_tracking_error_m", sa.Float(), nullable=True),
        sa.Column("heading_tracking_error_rad", sa.Float(), nullable=True),
        sa.Column("received_at", sa.String(length=40), nullable=False),
        sa.UniqueConstraint(
            "mission_id", "sequence", name="uq_nav2_telemetry_mission_sequence"
        ),
    )
    op.create_index(
        "ix_nav2_mission_telemetry_mission_id",
        "nav2_mission_telemetry",
        ["mission_id"],
    )
    op.create_index(
        "ix_nav2_mission_telemetry_worker_id",
        "nav2_mission_telemetry",
        ["worker_id"],
    )
    op.create_index(
        "ix_nav2_mission_telemetry_observed_at",
        "nav2_mission_telemetry",
        ["observed_at"],
    )
    op.create_index(
        "ix_nav2_mission_telemetry_received_at",
        "nav2_mission_telemetry",
        ["received_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_nav2_mission_telemetry_received_at", table_name="nav2_mission_telemetry")
    op.drop_index("ix_nav2_mission_telemetry_observed_at", table_name="nav2_mission_telemetry")
    op.drop_index("ix_nav2_mission_telemetry_worker_id", table_name="nav2_mission_telemetry")
    op.drop_index("ix_nav2_mission_telemetry_mission_id", table_name="nav2_mission_telemetry")
    op.drop_table("nav2_mission_telemetry")
