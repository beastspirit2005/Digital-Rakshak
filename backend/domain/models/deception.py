"""
DR-DAE (Defensive Deception & Adversary Engagement Engine) Persistence Models
===========================================================================
Part 9 entities strictly isolated from production Cases, Evidence Vault, and Users:
  - DeceptionEnvironment
  - DeceptionResource
  - DeceptionInteraction (immutable tamper-chained telemetry)
  - DeceptionIncident
  - ThreatIndicator
Zero foreign keys into production Case, Evidence, or User tables.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from infrastructure.db.session import Base


class DeceptionEnvironment(Base):
    """Isolated decoy deployment boundary (synthetic data only, deny-by-default egress)."""

    __tablename__ = "deception_environments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    env_key = Column(String(64), unique=True, nullable=False, index=True)
    name = Column(String(150), nullable=False)
    status = Column(String(24), nullable=False, default="ACTIVE")  # ACTIVE | CONTAINED | RESETTING | DISABLED
    boundary_mode = Column(String(48), nullable=False, default="ISOLATED_SYNTHETIC")
    outbound_network_policy = Column(String(32), nullable=False, default="DENY_BY_DEFAULT")
    synthetic_seed = Column(String(128), nullable=False)
    max_requests_per_minute = Column(Integer, nullable=False, default=30)
    last_reset_at = Column(DateTime(timezone=True), nullable=True)
    config_metadata = Column(JSONB, nullable=False, default=dict, server_default="{}")
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    resources = relationship("DeceptionResource", back_populates="environment", cascade="all, delete-orphan")


class DeceptionResource(Base):
    """Controlled decoy authentication endpoints, synthetic case placeholders, or canary artefacts."""

    __tablename__ = "deception_resources"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    environment_id = Column(
        UUID(as_uuid=True), ForeignKey("deception_environments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    resource_key = Column(String(100), unique=True, nullable=False, index=True)
    resource_type = Column(String(48), nullable=False)  # DECOY_AUTH_SERVICE | DECOY_API_ENDPOINT | SYNTHETIC_CASE_RECORD | CANARY_DOCUMENT | NON_PROD_CREDENTIAL
    route_or_identifier = Column(String(255), nullable=False, index=True)
    canary_token_hash = Column(String(64), unique=True, nullable=False, index=True)
    canary_token_prefix = Column(String(24), nullable=False)
    synthetic_payload = Column(JSONB, nullable=False, default=dict, server_default="{}")
    is_active = Column(Boolean, nullable=False, default=True)
    hit_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    environment = relationship("DeceptionEnvironment", back_populates="resources")


class DeceptionInteraction(Base):
    """Append-only hashed interaction telemetry from decoy probes (never executes untrusted payloads)."""

    __tablename__ = "deception_interactions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    environment_id = Column(
        UUID(as_uuid=True), ForeignKey("deception_environments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    resource_id = Column(UUID(as_uuid=True), ForeignKey("deception_resources.id", ondelete="SET NULL"), nullable=True)
    session_identifier = Column(String(128), nullable=False, index=True)
    sequence_number = Column(Integer, nullable=False, default=1)
    source_ip_hash = Column(String(64), nullable=True)
    network_indicator = Column(String(128), nullable=True)
    user_agent = Column(String(255), nullable=True)
    http_method = Column(String(16), nullable=False)
    endpoint_path = Column(String(255), nullable=False)
    attempted_resource = Column(String(255), nullable=False)
    payload_sha256 = Column(String(64), nullable=False)
    sanitized_payload_excerpt = Column(Text, nullable=True)
    request_metadata = Column(JSONB, nullable=False, default=dict, server_default="{}")
    canary_triggered = Column(Boolean, nullable=False, default=False)
    previous_hash = Column(String(64), nullable=False)
    event_hash = Column(String(64), nullable=False, index=True)
    observed_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), index=True)


class DeceptionIncident(Base):
    """Structured defensive security incident attributed from decoy telemetry."""

    __tablename__ = "deception_incidents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    incident_code = Column(String(48), unique=True, nullable=False, index=True)
    environment_id = Column(
        UUID(as_uuid=True), ForeignKey("deception_environments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    primary_interaction_id = Column(
        UUID(as_uuid=True), ForeignKey("deception_interactions.id", ondelete="SET NULL"), nullable=True
    )
    threat_category = Column(String(64), nullable=False)
    severity = Column(String(16), nullable=False, default="MEDIUM")
    status = Column(String(32), nullable=False, default="DETECTED")
    attacker_session_id = Column(String(128), nullable=False, index=True)
    behavior_tags = Column(JSONB, nullable=False, default=list, server_default="[]")
    defensive_actions_taken = Column(JSONB, nullable=False, default=list, server_default="[]")
    analysis_summary = Column(Text, nullable=False)
    confidence_score = Column(Float, nullable=False, default=0.8)
    guardian_notified = Column(Boolean, nullable=False, default=False)
    detected_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    indicators = relationship("ThreatIndicator", back_populates="incident", cascade="all, delete-orphan")


class ThreatIndicator(Base):
    """Validated observable IOCs harvested exclusively from decoy interactions."""

    __tablename__ = "threat_indicators"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    incident_id = Column(
        UUID(as_uuid=True), ForeignKey("deception_incidents.id", ondelete="CASCADE"), nullable=True, index=True
    )
    indicator_type = Column(String(48), nullable=False)
    indicator_value = Column(String(512), nullable=False, index=True)
    classification = Column(String(48), nullable=False, default="CONFIRMED_HOSTILE_DECOY_HIT")
    confidence_score = Column(Float, nullable=False, default=0.85)
    hit_count = Column(Integer, nullable=False, default=1)
    is_active_block = Column(Boolean, nullable=False, default=True)
    metadata_json = Column(JSONB, nullable=False, default=dict, server_default="{}")
    first_seen_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    last_seen_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    incident = relationship("DeceptionIncident", back_populates="indicators")

    __table_args__ = (
        Index("ix_threat_indicators_type_val", "indicator_type", "indicator_value"),
    )
