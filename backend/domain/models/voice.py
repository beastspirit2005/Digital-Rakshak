"""
DR-VIS (Digital Rakshak Voice Intelligence System) Persistence Models
===================================================================
Part 9 entities supporting role-aware conversational sessions, turns,
narrow typed tool invocations, explicit non-voice approvals, and audit trails:
  - VoiceSession
  - ConversationTurn
  - VoiceAction
  - VoiceActionApproval
  - VoiceAuditEvent
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from infrastructure.db.session import Base


class VoiceSession(Base):
    """Authenticated user conversational session bound to server-verified role."""

    __tablename__ = "voice_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    session_code = Column(String(48), unique=True, nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role_snapshot = Column(String(48), nullable=False, index=True)
    assistant_profile = Column(String(48), nullable=False, default="SHARED_FOUNDATION")
    preferred_language = Column(String(16), nullable=False, default="en")
    status = Column(String(32), nullable=False, default="ACTIVE")  # ACTIVE | ENDED | TERMINATED_POLICY
    context_state = Column(JSONB, nullable=False, default=dict, server_default="{}")
    started_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    last_activity_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    ended_at = Column(DateTime(timezone=True), nullable=True)

    turns = relationship("ConversationTurn", back_populates="session", cascade="all, delete-orphan")
    actions = relationship("VoiceAction", back_populates="session", cascade="all, delete-orphan")


class ConversationTurn(Base):
    """Individual utterance/response turn within a VoiceSession with PII masking."""

    __tablename__ = "voice_conversation_turns"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    session_id = Column(UUID(as_uuid=True), ForeignKey("voice_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    turn_number = Column(Integer, nullable=False)
    speaker = Column(String(16), nullable=False, default="USER")  # USER | ASSISTANT | SYSTEM
    input_mode = Column(String(16), nullable=False, default="TEXT")  # TEXT | AUDIO
    detected_language = Column(String(16), nullable=False, default="en")
    raw_transcript_masked = Column(Text, nullable=False)
    sanitized_input = Column(Text, nullable=False)
    intent_name = Column(String(64), nullable=True)
    intent_confidence = Column(Float, nullable=False, default=0.0)
    prompt_injection_flagged = Column(Boolean, nullable=False, default=False)
    response_text = Column(Text, nullable=False)
    spoken_response_masked = Column(Text, nullable=False)
    tts_metadata = Column(JSONB, nullable=False, default=dict, server_default="{}")
    latency_ms = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), index=True)

    session = relationship("VoiceSession", back_populates="turns")


class VoiceAction(Base):
    """Narrow typed platform tool invocation gated by backend RBAC & explicit confirmation."""

    __tablename__ = "voice_actions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    session_id = Column(UUID(as_uuid=True), ForeignKey("voice_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    turn_id = Column(UUID(as_uuid=True), ForeignKey("voice_conversation_turns.id", ondelete="SET NULL"), nullable=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role_snapshot = Column(String(48), nullable=False)
    action_type = Column(String(64), nullable=False)
    tool_name = Column(String(64), nullable=False, index=True)
    arguments_sanitized = Column(JSONB, nullable=False, default=dict, server_default="{}")
    target_resource_type = Column(String(64), nullable=True)
    target_resource_id = Column(String(128), nullable=True)
    navigation_route = Column(String(255), nullable=True)
    requires_confirmation = Column(Boolean, nullable=False, default=False)
    status = Column(String(32), nullable=False, default="PENDING_CONFIRMATION", index=True)
    result_summary = Column(JSONB, nullable=False, default=dict, server_default="{}")
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    executed_at = Column(DateTime(timezone=True), nullable=True)

    session = relationship("VoiceSession", back_populates="actions")
    approvals = relationship("VoiceActionApproval", back_populates="action", cascade="all, delete-orphan")


class VoiceActionApproval(Base):
    """Non-voice explicit confirmation record for consequential voice actions."""

    __tablename__ = "voice_action_approvals"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    action_id = Column(UUID(as_uuid=True), ForeignKey("voice_actions.id", ondelete="CASCADE"), nullable=False, index=True)
    approver_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    approver_role = Column(String(48), nullable=False)
    decision = Column(String(24), nullable=False)  # CONFIRMED | REJECTED
    confirmation_channel = Column(String(48), nullable=False)  # UI_EXPLICIT_BUTTON | INSTITUTIONAL_WORKFLOW
    reason = Column(Text, nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    action = relationship("VoiceAction", back_populates="approvals")


class VoiceAuditEvent(Base):
    """Immutable action-level audit log for all DR-VIS turns, denials, and tool executions."""

    __tablename__ = "voice_audit_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    session_id = Column(UUID(as_uuid=True), ForeignKey("voice_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    action_id = Column(UUID(as_uuid=True), ForeignKey("voice_actions.id", ondelete="SET NULL"), nullable=True, index=True)
    actor_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    actor_role = Column(String(48), nullable=False)
    event_type = Column(String(64), nullable=False, index=True)
    outcome = Column(String(32), nullable=False)  # ALLOWED | DENIED | BLOCKED_INJECTION | PENDING_CONFIRMATION | CONFIRMED | REJECTED
    detail_json = Column(JSONB, nullable=False, default=dict, server_default="{}")
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), index=True)

    __table_args__ = (
        Index("ix_voice_audit_actor_created", "actor_user_id", "created_at"),
    )
