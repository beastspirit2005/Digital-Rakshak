"""add_voice_intelligence_tables

Revision ID: l1c2d3e4f5a6
Revises: k1b2c3d4e5f6
Create Date: 2026-12-11 14:15:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "l1c2d3e4f5a6"
down_revision = "k1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "voice_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("session_code", sa.String(length=48), nullable=False, unique=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role_snapshot", sa.String(length=48), nullable=False),
        sa.Column("assistant_profile", sa.String(length=48), nullable=False, server_default="SHARED_FOUNDATION"),
        sa.Column("preferred_language", sa.String(length=16), nullable=False, server_default="en"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="ACTIVE"),
        sa.Column("context_state", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_voice_sessions_code", "voice_sessions", ["session_code"])
    op.create_index("ix_voice_sessions_user_id", "voice_sessions", ["user_id"])
    op.create_index("ix_voice_sessions_role", "voice_sessions", ["role_snapshot"])

    op.create_table(
        "voice_conversation_turns",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("voice_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("turn_number", sa.Integer(), nullable=False),
        sa.Column("speaker", sa.String(length=16), nullable=False, server_default="USER"),
        sa.Column("input_mode", sa.String(length=16), nullable=False, server_default="TEXT"),
        sa.Column("detected_language", sa.String(length=16), nullable=False, server_default="en"),
        sa.Column("raw_transcript_masked", sa.Text(), nullable=False),
        sa.Column("sanitized_input", sa.Text(), nullable=False),
        sa.Column("intent_name", sa.String(length=64), nullable=True),
        sa.Column("intent_confidence", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("prompt_injection_flagged", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("response_text", sa.Text(), nullable=False),
        sa.Column("spoken_response_masked", sa.Text(), nullable=False),
        sa.Column("tts_metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_voice_turns_session_id", "voice_conversation_turns", ["session_id"])
    op.create_index("ix_voice_turns_created_at", "voice_conversation_turns", ["created_at"])

    op.create_table(
        "voice_actions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("voice_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("turn_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("voice_conversation_turns.id", ondelete="SET NULL"), nullable=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role_snapshot", sa.String(length=48), nullable=False),
        sa.Column("action_type", sa.String(length=64), nullable=False),
        sa.Column("tool_name", sa.String(length=64), nullable=False),
        sa.Column("arguments_sanitized", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("target_resource_type", sa.String(length=64), nullable=True),
        sa.Column("target_resource_id", sa.String(length=128), nullable=True),
        sa.Column("navigation_route", sa.String(length=255), nullable=True),
        sa.Column("requires_confirmation", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="PENDING_CONFIRMATION"),
        sa.Column("result_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_voice_actions_session_id", "voice_actions", ["session_id"])
    op.create_index("ix_voice_actions_user_id", "voice_actions", ["user_id"])
    op.create_index("ix_voice_actions_tool_name", "voice_actions", ["tool_name"])
    op.create_index("ix_voice_actions_status", "voice_actions", ["status"])

    op.create_table(
        "voice_action_approvals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("action_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("voice_actions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("approver_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("approver_role", sa.String(length=48), nullable=False),
        sa.Column("decision", sa.String(length=24), nullable=False),
        sa.Column("confirmation_channel", sa.String(length=48), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_voice_action_approvals_action_id", "voice_action_approvals", ["action_id"])

    op.create_table(
        "voice_audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("voice_sessions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("voice_actions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("actor_role", sa.String(length=48), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("detail_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_voice_audit_session_id", "voice_audit_events", ["session_id"])
    op.create_index("ix_voice_audit_action_id", "voice_audit_events", ["action_id"])
    op.create_index("ix_voice_audit_actor_created", "voice_audit_events", ["actor_user_id", "created_at"])


def downgrade():
    op.drop_index("ix_voice_audit_actor_created", table_name="voice_audit_events")
    op.drop_index("ix_voice_audit_action_id", table_name="voice_audit_events")
    op.drop_index("ix_voice_audit_session_id", table_name="voice_audit_events")
    op.drop_table("voice_audit_events")

    op.drop_index("ix_voice_action_approvals_action_id", table_name="voice_action_approvals")
    op.drop_table("voice_action_approvals")

    op.drop_index("ix_voice_actions_status", table_name="voice_actions")
    op.drop_index("ix_voice_actions_tool_name", table_name="voice_actions")
    op.drop_index("ix_voice_actions_user_id", table_name="voice_actions")
    op.drop_index("ix_voice_actions_session_id", table_name="voice_actions")
    op.drop_table("voice_actions")

    op.drop_index("ix_voice_turns_created_at", table_name="voice_conversation_turns")
    op.drop_index("ix_voice_turns_session_id", table_name="voice_conversation_turns")
    op.drop_table("voice_conversation_turns")

    op.drop_index("ix_voice_sessions_role", table_name="voice_sessions")
    op.drop_index("ix_voice_sessions_user_id", table_name="voice_sessions")
    op.drop_index("ix_voice_sessions_code", table_name="voice_sessions")
    op.drop_table("voice_sessions")
