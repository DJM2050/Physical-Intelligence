"""Create hashed, site-scoped device credentials.

Revision ID: 0007_device_credentials
Revises: 0007_asset_change_events
"""
from alembic import op
import sqlalchemy as sa


revision = "0007_device_credentials"
down_revision = "0007_asset_change_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "device_credentials",
        sa.Column("credential_id", sa.String(length=36), primary_key=True),
        sa.Column("device_id", sa.String(length=128), nullable=False),
        sa.Column("site_id", sa.String(length=128), nullable=False),
        sa.Column("domain", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.String(length=128), nullable=False),
        sa.Column("asset_id", sa.String(length=36), sa.ForeignKey("assets.asset_id"), nullable=False),
        sa.Column("token_sha256", sa.String(length=64), nullable=False, unique=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("expires_at", sa.String(length=40), nullable=False),
        sa.Column("revoked_at", sa.String(length=40), nullable=True),
        sa.Column("last_used_at", sa.String(length=40), nullable=True),
    )
    op.create_index("ix_device_credentials_device_id", "device_credentials", ["device_id"])
    op.create_index("ix_device_credentials_site_id", "device_credentials", ["site_id"])
    op.create_index("ix_device_credentials_asset_id", "device_credentials", ["asset_id"])


def downgrade() -> None:
    op.drop_index("ix_device_credentials_asset_id", table_name="device_credentials")
    op.drop_index("ix_device_credentials_site_id", table_name="device_credentials")
    op.drop_index("ix_device_credentials_device_id", table_name="device_credentials")
    op.drop_table("device_credentials")
