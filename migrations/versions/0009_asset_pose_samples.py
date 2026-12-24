"""Persist append-only device-authenticated spatial pose samples."""
from alembic import op
import sqlalchemy as sa


revision = "0009_asset_pose_samples"
down_revision = "0008_device_credential_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "asset_pose_samples",
        sa.Column("event_id", sa.String(length=128), primary_key=True),
        sa.Column("asset_id", sa.String(length=36), sa.ForeignKey("assets.asset_id"), nullable=False),
        sa.Column("credential_id", sa.String(length=36), sa.ForeignKey("device_credentials.credential_id"), nullable=False),
        sa.Column("device_id", sa.String(length=128), nullable=False),
        sa.Column("site_id", sa.String(length=128), nullable=False),
        sa.Column("domain", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.String(length=128), nullable=False),
        sa.Column("frame_id", sa.String(length=128), nullable=False),
        sa.Column("position_x", sa.Float(), nullable=False),
        sa.Column("position_y", sa.Float(), nullable=False),
        sa.Column("position_z", sa.Float(), nullable=False),
        sa.Column("orientation_x", sa.Float(), nullable=False),
        sa.Column("orientation_y", sa.Float(), nullable=False),
        sa.Column("orientation_z", sa.Float(), nullable=False),
        sa.Column("orientation_w", sa.Float(), nullable=False),
        sa.Column("observed_at", sa.String(length=40), nullable=False),
        sa.Column("received_at", sa.String(length=40), nullable=False),
        sa.Column("quality", sa.Float(), nullable=False, server_default="1.0"),
        sa.CheckConstraint(
            "quality >= 0.0 AND quality <= 1.0",
            name="ck_asset_pose_quality",
        ),
    )
    op.create_index("ix_asset_pose_samples_asset_id", "asset_pose_samples", ["asset_id"])
    op.create_index("ix_asset_pose_samples_credential_id", "asset_pose_samples", ["credential_id"])
    op.create_index("ix_asset_pose_samples_device_id", "asset_pose_samples", ["device_id"])
    op.create_index("ix_asset_pose_samples_site_id", "asset_pose_samples", ["site_id"])
    op.create_index("ix_asset_pose_samples_observed_at", "asset_pose_samples", ["observed_at"])
    op.create_index("ix_asset_pose_samples_received_at", "asset_pose_samples", ["received_at"])
    op.create_index(
        "ix_asset_pose_samples_asset_observed_event",
        "asset_pose_samples",
        ["asset_id", "observed_at", "event_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_asset_pose_samples_asset_observed_event", table_name="asset_pose_samples")
    op.drop_index("ix_asset_pose_samples_received_at", table_name="asset_pose_samples")
    op.drop_index("ix_asset_pose_samples_observed_at", table_name="asset_pose_samples")
    op.drop_index("ix_asset_pose_samples_site_id", table_name="asset_pose_samples")
    op.drop_index("ix_asset_pose_samples_device_id", table_name="asset_pose_samples")
    op.drop_index("ix_asset_pose_samples_credential_id", table_name="asset_pose_samples")
    op.drop_index("ix_asset_pose_samples_asset_id", table_name="asset_pose_samples")
    op.drop_table("asset_pose_samples")
