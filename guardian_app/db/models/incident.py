import enum
import hashlib
import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from guardian_app.db.session import Base

GENESIS_HASH = "0" * 64


class IncidentSeverity(str, enum.Enum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"


class IncidentStatus(str, enum.Enum):
    DETECTED = "DETECTED"
    TRIAGING = "TRIAGING"
    RECOVERING = "RECOVERING"
    VERIFYING = "VERIFYING"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"
    CLOSED = "CLOSED"
    FALSE_POSITIVE = "FALSE_POSITIVE"


class IncidentEventType(str, enum.Enum):
    SIGNAL = "SIGNAL"
    INCIDENT_OPEN = "INCIDENT_OPEN"
    DIAGNOSIS = "DIAGNOSIS"
    PROPOSAL = "PROPOSAL"
    APPROVAL = "APPROVAL"
    REJECTION = "REJECTION"
    ACTION = "ACTION"
    VERIFY_PASS = "VERIFY_PASS"
    VERIFY_FAIL = "VERIFY_FAIL"
    ESCALATION = "ESCALATION"
    RESOLVED = "RESOLVED"
    NOTE = "NOTE"


class GuardianIncident(Base):
    __tablename__ = "guardian_incidents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    incident_number = Column(Integer, nullable=False, unique=True)

    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)

    severity = Column(String(5), nullable=False, default=IncidentSeverity.P3.value)
    status = Column(String(20), nullable=False, default=IncidentStatus.DETECTED.value)

    source_engine = Column(String(100), nullable=True)
    affected_subsystems = Column(JSONB, nullable=False, default=list, server_default="[]")
    affected_workflows = Column(JSONB, nullable=False, default=list, server_default="[]")

    root_cause_hypothesis = Column(Text, nullable=True)
    correlation_group = Column(UUID(as_uuid=True), nullable=True, index=True)
    confidence_score = Column(Float, nullable=False, default=0.0)
    initial_telemetry = Column(JSONB, nullable=False, default=dict, server_default="{}")

    detected_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    escalated_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    events = relationship(
        "GuardianIncidentEvent",
        back_populates="incident",
        cascade="all, delete-orphan",
        order_by="GuardianIncidentEvent.created_at",
    )
    recovery_plans = relationship(
        "GuardianRecoveryPlan",
        back_populates="incident",
        cascade="all, delete-orphan",
    )
    notifications = relationship(
        "GuardianNotification",
        back_populates="incident",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_guardian_incidents_severity_status", "severity", "status"),
        Index("ix_guardian_incidents_detected_at", "detected_at"),
        Index("ix_guardian_incidents_source_engine", "source_engine"),
        Index("ix_guardian_incidents_status", "status"),
    )


class GuardianIncidentEvent(Base):
    __tablename__ = "guardian_incident_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    incident_id = Column(
        UUID(as_uuid=True),
        ForeignKey("guardian_incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    event_type = Column(String(50), nullable=False)
    engine_name = Column(String(100), nullable=True)
    actor = Column(String(255), nullable=True)
    payload = Column(JSONB, nullable=False, default=dict, server_default="{}")

    previous_hash = Column(String(64), nullable=False, default=GENESIS_HASH)
    event_hash = Column(String(64), nullable=False)

    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    incident = relationship("GuardianIncident", back_populates="events")

    __table_args__ = (
        Index("ix_guardian_incident_events_incident_time", "incident_id", "created_at"),
    )

    @staticmethod
    def compute_hash(
        previous_hash: str,
        event_type: str,
        engine_name: str,
        actor: str,
        timestamp_iso: str,
        payload: dict,
    ) -> str:
        canonical = json.dumps(
            {
                "actor": actor or "",
                "engine_name": engine_name or "",
                "event_type": event_type,
                "payload": payload,
                "previous_hash": previous_hash,
                "timestamp": timestamp_iso,
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        raw = f"{previous_hash}|{canonical}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()
