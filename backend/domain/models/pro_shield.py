"""
Digital Rakshak Pro & B2B Shield Persistence Models
===================================================
Supports:
  - `MonitoredTarget`: B2C user-owned or B2B organization-owned websites, brand domains,
    or personal handles watched continuously for safety/tracking regressions.
  - `MonitorAlert`: Advance warnings emitted when a watched domain turns unsafe, adds
    invasive trackers, fails TLS/redirects, or triggers brand/identity matches.
  - `ProCompanionToken`: Revocable SHA-256-hashed read-only tokens pairing the Chrome/Edge
    Browser Guard extension without exposing the user's primary login JWT.
  - `FamilyShieldMember`: Up to 4 linked family members under `b2c_pro_249` / `b2c_pro_annual`.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID

from infrastructure.db.session import Base


class MonitoredTarget(Base):
    __tablename__ = "monitored_targets"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    org_id = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)

    target_type = Column(String(32), nullable=False, default="website")  # website | brand_domain | upi | phone | email
    target_value = Column(String(512), nullable=False)
    normalized_host = Column(String(255), nullable=True, index=True)
    label = Column(String(120), nullable=True)

    # Optional signed webhook delivery for B2B tenants
    webhook_url = Column(String(512), nullable=True)
    webhook_secret = Column(String(128), nullable=True)

    # Latest observed snapshot
    last_safety_verdict = Column(String(48), nullable=True)
    last_privacy_score = Column(Integer, nullable=True)
    last_tracker_count = Column(Integer, nullable=False, default=0, server_default="0")
    last_checked_at = Column(DateTime(timezone=True), nullable=True)
    check_interval_hours = Column(Integer, nullable=False, default=6, server_default="6")

    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class MonitorAlert(Base):
    __tablename__ = "monitor_alerts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    org_id = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    target_id = Column(UUID(as_uuid=True), ForeignKey("monitored_targets.id", ondelete="CASCADE"), nullable=True, index=True)

    severity = Column(String(24), nullable=False, default="WARNING")  # INFO | WARNING | CRITICAL
    alert_type = Column(String(64), nullable=False)  # NEW_TRACKERS_DETECTED | SITE_BECAME_UNSAFE | SSL_OR_REDIRECT_CHANGE | LOOKALIKE_DETECTED | IDENTITY_EXPOSURE
    title = Column(String(255), nullable=False)
    summary = Column(Text, nullable=False)
    details_json = Column(JSONB, nullable=False, default=dict, server_default="{}")
    is_acknowledged = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class ProCompanionToken(Base):
    __tablename__ = "pro_companion_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_prefix = Column(String(24), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    label = Column(String(120), nullable=False, default="Browser Guard Extension")
    is_revoked = Column(Boolean, nullable=False, default=False, server_default="false")
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    @staticmethod
    def hash_token(plaintext: str) -> str:
        return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()

    @classmethod
    def generate_token(cls) -> tuple[str, str, str]:
        raw = f"dr_shield_{secrets.token_urlsafe(32)}"
        return raw, raw[:18], cls.hash_token(raw)


class FamilyShieldMember(Base):
    __tablename__ = "family_shield_members"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    owner_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    member_email = Column(String(255), nullable=False, index=True)
    member_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    relationship_label = Column(String(64), nullable=False, default="Family Member")
    status = Column(String(24), nullable=False, default="active")  # active | removed
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
