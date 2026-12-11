"""add_agent_swarm_registry_and_task_tables

Revision ID: j1a2b3c4d5e6
Revises: i1a2b3c4d5e6
Create Date: 2026-12-10 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'j1a2b3c4d5e6'
down_revision = 'i1a2b3c4d5e6'
branch_labels = None
depends_on = None


def upgrade():
    # 1. Agent Infrastructure
    op.create_table(
        'agent_definitions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('agent_key', sa.String(length=100), nullable=False, unique=True),
        sa.Column('display_name', sa.String(length=150), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('owner_subsystem', sa.String(length=50), nullable=False, server_default='RAIC'),
        sa.Column('is_reusable', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('required_permissions', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('current_version', sa.String(length=32), nullable=False, server_default='1.0.0'),
        sa.Column('status', sa.String(length=32), nullable=False, server_default='ACTIVE'),
        sa.Column('health_status', sa.String(length=32), nullable=False, server_default='HEALTHY'),
        sa.Column('availability', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('performance_metrics', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_agent_definitions_agent_key', 'agent_definitions', ['agent_key'])
    op.create_index('ix_agent_definitions_status', 'agent_definitions', ['status'])
    op.create_index('ix_agent_definitions_health_status', 'agent_definitions', ['health_status'])

    op.create_table(
        'agent_versions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('agent_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_definitions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('version', sa.String(length=32), nullable=False),
        sa.Column('model_version', sa.String(length=64), nullable=False, server_default='1.0'),
        sa.Column('runtime_class', sa.String(length=150), nullable=True),
        sa.Column('input_schema', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('output_schema', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('compatibility_constraints', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('status', sa.String(length=32), nullable=False, server_default='APPROVED'),
        sa.Column('is_approved', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('approved_by_snapshot', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('agent_id', 'version', name='uq_agent_version'),
    )
    op.create_index('ix_agent_versions_agent_id', 'agent_versions', ['agent_id'])

    op.create_table(
        'agent_capabilities',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('agent_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_definitions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('capability_key', sa.String(length=120), nullable=False),
        sa.Column('supported_tasks', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('supported_evidence_types', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('expected_latency_ms', sa.Integer(), nullable=False, server_default='500'),
        sa.Column('cost_tier', sa.String(length=32), nullable=False, server_default='LOW'),
        sa.Column('required_data_scopes', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('agent_id', 'capability_key', name='uq_agent_capability'),
    )
    op.create_index('ix_agent_capabilities_agent_id', 'agent_capabilities', ['agent_id'])
    op.create_index('ix_agent_capabilities_capability_key', 'agent_capabilities', ['capability_key'])

    op.create_table(
        'agent_deployments',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('agent_version_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_versions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('environment', sa.String(length=32), nullable=False, server_default='development'),
        sa.Column('deployment_identifier', sa.String(length=128), nullable=False),
        sa.Column('worker_pool', sa.String(length=64), nullable=False, server_default='default'),
        sa.Column('execution_mode', sa.String(length=32), nullable=False, server_default='ACTIVE'),
        sa.Column('status', sa.String(length=32), nullable=False, server_default='HEALTHY'),
        sa.Column('deployed_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_agent_deployments_agent_version_id', 'agent_deployments', ['agent_version_id'])

    op.create_table(
        'agent_health_records',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('agent_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_definitions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('agent_version_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_versions.id', ondelete='SET NULL'), nullable=True),
        sa.Column('health_status', sa.String(length=32), nullable=False, server_default='HEALTHY'),
        sa.Column('availability', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('success_rate', sa.Float(), nullable=False, server_default='1.0'),
        sa.Column('failure_rate', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('avg_latency_ms', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('invalid_output_rate', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('dependency_status', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('security_status', sa.String(length=32), nullable=False, server_default='CLEAN'),
        sa.Column('reported_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_agent_health_records_agent_id', 'agent_health_records', ['agent_id'])
    op.create_index('ix_agent_health_records_reported_at', 'agent_health_records', ['reported_at'])

    # 2. Swarm Infrastructure
    op.create_table(
        'swarm_definitions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('swarm_key', sa.String(length=100), nullable=False, unique=True),
        sa.Column('name', sa.String(length=150), nullable=False),
        sa.Column('category', sa.String(length=64), nullable=False),
        sa.Column('priority', sa.String(length=32), nullable=False, server_default='HIGH'),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('current_version', sa.String(length=32), nullable=False, server_default='1.0.0'),
        sa.Column('execution_mode', sa.String(length=32), nullable=False, server_default='ACTIVE'),
        sa.Column('health_status', sa.String(length=32), nullable=False, server_default='HEALTHY'),
        sa.Column('deployment_status', sa.String(length=32), nullable=False, server_default='ACTIVE'),
        sa.Column('security_evaluation_status', sa.String(length=32), nullable=False, server_default='APPROVED'),
        sa.Column('capabilities', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('compatibility_info', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('performance_metrics', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('last_health_check', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_swarm_definitions_swarm_key', 'swarm_definitions', ['swarm_key'])
    op.create_index('ix_swarm_definitions_execution_mode', 'swarm_definitions', ['execution_mode'])
    op.create_index('ix_swarm_definitions_health_status', 'swarm_definitions', ['health_status'])

    op.create_table(
        'swarm_versions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('swarm_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('swarm_definitions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('version', sa.String(length=32), nullable=False),
        sa.Column('deployment_identifier', sa.String(length=128), nullable=False),
        sa.Column('manifest_json', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('compatibility_info', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('execution_mode', sa.String(length=32), nullable=False, server_default='STANDBY'),
        sa.Column('is_approved', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('swarm_id', 'version', name='uq_swarm_version'),
    )
    op.create_index('ix_swarm_versions_swarm_id', 'swarm_versions', ['swarm_id'])

    op.create_table(
        'swarm_memberships',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('swarm_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('swarm_definitions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('agent_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_definitions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('role_in_swarm', sa.String(length=64), nullable=False, server_default='SPECIALIST'),
        sa.Column('is_required', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('priority_order', sa.Integer(), nullable=False, server_default='10'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('swarm_id', 'agent_id', name='uq_swarm_agent_member'),
    )
    op.create_index('ix_swarm_memberships_swarm_id', 'swarm_memberships', ['swarm_id'])
    op.create_index('ix_swarm_memberships_agent_id', 'swarm_memberships', ['agent_id'])

    op.create_table(
        'swarm_deployments',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('swarm_version_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('swarm_versions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('environment', sa.String(length=32), nullable=False, server_default='development'),
        sa.Column('deployment_identifier', sa.String(length=128), nullable=False),
        sa.Column('active_mode', sa.String(length=32), nullable=False, server_default='ACTIVE'),
        sa.Column('status', sa.String(length=32), nullable=False, server_default='HEALTHY'),
        sa.Column('deployed_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        'swarm_health_records',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('swarm_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('swarm_definitions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('health_status', sa.String(length=32), nullable=False, server_default='HEALTHY'),
        sa.Column('execution_mode', sa.String(length=32), nullable=False, server_default='ACTIVE'),
        sa.Column('task_completion_rate', sa.Float(), nullable=False, server_default='1.0'),
        sa.Column('failure_rate', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('avg_latency_ms', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('invalid_output_rate', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('dependency_failures', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('security_status', sa.String(length=32), nullable=False, server_default='CLEAN'),
        sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_swarm_health_records_swarm_id', 'swarm_health_records', ['swarm_id'])
    op.create_index('ix_swarm_health_records_recorded_at', 'swarm_health_records', ['recorded_at'])

    # 3. Investigation Task & Finding Infrastructure
    op.create_table(
        'investigation_plans',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('case_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('cases.id', ondelete='CASCADE'), nullable=False),
        sa.Column('correlation_id', sa.String(length=128), nullable=False),
        sa.Column('fraud_category', sa.String(length=100), nullable=True),
        sa.Column('objectives', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('structured_context', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('selected_agents', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('policy_validation_status', sa.String(length=32), nullable=False, server_default='PENDING'),
        sa.Column('policy_violations', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('status', sa.String(length=32), nullable=False, server_default='PLANNED'),
        sa.Column('created_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_investigation_plans_case_id', 'investigation_plans', ['case_id'])
    op.create_index('ix_investigation_plans_correlation_id', 'investigation_plans', ['correlation_id'])

    op.create_table(
        'investigation_tasks',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('plan_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('investigation_plans.id', ondelete='CASCADE'), nullable=True),
        sa.Column('case_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('cases.id', ondelete='CASCADE'), nullable=False),
        sa.Column('swarm_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('swarm_definitions.id', ondelete='SET NULL'), nullable=True),
        sa.Column('agent_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_definitions.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('agent_version', sa.String(length=32), nullable=False, server_default='1.0.0'),
        sa.Column('task_type', sa.String(length=100), nullable=False),
        sa.Column('idempotency_key', sa.String(length=128), nullable=False, unique=True),
        sa.Column('depends_on_task_ids', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('required_permissions', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('input_payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('status', sa.String(length=32), nullable=False, server_default='PENDING'),
        sa.Column('attempt_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('max_attempts', sa.Integer(), nullable=False, server_default='3'),
        sa.Column('timeout_seconds', sa.Integer(), nullable=False, server_default='30'),
        sa.Column('is_idempotent', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('lease_expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('dispatched_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_investigation_tasks_case_id', 'investigation_tasks', ['case_id'])
    op.create_index('ix_investigation_tasks_status', 'investigation_tasks', ['status'])
    op.create_index('ix_investigation_tasks_idempotency_key', 'investigation_tasks', ['idempotency_key'])

    op.create_table(
        'agent_executions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('task_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('investigation_tasks.id', ondelete='CASCADE'), nullable=False),
        sa.Column('agent_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_definitions.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('agent_version', sa.String(length=32), nullable=False),
        sa.Column('worker_id', sa.String(length=128), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('execution_time_ms', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_agent_executions_task_id', 'agent_executions', ['task_id'])

    op.create_table(
        'agent_findings',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('task_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('investigation_tasks.id', ondelete='CASCADE'), nullable=False),
        sa.Column('execution_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_executions.id', ondelete='SET NULL'), nullable=True),
        sa.Column('case_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('cases.id', ondelete='CASCADE'), nullable=False),
        sa.Column('agent_key', sa.String(length=100), nullable=False),
        sa.Column('agent_version', sa.String(length=32), nullable=False),
        sa.Column('finding_type', sa.String(length=48), nullable=False, server_default='ANALYTICAL_INFERENCE'),
        sa.Column('findings', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('evidence_references', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('confidence_score', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('data_provenance', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('limitations', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('errors', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('executed_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_agent_findings_case_id', 'agent_findings', ['case_id'])
    op.create_index('ix_agent_findings_task_id', 'agent_findings', ['task_id'])

    op.create_table(
        'evidence_references',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('finding_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_findings.id', ondelete='CASCADE'), nullable=False),
        sa.Column('case_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('cases.id', ondelete='CASCADE'), nullable=False),
        sa.Column('evidence_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('evidence.id', ondelete='SET NULL'), nullable=True),
        sa.Column('reference_type', sa.String(length=64), nullable=False, server_default='CASE_EVIDENCE'),
        sa.Column('external_ref', sa.String(length=255), nullable=True),
        sa.Column('hash_digest', sa.String(length=64), nullable=True),
        sa.Column('verified_status', sa.String(length=32), nullable=False, server_default='UNVERIFIED'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_evidence_references_finding_id', 'evidence_references', ['finding_id'])

    op.create_table(
        'investigation_reports',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('plan_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('investigation_plans.id', ondelete='CASCADE'), nullable=False),
        sa.Column('case_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('cases.id', ondelete='CASCADE'), nullable=False),
        sa.Column('summary', sa.Text(), nullable=False),
        sa.Column('verified_findings', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('analytical_inferences', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('unverified_intelligence', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('contradictions', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('missing_information', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('next_steps', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('human_review_status', sa.String(length=32), nullable=False, server_default='PENDING_REVIEW'),
        sa.Column('reviewed_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_investigation_reports_case_id', 'investigation_reports', ['case_id'])

    # 4. Generic Transactional Outbox
    op.create_table(
        'platform_outbox_events',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('event_type', sa.String(length=80), nullable=False),
        sa.Column('aggregate_type', sa.String(length=64), nullable=False),
        sa.Column('aggregate_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('correlation_id', sa.String(length=128), nullable=False),
        sa.Column('stream_name', sa.String(length=100), nullable=False, server_default='dr:tasks:stream'),
        sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('status', sa.String(length=32), nullable=False, server_default='PENDING'),
        sa.Column('attempt_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('available_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('locked_by', sa.String(length=128), nullable=True),
        sa.Column('lease_expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('processed_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_platform_outbox_status_available', 'platform_outbox_events', ['status', 'available_at'])
    op.create_index('ix_platform_outbox_aggregate_id', 'platform_outbox_events', ['aggregate_id'])


def downgrade():
    op.drop_table('platform_outbox_events')
    op.drop_table('investigation_reports')
    op.drop_table('evidence_references')
    op.drop_table('agent_findings')
    op.drop_table('agent_executions')
    op.drop_table('investigation_tasks')
    op.drop_table('investigation_plans')
    op.drop_table('swarm_health_records')
    op.drop_table('swarm_deployments')
    op.drop_table('swarm_memberships')
    op.drop_table('swarm_versions')
    op.drop_table('swarm_definitions')
    op.drop_table('agent_health_records')
    op.drop_table('agent_deployments')
    op.drop_table('agent_capabilities')
    op.drop_table('agent_versions')
    op.drop_table('agent_definitions')
