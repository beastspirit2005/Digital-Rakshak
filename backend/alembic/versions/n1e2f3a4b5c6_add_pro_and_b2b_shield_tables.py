"""add_pro_and_b2b_shield_tables

Revision ID: n1e2f3a4b5c6
Revises: m1d2e3f4a5b6
Create Date: 2026-12-14 02:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "n1e2f3a4b5c6"
down_revision = "m1d2e3f4a5b6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "monitored_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("target_type", sa.String(length=32), nullable=False, server_default="website"),
        sa.Column("target_value", sa.String(length=512), nullable=False),
        sa.Column("normalized_host", sa.String(length=255), nullable=True),
        sa.Column("label", sa.String(length=120), nullable=True),
        sa.Column("webhook_url", sa.String(length=512), nullable=True),
        sa.Column("webhook_secret", sa.String(length=128), nullable=True),
        sa.Column("last_safety_verdict", sa.String(length=48), nullable=True),
        sa.Column("last_privacy_score", sa.Integer(), nullable=True),
        sa.Column("last_tracker_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("check_interval_hours", sa.Integer(), nullable=False, server_default="6"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_monitored_targets_user_id", "monitored_targets", ["user_id"])
    op.create_index("ix_monitored_targets_org_id", "monitored_targets", ["org_id"])
    op.create_index("ix_monitored_targets_host", "monitored_targets", ["normalized_host"])

    op.create_table(
        "monitor_alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("monitored_targets.id", ondelete="CASCADE"), nullable=True),
        sa.Column("severity", sa.String(length=24), nullable=False, server_default="WARNING"),
        sa.Column("alert_type", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("details_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("is_acknowledged", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_monitor_alerts_user_id", "monitor_alerts", ["user_id"])
    op.create_index("ix_monitor_alerts_org_id", "monitor_alerts", ["org_id"])
    op.create_index("ix_monitor_alerts_target_id", "monitor_alerts", ["target_id"])

    op.create_table(
        "pro_companion_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_prefix", sa.String(length=24), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("label", sa.String(length=120), nullable=False, server_default="Browser Guard Extension"),
        sa.Column("is_revoked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_pro_companion_tokens_user_id", "pro_companion_tokens", ["user_id"])
    op.create_index("ix_pro_companion_tokens_prefix", "pro_companion_tokens", ["token_prefix"])

    op.create_table(
        "family_shield_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("owner_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("member_email", sa.String(length=255), nullable=False),
        sa.Column("member_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("relationship_label", sa.String(length=64), nullable=False, server_default="Family Member"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_family_shield_owner_id", "family_shield_members", ["owner_user_id"])
    op.create_index("ix_family_shield_member_email", "family_shield_members", ["member_email"])


def downgrade():
    op.drop_table("family_shield_members")
    op.drop_table("pro_companion_tokens")
    op.drop_table("monitor_alerts")
    op.drop_table("monitored_targets")
