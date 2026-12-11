"""add_deception_engine_tables

Revision ID: k1b2c3d4e5f6
Revises: j1a2b3c4d5e6
Create Date: 2026-12-11 13:15:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "k1b2c3d4e5f6"
down_revision = "j1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "deception_environments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("env_key", sa.String(length=64), nullable=False, unique=True),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="ACTIVE"),
        sa.Column("boundary_mode", sa.String(length=48), nullable=False, server_default="ISOLATED_SYNTHETIC"),
        sa.Column("outbound_network_policy", sa.String(length=32), nullable=False, server_default="DENY_BY_DEFAULT"),
        sa.Column("synthetic_seed", sa.String(length=128), nullable=False),
        sa.Column("max_requests_per_minute", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("last_reset_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("config_metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_deception_environments_env_key", "deception_environments", ["env_key"])

    op.create_table(
        "deception_resources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("environment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("deception_environments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("resource_key", sa.String(length=100), nullable=False, unique=True),
        sa.Column("resource_type", sa.String(length=48), nullable=False),
        sa.Column("route_or_identifier", sa.String(length=255), nullable=False),
        sa.Column("canary_token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("canary_token_prefix", sa.String(length=24), nullable=False),
        sa.Column("synthetic_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_deception_resources_environment_id", "deception_resources", ["environment_id"])
    op.create_index("ix_deception_resources_resource_key", "deception_resources", ["resource_key"])
    op.create_index("ix_deception_resources_route_or_id", "deception_resources", ["route_or_identifier"])
    op.create_index("ix_deception_resources_canary_hash", "deception_resources", ["canary_token_hash"])

    op.create_table(
        "deception_interactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("environment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("deception_environments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("deception_resources.id", ondelete="SET NULL"), nullable=True),
        sa.Column("session_identifier", sa.String(length=128), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("source_ip_hash", sa.String(length=64), nullable=True),
        sa.Column("network_indicator", sa.String(length=128), nullable=True),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("http_method", sa.String(length=16), nullable=False),
        sa.Column("endpoint_path", sa.String(length=255), nullable=False),
        sa.Column("attempted_resource", sa.String(length=255), nullable=False),
        sa.Column("payload_sha256", sa.String(length=64), nullable=False),
        sa.Column("sanitized_payload_excerpt", sa.Text(), nullable=True),
        sa.Column("request_metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("canary_triggered", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("previous_hash", sa.String(length=64), nullable=False),
        sa.Column("event_hash", sa.String(length=64), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_deception_interactions_env_id", "deception_interactions", ["environment_id"])
    op.create_index("ix_deception_interactions_session", "deception_interactions", ["session_identifier"])
    op.create_index("ix_deception_interactions_event_hash", "deception_interactions", ["event_hash"])
    op.create_index("ix_deception_interactions_observed_at", "deception_interactions", ["observed_at"])

    op.create_table(
        "deception_incidents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("incident_code", sa.String(length=48), nullable=False, unique=True),
        sa.Column("environment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("deception_environments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("primary_interaction_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("deception_interactions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("threat_category", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False, server_default="MEDIUM"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="DETECTED"),
        sa.Column("attacker_session_id", sa.String(length=128), nullable=False),
        sa.Column("behavior_tags", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("defensive_actions_taken", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("analysis_summary", sa.Text(), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False, server_default="0.8"),
        sa.Column("guardian_notified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_deception_incidents_code", "deception_incidents", ["incident_code"])
    op.create_index("ix_deception_incidents_session", "deception_incidents", ["attacker_session_id"])

    op.create_table(
        "threat_indicators",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("incident_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("deception_incidents.id", ondelete="CASCADE"), nullable=True),
        sa.Column("indicator_type", sa.String(length=48), nullable=False),
        sa.Column("indicator_value", sa.String(length=512), nullable=False),
        sa.Column("classification", sa.String(length=48), nullable=False, server_default="CONFIRMED_HOSTILE_DECOY_HIT"),
        sa.Column("confidence_score", sa.Float(), nullable=False, server_default="0.85"),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_active_block", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_threat_indicators_incident_id", "threat_indicators", ["incident_id"])
    op.create_index("ix_threat_indicators_value", "threat_indicators", ["indicator_value"])
    op.create_index("ix_threat_indicators_type_val", "threat_indicators", ["indicator_type", "indicator_value"])


def downgrade():
    op.drop_index("ix_threat_indicators_type_val", table_name="threat_indicators")
    op.drop_index("ix_threat_indicators_value", table_name="threat_indicators")
    op.drop_index("ix_threat_indicators_incident_id", table_name="threat_indicators")
    op.drop_table("threat_indicators")
    op.drop_index("ix_deception_incidents_session", table_name="deception_incidents")
    op.drop_index("ix_deception_incidents_code", table_name="deception_incidents")
    op.drop_table("deception_incidents")
    op.drop_index("ix_deception_interactions_observed_at", table_name="deception_interactions")
    op.drop_index("ix_deception_interactions_event_hash", table_name="deception_interactions")
    op.drop_index("ix_deception_interactions_session", table_name="deception_interactions")
    op.drop_index("ix_deception_interactions_env_id", table_name="deception_interactions")
    op.drop_table("deception_interactions")
    op.drop_index("ix_deception_resources_canary_hash", table_name="deception_resources")
    op.drop_index("ix_deception_resources_route_or_id", table_name="deception_resources")
    op.drop_index("ix_deception_resources_resource_key", table_name="deception_resources")
    op.drop_index("ix_deception_resources_environment_id", table_name="deception_resources")
    op.drop_table("deception_resources")
    op.drop_index("ix_deception_environments_env_key", table_name="deception_environments")
    op.drop_table("deception_environments")
