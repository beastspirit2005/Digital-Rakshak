"""
Guardian Incident & Incident-Event Models
==========================================
Incidents represent correlated groups of anomaly signals that constitute
a meaningful operational failure. Each incident has a tamper-evident
hash-chained event log that mirrors the evidence integrity approach used
in the fraud_response_lifecycle_events table.

Hash chain invariant:
    event_hash[n] = SHA256(event_hash[n-1] || canonical_serialize(event[n]))

This ensures the audit trail for every Guardian action is cryptographically
protected against retroactive modification, satisfying the accountability
requirement in the Guardian design specification.
"""

import uuid
import enum
import json
import hashlib
from datetime import datetime, timezone

from sqlalchemy import (
    Column, String, DateTime, Float, Text, Integer, ForeignKey, Index,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from infrastructure.db.session import Base


GENESIS_HASH = "0" * 64


# ── Enumerations ──────────────────────────────────────────────────────────────

class IncidentSeverity(str, enum.Enum):
    P0 = "P0"   # Platform-wide critical — immediate all-hands
    P1 = "P1"   # Major degradation — escalate within 10 minutes
    P2 = "P2"   # Partial degradation — escalate within 1 hour
    P3 = "P3"   # Minor issue — escalate within 24 hours
    P4 = "P4"   # Informational — log and monitor


class IncidentStatus(str, enum.Enum):
    DETECTED        = "DETECTED"        # Signal received, not yet triaged
    TRIAGING        = "TRIAGING"        # Engines are diagnosing root cause
    RECOVERING      = "RECOVERING"      # Recovery plan is executing
    VERIFYING       = "VERIFYING"       # Post-action verification in progress
    RESOLVED        = "RESOLVED"        # Independently verified as recovered
    ESCALATED       = "ESCALATED"       # Requires human intervention
    CLOSED          = "CLOSED"          # Formally closed by admin
    FALSE_POSITIVE  = "FALSE_POSITIVE"  # Confirmed not an actual incident


class IncidentEventType(str, enum.Enum):
    SIGNAL          = "SIGNAL"      # Raw telemetry anomaly detected
    INCIDENT_OPEN   = "INCIDENT_OPEN"
    DIAGNOSIS       = "DIAGNOSIS"   # Engine diagnosis result
    PROPOSAL        = "PROPOSAL"    # Recovery action proposed
    APPROVAL        = "APPROVAL"    # Human approval recorded
    REJECTION       = "REJECTION"   # Human rejection recorded
    ACTION          = "ACTION"      # Recovery action executed
    VERIFY_PASS     = "VERIFY_PASS"
    VERIFY_FAIL     = "VERIFY_FAIL"
    ESCALATION      = "ESCALATION"  # Escalated to human
    RESOLVED        = "RESOLVED"
    NOTE            = "NOTE"        # Admin note added


# ── Models ────────────────────────────────────────────────────────────────────

class GuardianIncident(Base):
    """
    A correlated group of anomaly signals that represent a meaningful
    operational failure on the Digital Rakshak platform.

    Status transitions (enforced by coordinator):
        DETECTED → TRIAGING → RECOVERING → VERIFYING → RESOLVED → CLOSED
        Any state → ESCALATED (when autonomy limit reached or human required)
        Any state → FALSE_POSITIVE (when admin overrides)
    """

    __tablename__ = "guardian_incidents"

    id              = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    incident_number = Column(Integer, nullable=False, unique=True)   # Filled by DB sequence via migration

    title           = Column(String(255), nullable=False)
    description     = Column(Text, nullable=True)

    # Severity and lifecycle state
    severity        = Column(String(5), nullable=False, default=IncidentSeverity.P3.value)
    status          = Column(String(20), nullable=False, default=IncidentStatus.DETECTED.value)

    # Originating engine and affected scope
    source_engine          = Column(String(100), nullable=True)
    affected_subsystems    = Column(JSONB, nullable=False, default=list,  server_default="[]")
    affected_workflows     = Column(JSONB, nullable=False, default=list,  server_default="[]")

    # Intelligence
    root_cause_hypothesis  = Column(Text, nullable=True)
    correlation_group      = Column(UUID(as_uuid=True), nullable=True, index=True)
    confidence_score       = Column(Float, nullable=False, default=0.0)
    initial_telemetry      = Column(JSONB, nullable=False, default=dict, server_default="{}")

    # Timestamps
    detected_at   = Column(DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))
    resolved_at   = Column(DateTime(timezone=True), nullable=True)
    escalated_at  = Column(DateTime(timezone=True), nullable=True)
    created_at    = Column(DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))
    updated_at    = Column(DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    # Relationships
    events               = relationship("GuardianIncidentEvent", back_populates="incident",
                                        cascade="all, delete-orphan",
                                        order_by="GuardianIncidentEvent.created_at")
    recovery_plans       = relationship("GuardianRecoveryPlan",  back_populates="incident",
                                        cascade="all, delete-orphan")
    notifications        = relationship("GuardianNotification",  back_populates="incident",
                                        cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_guardian_incidents_severity_status", "severity", "status"),
        Index("ix_guardian_incidents_detected_at",     "detected_at"),
        Index("ix_guardian_incidents_source_engine",   "source_engine"),
        Index("ix_guardian_incidents_status",          "status"),
    )

    def __repr__(self) -> str:
        return (
            f"<GuardianIncident #{self.incident_number} "
            f"severity={self.severity} status={self.status}>"
        )


class GuardianIncidentEvent(Base):
    """
    Tamper-evident, hash-chained audit log for every significant event
    within an incident's lifecycle.

    The chain is structurally equivalent to fraud_response_lifecycle_events:
        event_hash[n] = SHA256(previous_hash || canonical_json(this_event))

    The GENESIS_HASH (64 zeros) seeds the chain on the first event of each incident.
    """

    __tablename__ = "guardian_incident_events"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    incident_id = Column(UUID(as_uuid=True), ForeignKey("guardian_incidents.id", ondelete="CASCADE"),
                         nullable=False, index=True)

    event_type  = Column(String(50), nullable=False)
    engine_name = Column(String(100), nullable=True)
    actor       = Column(String(255), nullable=True)   # engine name or admin user email
    payload     = Column(JSONB, nullable=False, default=dict, server_default="{}")

    # Cryptographic chain fields
    previous_hash = Column(String(64), nullable=False, default=GENESIS_HASH)
    event_hash    = Column(String(64), nullable=False)

    created_at  = Column(DateTime(timezone=True), nullable=False,
                         default=lambda: datetime.now(timezone.utc))

    # Relationships
    incident = relationship("GuardianIncident", back_populates="events")

    __table_args__ = (
        Index("ix_guardian_incident_events_incident_time", "incident_id", "created_at"),
    )

    @staticmethod
    def compute_hash(previous_hash: str, event_type: str, engine_name: str,
                     actor: str, timestamp_iso: str, payload: dict) -> str:
        """
        Deterministic SHA-256 hash linking this event to the chain.
        Keys are sorted and whitespace is stripped to ensure bit-level reproducibility.
        """
        canonical = json.dumps(
            {
                "actor":         actor or "",
                "engine_name":   engine_name or "",
                "event_type":    event_type,
                "payload":       payload,
                "previous_hash": previous_hash,
                "timestamp":     timestamp_iso,
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        raw = f"{previous_hash}|{canonical}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def __repr__(self) -> str:
        return (
            f"<GuardianIncidentEvent type={self.event_type!r} "
            f"engine={self.engine_name!r}>"
        )
