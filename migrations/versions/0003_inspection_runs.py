"""Persist BARI PI computer-vision inspection evaluations."""
from alembic import op
import sqlalchemy as sa

revision = "0003_inspection_runs"
down_revision = "0002_robot_missions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "inspection_runs",
        sa.Column("inspection_id", sa.String(length=36), primary_key=True),
        sa.Column("frame_id", sa.String(length=128), nullable=False),
        sa.Column("domain", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.String(length=128), nullable=False),
        sa.Column("model_id", sa.String(length=128), nullable=False),
        sa.Column("model_version", sa.String(length=64), nullable=False),
        sa.Column("risk", sa.String(length=32), nullable=False),
        sa.Column("findings_json", sa.Text(), nullable=False),
        sa.Column("explanation", sa.String(length=512), nullable=False),
        sa.Column("evaluated_at", sa.String(length=40), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
    )
    op.create_index("ix_inspection_runs_frame_id", "inspection_runs", ["frame_id"])
    op.create_index("ix_inspection_runs_domain", "inspection_runs", ["domain"])
    op.create_index("ix_inspection_runs_source_id", "inspection_runs", ["source_id"])
    op.create_index("ix_inspection_runs_risk", "inspection_runs", ["risk"])
    op.create_index("ix_inspection_runs_created_at", "inspection_runs", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_inspection_runs_created_at", table_name="inspection_runs")
    op.drop_index("ix_inspection_runs_risk", table_name="inspection_runs")
    op.drop_index("ix_inspection_runs_source_id", table_name="inspection_runs")
    op.drop_index("ix_inspection_runs_domain", table_name="inspection_runs")
    op.drop_index("ix_inspection_runs_frame_id", table_name="inspection_runs")
    op.drop_table("inspection_runs")
