import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from guardian_app.db.session import Base


class RiskLevel(str, enum.Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class PlanStatus(str, enum.Enum):
    PROPOSED = "PROPOSED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    ROLLED_BACK = "ROLLED_BACK"
    SUPERSEDED = "SUPERSEDED"


class ExecutionStatus(str, enum.Enum):
    PENDING = "PENDING"
    EXECUTING = "EXECUTING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    ROLLED_BACK = "ROLLED_BACK"


class GuardianRecoveryPlan(Base):
    """
    Recovery plan proposed by an engine.
    Admin actor identities are stored as immutable snapshots (no cross-DB FK).
    """

    __tablename__ = "guardian_recovery_plans"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    incident_id = Column(
        UUID(as_uuid=True),
        ForeignKey("guardian_incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    proposed_by_engine = Column(String(100), nullable=False)
    action_type = Column(String(100), nullable=False)
    action_parameters = Column(JSONB, nullable=False, default=dict, server_default="{}")
    action_description = Column(Text, nullable=True)

    risk_level = Column(String(10), nullable=False, default=RiskLevel.LOW.value)
    requires_approval = Column(Boolean, nullable=False, default=False)

    # Immutable actor identity snapshots (zero FK to DigitalRakshak users table)
    approved_by_id = Column(UUID(as_uuid=True), nullable=True)
    approved_by_email = Column(String(255), nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    rejected_by_id = Column(UUID(as_uuid=True), nullable=True)
    rejected_by_email = Column(String(255), nullable=True)
    rejected_at = Column(DateTime(timezone=True), nullable=True)
    rejection_reason = Column(Text, nullable=True)

    status = Column(String(20), nullable=False, default=PlanStatus.PROPOSED.value)

    blast_radius_assessment = Column(JSONB, nullable=False, default=dict, server_default="{}")
    rollback_procedure = Column(JSONB, nullable=False, default=dict, server_default="{}")
    max_retries = Column(Integer, nullable=False, default=3)
    cooldown_seconds = Column(Integer, nullable=False, default=900)

    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    incident = relationship("GuardianIncident", back_populates="recovery_plans")
    execution_records = relationship(
        "GuardianExecutionRecord",
        back_populates="plan",
        cascade="all, delete-orphan",
        order_by="GuardianExecutionRecord.started_at",
    )

    __table_args__ = (
        Index("ix_guardian_recovery_plans_incident", "incident_id"),
        Index("ix_guardian_recovery_plans_status", "status"),
    )


class GuardianExecutionRecord(Base):
    __tablename__ = "guardian_execution_records"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    plan_id = Column(
        UUID(as_uuid=True),
        ForeignKey("guardian_recovery_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    incident_id = Column(
        UUID(as_uuid=True),
        ForeignKey("guardian_incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    engine_name = Column(String(100), nullable=False)
    action_type = Column(String(100), nullable=False)
    parameters = Column(JSONB, nullable=False, default=dict, server_default="{}")
    result = Column(JSONB, nullable=False, default=dict, server_default="{}")
    status = Column(String(20), nullable=False, default=ExecutionStatus.PENDING.value)
    attempt_number = Column(Integer, nullable=False, default=1)
    error_message = Column(Text, nullable=True)

    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)

    plan = relationship("GuardianRecoveryPlan", back_populates="execution_records")
    verification_records = relationship(
        "GuardianVerificationRecord",
        back_populates="execution",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_guardian_execution_plan", "plan_id"),
        Index("ix_guardian_execution_status", "status"),
    )


class GuardianVerificationRecord(Base):
    __tablename__ = "guardian_verification_records"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    execution_id = Column(
        UUID(as_uuid=True),
        ForeignKey("guardian_execution_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    incident_id = Column(
        UUID(as_uuid=True),
        ForeignKey("guardian_incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    verification_type = Column(String(50), nullable=False)
    engine_name = Column(String(100), nullable=False)
    target_subsystem = Column(String(100), nullable=False)
    expected_state = Column(JSONB, nullable=False, default=dict, server_default="{}")
    actual_state = Column(JSONB, nullable=False, default=dict, server_default="{}")
    passed = Column(Boolean, nullable=False, default=False)
    confidence_score = Column(Float, nullable=False, default=0.0)
    failure_reason = Column(Text, nullable=True)
    verified_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    execution = relationship("GuardianExecutionRecord", back_populates="verification_records")

    __table_args__ = (
        Index("ix_guardian_verification_execution", "execution_id"),
        Index("ix_guardian_verification_subsystem", "target_subsystem"),
    )
