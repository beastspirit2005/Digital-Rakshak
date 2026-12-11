"""agent_evolution_governance

Revision ID: 0003_agent_evolution_governance
Revises: 0002_swarm_supervision_tables
Create Date: 2026-12-11 16:05:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_agent_evolution_governance"
down_revision = "0002_swarm_supervision_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("guardian_agent_release_records", sa.Column("generation_number", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("guardian_agent_release_records", sa.Column("manifest_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"))
    op.add_column("guardian_agent_release_records", sa.Column("shadow_agreement_rate", sa.Float(), nullable=False, server_default="0.0"))
    op.add_column("guardian_agent_release_records", sa.Column("canary_percent", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("guardian_agent_release_records", sa.Column("human_approved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("guardian_agent_release_records", sa.Column("evaluation_record_id", postgresql.UUID(as_uuid=True), nullable=True))

    op.add_column("guardian_agent_evaluation_records", sa.Column("evaluation_stage", sa.String(32), nullable=False, server_default="OFFLINE_EVAL"))
    op.add_column("guardian_agent_evaluation_records", sa.Column("false_negative_rate", sa.Float(), nullable=False, server_default="0.0"))
    op.add_column("guardian_agent_evaluation_records", sa.Column("evidence_grounding_score", sa.Float(), nullable=False, server_default="0.0"))
    op.add_column("guardian_agent_evaluation_records", sa.Column("resource_consumption_mb", sa.Float(), nullable=False, server_default="0.0"))
    op.add_column("guardian_agent_evaluation_records", sa.Column("security_robustness_score", sa.Float(), nullable=False, server_default="0.0"))
    op.add_column("guardian_agent_evaluation_records", sa.Column("regression_delta", sa.Float(), nullable=False, server_default="0.0"))
    op.add_column("guardian_agent_evaluation_records", sa.Column("overall_passed", sa.Boolean(), nullable=False, server_default=sa.text("false")))


def downgrade() -> None:
    op.drop_column("guardian_agent_evaluation_records", "overall_passed")
    op.drop_column("guardian_agent_evaluation_records", "regression_delta")
    op.drop_column("guardian_agent_evaluation_records", "security_robustness_score")
    op.drop_column("guardian_agent_evaluation_records", "resource_consumption_mb")
    op.drop_column("guardian_agent_evaluation_records", "evidence_grounding_score")
    op.drop_column("guardian_agent_evaluation_records", "false_negative_rate")
    op.drop_column("guardian_agent_evaluation_records", "evaluation_stage")

    op.drop_column("guardian_agent_release_records", "evaluation_record_id")
    op.drop_column("guardian_agent_release_records", "human_approved_at")
    op.drop_column("guardian_agent_release_records", "canary_percent")
    op.drop_column("guardian_agent_release_records", "shadow_agreement_rate")
    op.drop_column("guardian_agent_release_records", "manifest_snapshot")
    op.drop_column("guardian_agent_release_records", "generation_number")
