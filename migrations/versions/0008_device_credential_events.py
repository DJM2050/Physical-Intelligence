"""Add append-only application audit events for device credentials."""
from alembic import op
import sqlalchemy as sa


revision = "0008_device_credential_events"
down_revision = "0007_device_credentials"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "device_credential_events",
        sa.Column("event_id", sa.String(length=36), primary_key=True),
        sa.Column(
            "credential_id",
            sa.String(length=36),
            sa.ForeignKey("device_credentials.credential_id"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(length=16), nullable=False),
        sa.Column("occurred_at", sa.String(length=40), nullable=False),
        sa.Column("details_json", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "event_type IN ('issued', 'revoked')",
            name="ck_device_credential_event_type",
        ),
    )
    op.create_index("ix_device_credential_events_credential_id", "device_credential_events", ["credential_id"])
    op.create_index("ix_device_credential_events_event_type", "device_credential_events", ["event_type"])
    op.create_index("ix_device_credential_events_occurred_at", "device_credential_events", ["occurred_at"])


def downgrade() -> None:
    op.drop_index("ix_device_credential_events_occurred_at", table_name="device_credential_events")
    op.drop_index("ix_device_credential_events_event_type", table_name="device_credential_events")
    op.drop_index("ix_device_credential_events_credential_id", table_name="device_credential_events")
    op.drop_table("device_credential_events")
