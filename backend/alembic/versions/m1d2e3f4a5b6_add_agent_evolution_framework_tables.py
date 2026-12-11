"""add_agent_evolution_framework_tables

Revision ID: m1d2e3f4a5b6
Revises: l1c2d3e4f5a6
Create Date: 2026-12-11 16:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "m1d2e3f4a5b6"
down_revision = "l1c2d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_evaluation_datasets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("dataset_key", sa.String(length=120), nullable=False, unique=True),
        sa.Column("agent_key", sa.String(length=100), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False, server_default="1.0.0"),
        sa.Column("task_type", sa.String(length=100), nullable=False, server_default="general_analysis"),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("cases_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("case_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("adversarial_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_by_snapshot", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_agent_eval_datasets_key", "agent_evaluation_datasets", ["dataset_key"])
    op.create_index("ix_agent_eval_datasets_agent_key", "agent_evaluation_datasets", ["agent_key"])

    op.create_table(
        "agent_release_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("agent_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("agent_definitions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_key", sa.String(length=100), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("generation_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("previous_approved_version", sa.String(length=32), nullable=True),
        sa.Column("rollback_target_version", sa.String(length=32), nullable=True),
        sa.Column("manifest_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("lifecycle_stage", sa.String(length=32), nullable=False, server_default="DEVELOPMENT"),
        sa.Column("shadow_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("shadow_traffic_percent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("shadow_runs_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("shadow_agreement_rate", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("shadow_avg_latency_ms", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("canary_traffic_percent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("canary_tenant_allowlist", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("canary_runs_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("canary_error_rate", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("canary_avg_latency_ms", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("is_approved", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("guardian_release_approved", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("human_approved_by_snapshot", sa.String(length=255), nullable=True),
        sa.Column("human_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_snapshot", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("agent_key", "version", name="uq_platform_agent_release_key_ver"),
    )
    op.create_index("ix_platform_agent_release_agent_id", "agent_release_records", ["agent_id"])
    op.create_index("ix_platform_agent_release_agent_key", "agent_release_records", ["agent_key"])
    op.create_index("ix_platform_agent_release_stage", "agent_release_records", ["lifecycle_stage"])

    op.create_table(
        "agent_evaluation_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("agent_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("agent_definitions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("release_record_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("agent_release_records.id", ondelete="SET NULL"), nullable=True),
        sa.Column("agent_key", sa.String(length=100), nullable=False),
        sa.Column("candidate_version", sa.String(length=32), nullable=False),
        sa.Column("baseline_version", sa.String(length=32), nullable=True),
        sa.Column("dataset_key", sa.String(length=120), nullable=False),
        sa.Column("evaluation_stage", sa.String(length=32), nullable=False, server_default="OFFLINE_EVAL"),
        sa.Column("accuracy", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("precision", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("recall", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("false_positive_rate", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("false_negative_rate", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("evidence_grounding_score", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("avg_latency_ms", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("resource_consumption_mb", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("security_robustness_score", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("reliability_rate", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("regression_delta", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("offline_eval_passed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("security_validation_passed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("regression_passed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("overall_passed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("failure_reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("metrics_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("evaluated_by_snapshot", sa.String(length=255), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_platform_agent_eval_agent_id", "agent_evaluation_records", ["agent_id"])
    op.create_index("ix_platform_agent_eval_agent_key", "agent_evaluation_records", ["agent_key"])
    op.create_index("ix_platform_agent_eval_evaluated_at", "agent_evaluation_records", ["evaluated_at"])

    op.create_table(
        "agent_shadow_comparisons",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("release_record_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("agent_release_records.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_key", sa.String(length=100), nullable=False),
        sa.Column("candidate_version", sa.String(length=32), nullable=False),
        sa.Column("baseline_version", sa.String(length=32), nullable=False),
        sa.Column("case_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("execution_mode", sa.String(length=16), nullable=False, server_default="SHADOW"),
        sa.Column("baseline_risk_band", sa.String(length=32), nullable=True),
        sa.Column("candidate_risk_band", sa.String(length=32), nullable=True),
        sa.Column("score_delta", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("baseline_latency_ms", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("candidate_latency_ms", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("agreed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("evidence_grounded", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("candidate_error", sa.Text(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_agent_shadow_release_id", "agent_shadow_comparisons", ["release_record_id"])
    op.create_index("ix_agent_shadow_agent_key", "agent_shadow_comparisons", ["agent_key"])
    op.create_index("ix_agent_shadow_recorded_at", "agent_shadow_comparisons", ["recorded_at"])


def downgrade():
    op.drop_index("ix_agent_shadow_recorded_at", table_name="agent_shadow_comparisons")
    op.drop_index("ix_agent_shadow_agent_key", table_name="agent_shadow_comparisons")
    op.drop_index("ix_agent_shadow_release_id", table_name="agent_shadow_comparisons")
    op.drop_table("agent_shadow_comparisons")

    op.drop_index("ix_platform_agent_eval_evaluated_at", table_name="agent_evaluation_records")
    op.drop_index("ix_platform_agent_eval_agent_key", table_name="agent_evaluation_records")
    op.drop_index("ix_platform_agent_eval_agent_id", table_name="agent_evaluation_records")
    op.drop_table("agent_evaluation_records")

    op.drop_index("ix_platform_agent_release_stage", table_name="agent_release_records")
    op.drop_index("ix_platform_agent_release_agent_key", table_name="agent_release_records")
    op.drop_index("ix_platform_agent_release_agent_id", table_name="agent_release_records")
    op.drop_table("agent_release_records")

    op.drop_index("ix_agent_eval_datasets_agent_key", table_name="agent_evaluation_datasets")
    op.drop_index("ix_agent_eval_datasets_key", table_name="agent_evaluation_datasets")
    op.drop_table("agent_evaluation_datasets")
