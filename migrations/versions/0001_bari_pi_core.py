"""Create BARI PI observation, audit and simulation tables."""
from alembic import op
import sqlalchemy as sa

revision = "0001_bari_pi_core"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "observations",
        sa.Column("event_id", sa.String(length=128), primary_key=True),
        sa.Column("domain", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.String(length=128), nullable=False),
        sa.Column("metric", sa.String(length=128), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=False),
        sa.Column("observed_at", sa.String(length=40), nullable=False),
        sa.Column("quality", sa.Float(), nullable=False),
        sa.Column("received_at", sa.String(length=40), nullable=False),
    )
    op.create_index("ix_observations_domain", "observations", ["domain"])
    op.create_index("ix_observations_source_id", "observations", ["source_id"])
    op.create_index("ix_observations_metric", "observations", ["metric"])
    op.create_index("ix_observations_observed_at", "observations", ["observed_at"])
    op.create_index("ix_observations_received_at", "observations", ["received_at"])

    op.create_table(
        "decision_audit",
        sa.Column("audit_id", sa.String(length=36), primary_key=True),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("target_id", sa.String(length=128), nullable=False),
        sa.Column("action_class", sa.String(length=32), nullable=False),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(length=256), nullable=False),
        sa.Column("audit_digest", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
    )
    op.create_index("ix_decision_audit_target_id", "decision_audit", ["target_id"])
    op.create_index("ix_decision_audit_audit_digest", "decision_audit", ["audit_digest"])
    op.create_index("ix_decision_audit_created_at", "decision_audit", ["created_at"])

    op.create_table(
        "simulated_executions",
        sa.Column("execution_id", sa.String(length=36), primary_key=True),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("target_id", sa.String(length=128), nullable=False),
        sa.Column("execution", sa.String(length=24), nullable=False),
        sa.Column("audit_id", sa.String(length=36), sa.ForeignKey("decision_audit.audit_id"), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
    )
    op.create_index("ix_simulated_executions_target_id", "simulated_executions", ["target_id"])
    op.create_index("ix_simulated_executions_audit_id", "simulated_executions", ["audit_id"])
    op.create_index("ix_simulated_executions_created_at", "simulated_executions", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_simulated_executions_created_at", table_name="simulated_executions")
    op.drop_index("ix_simulated_executions_audit_id", table_name="simulated_executions")
    op.drop_index("ix_simulated_executions_target_id", table_name="simulated_executions")
    op.drop_table("simulated_executions")
    op.drop_index("ix_decision_audit_created_at", table_name="decision_audit")
    op.drop_index("ix_decision_audit_audit_digest", table_name="decision_audit")
    op.drop_index("ix_decision_audit_target_id", table_name="decision_audit")
    op.drop_table("decision_audit")
    op.drop_index("ix_observations_received_at", table_name="observations")
    op.drop_index("ix_observations_observed_at", table_name="observations")
    op.drop_index("ix_observations_metric", table_name="observations")
    op.drop_index("ix_observations_source_id", table_name="observations")
    op.drop_index("ix_observations_domain", table_name="observations")
    op.drop_table("observations")
