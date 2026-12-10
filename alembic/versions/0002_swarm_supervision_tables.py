"""swarm_supervision_tables

Revision ID: 0002_swarm_supervision_tables
Revises: 0001_initial_guardian_schema
Create Date: 2026-12-11 00:35:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_swarm_supervision_tables"
down_revision = "0001_initial_guardian_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "guardian_swarm_states",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("swarm_key", sa.String(100), nullable=False, unique=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("execution_mode", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("current_version", sa.String(32), nullable=False, server_default="1.0.0"),
        sa.Column("available_versions", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("capabilities", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("compatibility_info", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("security_evaluation_status", sa.String(32), nullable=False, server_default="PASSED"),
        sa.Column("health_status", sa.String(24), nullable=False, server_default="HEALTHY"),
        sa.Column("circuit_state", sa.String(24), nullable=False, server_default="CLOSED"),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("circuit_opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_failover_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_health_check", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metrics_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_guardian_swarm_states_mode", "guardian_swarm_states", ["execution_mode"])
    op.create_index("ix_guardian_swarm_states_circuit", "guardian_swarm_states", ["circuit_state"])

    op.create_table(
        "guardian_swarm_health_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("swarm_key", sa.String(100), nullable=False),
        sa.Column("event_type", sa.String(48), nullable=False),
        sa.Column("health_status", sa.String(24), nullable=False),
        sa.Column("failure_rate", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("avg_latency_ms", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("invalid_output_rate", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("dependency_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("security_violations", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_guardian_swarm_health_events_swarm_key", "guardian_swarm_health_events", ["swarm_key"])
    op.create_index("ix_guardian_swarm_health_events_recorded_at", "guardian_swarm_health_events", ["recorded_at"])

    op.create_table(
        "guardian_swarm_failover_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
        sa.Column("primary_swarm_key", sa.String(100), nullable=False),
        sa.Column("standby_swarm_key", sa.String(100), nullable=False),
        sa.Column("trigger_reason", sa.Text(), nullable=False),
        sa.Column("autonomy_level", sa.String(8), nullable=False, server_default="L0"),
        sa.Column("requires_approval", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("status", sa.String(32), nullable=False, server_default="RECOMMENDED"),
        sa.Column("reconciled_task_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("outcome_verified", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_guardian_swarm_failover_primary", "guardian_swarm_failover_events", ["primary_swarm_key"])

    op.create_table(
        "guardian_agent_release_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("agent_key", sa.String(100), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("previous_version", sa.String(32), nullable=True),
        sa.Column("release_stage", sa.String(32), nullable=False, server_default="PRODUCTION"),
        sa.Column("is_approved", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("approved_by_snapshot", sa.String(255), nullable=True),
        sa.Column("rollback_target_version", sa.String(32), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_guardian_agent_release_agent_key", "guardian_agent_release_records", ["agent_key"])

    op.create_table(
        "guardian_agent_evaluation_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("agent_key", sa.String(100), nullable=False),
        sa.Column("candidate_version", sa.String(32), nullable=False),
        sa.Column("baseline_version", sa.String(32), nullable=True),
        sa.Column("accuracy", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("precision", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("recall", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("false_positive_rate", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("avg_latency_ms", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("security_passed", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("regression_passed", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("metrics_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_guardian_agent_eval_agent_key", "guardian_agent_evaluation_records", ["agent_key"])


def downgrade() -> None:
    op.drop_index("ix_guardian_agent_eval_agent_key", table_name="guardian_agent_evaluation_records")
    op.drop_table("guardian_agent_evaluation_records")
    op.drop_index("ix_guardian_agent_release_agent_key", table_name="guardian_agent_release_records")
    op.drop_table("guardian_agent_release_records")
    op.drop_index("ix_guardian_swarm_failover_primary", table_name="guardian_swarm_failover_events")
    op.drop_table("guardian_swarm_failover_events")
    op.drop_index("ix_guardian_swarm_health_events_recorded_at", table_name="guardian_swarm_health_events")
    op.drop_index("ix_guardian_swarm_health_events_swarm_key", table_name="guardian_swarm_health_events")
    op.drop_table("guardian_swarm_health_events")
    op.drop_index("ix_guardian_swarm_states_circuit", table_name="guardian_swarm_states")
    op.drop_index("ix_guardian_swarm_states_mode", table_name="guardian_swarm_states")
    op.drop_table("guardian_swarm_states")
