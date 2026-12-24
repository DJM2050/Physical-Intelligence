"""Add canonical asset registry and link observations/inspections to assets."""
from alembic import op
import sqlalchemy as sa

revision = "0006_asset_registry"
down_revision = "0005_nav2_telemetry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assets",
        sa.Column("asset_id", sa.String(length=36), primary_key=True),
        sa.Column("domain", sa.String(length=32), nullable=False),
        sa.Column("site_id", sa.String(length=128), nullable=False),
        sa.Column("asset_tag", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("asset_type", sa.String(length=64), nullable=False),
        sa.Column("parent_asset_id", sa.String(length=36), sa.ForeignKey("assets.asset_id"), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("location_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("metadata_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
        sa.Column("retired_at", sa.String(length=40), nullable=True),
        sa.Column("retirement_reason", sa.String(length=512), nullable=True),
        sa.UniqueConstraint("domain", "site_id", "asset_tag", name="uq_assets_domain_site_tag"),
        sa.CheckConstraint("status IN ('active', 'retired')", name="ck_assets_status"),
    )
    for column in ("domain", "site_id", "asset_type", "parent_asset_id", "status", "created_at", "updated_at"):
        op.create_index(f"ix_assets_{column}", "assets", [column])

    with op.batch_alter_table("observations") as batch:
        batch.add_column(sa.Column("asset_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key("fk_observations_asset_id_assets", "assets", ["asset_id"], ["asset_id"])
    op.create_index("ix_observations_asset_id", "observations", ["asset_id"])

    with op.batch_alter_table("inspection_runs") as batch:
        batch.add_column(sa.Column("asset_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key("fk_inspection_runs_asset_id_assets", "assets", ["asset_id"], ["asset_id"])
    op.create_index("ix_inspection_runs_asset_id", "inspection_runs", ["asset_id"])


def downgrade() -> None:
    op.drop_index("ix_inspection_runs_asset_id", table_name="inspection_runs")
    with op.batch_alter_table("inspection_runs") as batch:
        batch.drop_constraint("fk_inspection_runs_asset_id_assets", type_="foreignkey")
        batch.drop_column("asset_id")
    op.drop_index("ix_observations_asset_id", table_name="observations")
    with op.batch_alter_table("observations") as batch:
        batch.drop_constraint("fk_observations_asset_id_assets", type_="foreignkey")
        batch.drop_column("asset_id")
    for column in ("updated_at", "created_at", "status", "parent_asset_id", "asset_type", "site_id", "domain"):
        op.drop_index(f"ix_assets_{column}", table_name="assets")
    op.drop_table("assets")
