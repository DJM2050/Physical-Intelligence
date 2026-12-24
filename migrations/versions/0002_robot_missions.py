"""Persist simulated robot navigation mission plans."""
from alembic import op
import sqlalchemy as sa

revision = "0002_robot_missions"
down_revision = "0001_bari_pi_core"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "robot_missions",
        sa.Column("mission_id", sa.String(length=36), primary_key=True),
        sa.Column("robot_id", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("distance_cells", sa.Integer(), nullable=False),
        sa.Column("battery_start_percent", sa.Float(), nullable=False),
        sa.Column("battery_remaining_estimate_percent", sa.Float(), nullable=False),
        sa.Column("path_json", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(length=512), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
    )
    op.create_index("ix_robot_missions_robot_id", "robot_missions", ["robot_id"])
    op.create_index("ix_robot_missions_status", "robot_missions", ["status"])
    op.create_index("ix_robot_missions_created_at", "robot_missions", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_robot_missions_created_at", table_name="robot_missions")
    op.drop_index("ix_robot_missions_status", table_name="robot_missions")
    op.drop_index("ix_robot_missions_robot_id", table_name="robot_missions")
    op.drop_table("robot_missions")
