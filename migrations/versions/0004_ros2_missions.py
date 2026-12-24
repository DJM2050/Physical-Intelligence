"""Persist simulation-only ROS 2/Nav2 mission queue and worker status."""
from alembic import op
import sqlalchemy as sa

revision = "0004_ros2_missions"
down_revision = "0003_inspection_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ros2_simulated_missions",
        sa.Column("mission_id", sa.String(length=36), primary_key=True),
        sa.Column("robot_id", sa.String(length=128), nullable=False),
        sa.Column("frame_id", sa.String(length=32), nullable=False),
        sa.Column("target_x", sa.Float(), nullable=False),
        sa.Column("target_y", sa.Float(), nullable=False),
        sa.Column("target_yaw", sa.Float(), nullable=False),
        sa.Column("simulation_only", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("expires_at", sa.String(length=40), nullable=False),
        sa.Column("claimed_by", sa.String(length=128), nullable=True),
        sa.Column("result_message", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
    )
    op.create_index("ix_ros2_simulated_missions_robot_id", "ros2_simulated_missions", ["robot_id"])
    op.create_index("ix_ros2_simulated_missions_status", "ros2_simulated_missions", ["status"])
    op.create_index("ix_ros2_simulated_missions_expires_at", "ros2_simulated_missions", ["expires_at"])
    op.create_index("ix_ros2_simulated_missions_claimed_by", "ros2_simulated_missions", ["claimed_by"])
    op.create_index("ix_ros2_simulated_missions_created_at", "ros2_simulated_missions", ["created_at"])
    op.create_index("ix_ros2_simulated_missions_updated_at", "ros2_simulated_missions", ["updated_at"])


def downgrade() -> None:
    op.drop_index("ix_ros2_simulated_missions_updated_at", table_name="ros2_simulated_missions")
    op.drop_index("ix_ros2_simulated_missions_created_at", table_name="ros2_simulated_missions")
    op.drop_index("ix_ros2_simulated_missions_claimed_by", table_name="ros2_simulated_missions")
    op.drop_index("ix_ros2_simulated_missions_expires_at", table_name="ros2_simulated_missions")
    op.drop_index("ix_ros2_simulated_missions_status", table_name="ros2_simulated_missions")
    op.drop_index("ix_ros2_simulated_missions_robot_id", table_name="ros2_simulated_missions")
    op.drop_table("ros2_simulated_missions")
