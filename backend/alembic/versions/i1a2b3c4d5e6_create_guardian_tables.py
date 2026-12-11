"""create_guardian_tables

Revision ID: i1a2b3c4d5e6
Revises: h1a2b3c4d5e6
Create Date: 2026-11-23 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'i1a2b3c4d5e6'
down_revision = 'h1a2b3c4d5e6'
branch_labels = None
depends_on = None


def upgrade():
    # 0. Create sequence for human-readable incident numbers
    op.execute(sa.text("CREATE SEQUENCE IF NOT EXISTS guardian_incident_number_seq START WITH 1001 INCREMENT BY 1"))

    # 1. guardian_engines (Registry of supervised and supervisory engines)
    op.create_table(
        'guardian_engines',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('engine_name', sa.String(length=100), nullable=False, unique=True),
        sa.Column('version', sa.String(length=20), nullable=False, server_default='1.0.0'),
        sa.Column('description', sa.String(length=500), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=False, server_default='REGISTERED'),
        sa.Column('autonomy_level', sa.String(length=5), nullable=False, server_default='L0'),
        sa.Column('health_status', sa.String(length=30), nullable=False, server_default='UNKNOWN'),
        sa.Column('last_heartbeat', sa.DateTime(timezone=True), nullable=True),
        sa.Column('configuration', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('registered_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_guardian_engines_engine_name', 'guardian_engines', ['engine_name'])
    op.create_index('ix_guardian_engines_status', 'guardian_engines', ['status'])
    op.create_index('ix_guardian_engines_autonomy', 'guardian_engines', ['autonomy_level'])

    # 2. guardian_incidents (Operational failure incidents)
    op.create_table(
        'guardian_incidents',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('incident_number', sa.Integer(), nullable=False, unique=True),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('severity', sa.String(length=5), nullable=False, server_default='P3'),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='DETECTED'),
        sa.Column('source_engine', sa.String(length=100), nullable=True),
        sa.Column('affected_subsystems', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('affected_workflows', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('root_cause_hypothesis', sa.Text(), nullable=True),
        sa.Column('correlation_group', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('confidence_score', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('initial_telemetry', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('detected_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('escalated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_guardian_incidents_severity_status', 'guardian_incidents', ['severity', 'status'])
    op.create_index('ix_guardian_incidents_detected_at', 'guardian_incidents', ['detected_at'])
    op.create_index('ix_guardian_incidents_source_engine', 'guardian_incidents', ['source_engine'])
    op.create_index('ix_guardian_incidents_status', 'guardian_incidents', ['status'])
    op.create_index('ix_guardian_incidents_correlation_group', 'guardian_incidents', ['correlation_group'])

    # 3. guardian_incident_events (Cryptographic SHA-256 hash-chained timeline)
    op.create_table(
        'guardian_incident_events',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('incident_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('guardian_incidents.id', ondelete='CASCADE'), nullable=False),
        sa.Column('event_type', sa.String(length=50), nullable=False),
        sa.Column('engine_name', sa.String(length=100), nullable=True),
        sa.Column('actor', sa.String(length=255), nullable=True),
        sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('previous_hash', sa.String(length=64), nullable=False),
        sa.Column('event_hash', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_guardian_incident_events_incident_time', 'guardian_incident_events', ['incident_id', 'created_at'])
    op.create_index('ix_guardian_incident_events_incident_id', 'guardian_incident_events', ['incident_id'])

    # 4. guardian_recovery_plans (Proposed & approved recovery plans)
    op.create_table(
        'guardian_recovery_plans',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('incident_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('guardian_incidents.id', ondelete='CASCADE'), nullable=False),
        sa.Column('proposed_by_engine', sa.String(length=100), nullable=False),
        sa.Column('action_type', sa.String(length=100), nullable=False),
        sa.Column('action_parameters', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('action_description', sa.Text(), nullable=True),
        sa.Column('risk_level', sa.String(length=10), nullable=False, server_default='LOW'),
        sa.Column('requires_approval', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('approved_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('rejected_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('rejected_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('rejection_reason', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='PROPOSED'),
        sa.Column('blast_radius_assessment', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('rollback_procedure', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('max_retries', sa.Integer(), nullable=False, server_default='3'),
        sa.Column('cooldown_seconds', sa.Integer(), nullable=False, server_default='900'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_guardian_recovery_plans_incident', 'guardian_recovery_plans', ['incident_id'])
    op.create_index('ix_guardian_recovery_plans_status', 'guardian_recovery_plans', ['status'])

    # 5. guardian_execution_records (Execution audit trail)
    op.create_table(
        'guardian_execution_records',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('plan_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('guardian_recovery_plans.id', ondelete='CASCADE'), nullable=False),
        sa.Column('incident_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('guardian_incidents.id', ondelete='CASCADE'), nullable=False),
        sa.Column('engine_name', sa.String(length=100), nullable=False),
        sa.Column('action_type', sa.String(length=100), nullable=False),
        sa.Column('parameters', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='PENDING'),
        sa.Column('attempt_number', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
    )
    op.create_index('ix_guardian_execution_plan', 'guardian_execution_records', ['plan_id'])
    op.create_index('ix_guardian_execution_status', 'guardian_execution_records', ['status'])
    op.create_index('ix_guardian_execution_incident_id', 'guardian_execution_records', ['incident_id'])

    # 6. guardian_verification_records (Mandatory independent verification gates)
    op.create_table(
        'guardian_verification_records',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('execution_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('guardian_execution_records.id', ondelete='CASCADE'), nullable=False),
        sa.Column('incident_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('guardian_incidents.id', ondelete='CASCADE'), nullable=False),
        sa.Column('verification_type', sa.String(length=50), nullable=False),
        sa.Column('engine_name', sa.String(length=100), nullable=False),
        sa.Column('target_subsystem', sa.String(length=100), nullable=False),
        sa.Column('expected_state', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('actual_state', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('passed', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('confidence_score', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('failure_reason', sa.Text(), nullable=True),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_guardian_verification_execution', 'guardian_verification_records', ['execution_id'])
    op.create_index('ix_guardian_verification_subsystem', 'guardian_verification_records', ['target_subsystem'])
    op.create_index('ix_guardian_verification_incident_id', 'guardian_verification_records', ['incident_id'])

    # 7. guardian_notifications (Alert notifications & multi-channel logs)
    op.create_table(
        'guardian_notifications',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('incident_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('guardian_incidents.id', ondelete='CASCADE'), nullable=False),
        sa.Column('channel', sa.String(length=20), nullable=False),
        sa.Column('priority', sa.String(length=10), nullable=False, server_default='MEDIUM'),
        sa.Column('recipient', sa.String(length=255), nullable=True),
        sa.Column('subject', sa.String(length=255), nullable=True),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='PENDING'),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('acknowledged_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('acknowledged_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_guardian_notifications_incident_id', 'guardian_notifications', ['incident_id'])
    op.create_index('ix_guardian_notifications_status', 'guardian_notifications', ['status'])
    op.create_index('ix_guardian_notifications_channel', 'guardian_notifications', ['channel'])

    # 8. guardian_metrics (Time-series metrics store)
    op.create_table(
        'guardian_metrics',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('subsystem', sa.String(length=100), nullable=False),
        sa.Column('metric_name', sa.String(length=100), nullable=False),
        sa.Column('metric_value', sa.Float(), nullable=False),
        sa.Column('labels', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_guardian_metrics_subsystem_metric_time', 'guardian_metrics', ['subsystem', 'metric_name', 'recorded_at'])
    op.create_index('ix_guardian_metrics_recorded_at', 'guardian_metrics', ['recorded_at'])


def downgrade():
    op.drop_table('guardian_metrics')
    op.drop_table('guardian_notifications')
    op.drop_table('guardian_verification_records')
    op.drop_table('guardian_execution_records')
    op.drop_table('guardian_recovery_plans')
    op.drop_table('guardian_incident_events')
    op.drop_table('guardian_incidents')
    op.drop_table('guardian_engines')
    op.execute(sa.text("DROP SEQUENCE IF EXISTS guardian_incident_number_seq"))
