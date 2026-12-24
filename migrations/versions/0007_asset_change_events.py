"""Add append-only asset lifecycle change events."""
from alembic import op
import sqlalchemy as sa

revision = "0007_asset_change_events"
down_revision = "0006_asset_registry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "asset_change_events",
        sa.Column("event_id", sa.String(length=36), primary_key=True),
        sa.Column("asset_id", sa.String(length=36), sa.ForeignKey("assets.asset_id"), nullable=False),
        sa.Column("event_type", sa.String(length=16), nullable=False),
        sa.Column("occurred_at", sa.String(length=40), nullable=False),
        sa.Column("changes_json", sa.Text(), nullable=False),
        sa.CheckConstraint("event_type IN ('created', 'updated', 'retired')", name="ck_asset_change_event_type"),
    )
    op.create_index("ix_asset_change_events_asset_id", "asset_change_events", ["asset_id"])
    op.create_index("ix_asset_change_events_event_type", "asset_change_events", ["event_type"])
    op.create_index("ix_asset_change_events_occurred_at", "asset_change_events", ["occurred_at"])


def downgrade() -> None:
    op.drop_index("ix_asset_change_events_occurred_at", table_name="asset_change_events")
    op.drop_index("ix_asset_change_events_event_type", table_name="asset_change_events")
    op.drop_index("ix_asset_change_events_asset_id", table_name="asset_change_events")
    op.drop_table("asset_change_events")
