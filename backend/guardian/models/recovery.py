"""
Guardian Recovery Plan, Execution Record & Verification Record Models
======================================================================
Recovery plans are proposed by engines and approved (or rejected) by humans
before execution. Every execution is independently verified before an incident
can transition to RESOLVED.

The three-table chain enforces the COORDINATE → ACT → VERIFY sequence:
    GuardianRecoveryPlan → GuardianExecutionRecord → GuardianVerificationRecord

Non-bypass invariants (enforced by policy.py, also documented here):
    - Financial actions always require_approval = True, regardless of risk_level.
    - Evidence-modifying actions are categorically forbidden (not representable).
    - requires_approval = True blocks execution until a human admin approves.
    - max_retries and cooldown_seconds are hard-coded upper bounds, not bypassed
      by any engine logic.
"""

import uuid
import enum
from datetime import datetime, timezone

from sqlalchemy import (
    Column, String, DateTime, Float, Text, Integer,
    Boolean, ForeignKey, Index,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from infrastructure.db.session import Base


# ── Enumerations ──────────────────────────────────────────────────────────────

class RiskLevel(str, enum.Enum):
    LOW      = "LOW"
    MEDIUM   = "MEDIUM"
    HIGH     = "HIGH"
    CRITICAL = "CRITICAL"


class PlanStatus(str, enum.Enum):
    PROPOSED         = "PROPOSED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED         = "APPROVED"
    REJECTED         = "REJECTED"
    EXECUTING        = "EXECUTING"
    COMPLETED        = "COMPLETED"
    FAILED           = "FAILED"
    ROLLED_BACK      = "ROLLED_BACK"
    SUPERSEDED       = "SUPERSEDED"   # A newer plan replaced this one


class ExecutionStatus(str, enum.Enum):
    PENDING    = "PENDING"
    EXECUTING  = "EXECUTING"
    SUCCEEDED  = "SUCCEEDED"
    FAILED     = "FAILED"
    ROLLED_BACK = "ROLLED_BACK"


# ── Models ────────────────────────────────────────────────────────────────────

class GuardianRecoveryPlan(Base):
    """
    A specific, bounded recovery action proposed by a Guardian engine for
    a given incident. Plans are immutable once APPROVED or REJECTED.

    Approval gate:
        requires_approval=True  → plan waits in PENDING_APPROVAL until a human
                                   admin calls POST /guardian/recovery/{id}/approve
        requires_approval=False → plan can be auto-executed at L2+ autonomy level
    """

    __tablename__ = "guardian_recovery_plans"

    id                     = Column(UUID(as_uuid=True), primary_key=True,
                                    default=uuid.uuid4, nullable=False)
    incident_id            = Column(UUID(as_uuid=True),
                                    ForeignKey("guardian_incidents.id", ondelete="CASCADE"),
                                    nullable=False, index=True)
    proposed_by_engine     = Column(String(100), nullable=False)
    action_type            = Column(String(100), nullable=False)
    action_parameters      = Column(JSONB, nullable=False, default=dict, server_default="{}")
    action_description     = Column(Text, nullable=True)

    # Risk and approval
    risk_level             = Column(String(10), nullable=False, default=RiskLevel.LOW.value)
    requires_approval      = Column(Boolean, nullable=False, default=False)
    approved_by            = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    approved_at            = Column(DateTime(timezone=True), nullable=True)
    rejected_by            = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    rejected_at            = Column(DateTime(timezone=True), nullable=True)
    rejection_reason       = Column(Text, nullable=True)

    # Lifecycle state
    status                 = Column(String(20), nullable=False, default=PlanStatus.PROPOSED.value)

    # Safety metadata
    blast_radius_assessment = Column(JSONB, nullable=False, default=dict, server_default="{}")
    rollback_procedure      = Column(JSONB, nullable=False, default=dict, server_default="{}")
    max_retries             = Column(Integer, nullable=False, default=3)
    cooldown_seconds        = Column(Integer, nullable=False, default=900)  # 15 minutes

    created_at = Column(DateTime(timezone=True), nullable=False,
                        default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=False,
                        default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))

    # Relationships
    incident           = relationship("GuardianIncident",         back_populates="recovery_plans")
    execution_records  = relationship("GuardianExecutionRecord",  back_populates="plan",
                                      cascade="all, delete-orphan",
                                      order_by="GuardianExecutionRecord.started_at")

    __table_args__ = (
        Index("ix_guardian_recovery_plans_incident",  "incident_id"),
        Index("ix_guardian_recovery_plans_status",    "status"),
    )

    def __repr__(self) -> str:
        return (
            f"<GuardianRecoveryPlan action={self.action_type!r} "
            f"risk={self.risk_level} status={self.status}>"
        )


class GuardianExecutionRecord(Base):
    """
    Immutable record of a single recovery action execution attempt.
    One plan may have multiple execution records (retries).
    """

    __tablename__ = "guardian_execution_records"

    id             = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    plan_id        = Column(UUID(as_uuid=True),
                            ForeignKey("guardian_recovery_plans.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    incident_id    = Column(UUID(as_uuid=True),
                            ForeignKey("guardian_incidents.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    engine_name    = Column(String(100), nullable=False)
    action_type    = Column(String(100), nullable=False)
    parameters     = Column(JSONB, nullable=False, default=dict, server_default="{}")
    result         = Column(JSONB, nullable=False, default=dict, server_default="{}")
    status         = Column(String(20), nullable=False, default=ExecutionStatus.PENDING.value)
    attempt_number = Column(Integer, nullable=False, default=1)
    error_message  = Column(Text, nullable=True)

    started_at    = Column(DateTime(timezone=True), nullable=True)
    completed_at  = Column(DateTime(timezone=True), nullable=True)
    duration_ms   = Column(Integer, nullable=True)

    # Relationships
    plan                  = relationship("GuardianRecoveryPlan",    back_populates="execution_records")
    verification_records  = relationship("GuardianVerificationRecord", back_populates="execution",
                                         cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_guardian_execution_plan",    "plan_id"),
        Index("ix_guardian_execution_status",  "status"),
    )

    def __repr__(self) -> str:
        return (
            f"<GuardianExecutionRecord action={self.action_type!r} "
            f"attempt={self.attempt_number} status={self.status}>"
        )


class GuardianVerificationRecord(Base):
    """
    Independent post-action check that the target subsystem has actually recovered.

    An incident CANNOT transition to RESOLVED unless at least one verification
    record for its latest execution has passed=True. This is the VERIFY gate
    in the O-U-C-A-V-I lifecycle — it prevents phantom recoveries.
    """

    __tablename__ = "guardian_verification_records"

    id                 = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    execution_id       = Column(UUID(as_uuid=True),
                                ForeignKey("guardian_execution_records.id", ondelete="CASCADE"),
                                nullable=False, index=True)
    incident_id        = Column(UUID(as_uuid=True),
                                ForeignKey("guardian_incidents.id", ondelete="CASCADE"),
                                nullable=False, index=True)
    verification_type  = Column(String(50), nullable=False)   # e.g. HEALTH_CHECK, QUERY_PROBE, HASH_VERIFY
    engine_name        = Column(String(100), nullable=False)
    target_subsystem   = Column(String(100), nullable=False)
    expected_state     = Column(JSONB, nullable=False, default=dict, server_default="{}")
    actual_state       = Column(JSONB, nullable=False, default=dict, server_default="{}")
    passed             = Column(Boolean, nullable=False, default=False)
    confidence_score   = Column(Float, nullable=False, default=0.0)
    failure_reason     = Column(Text, nullable=True)
    verified_at        = Column(DateTime(timezone=True), nullable=False,
                                default=lambda: datetime.now(timezone.utc))

    # Relationships
    execution = relationship("GuardianExecutionRecord", back_populates="verification_records")

    __table_args__ = (
        Index("ix_guardian_verification_execution",  "execution_id"),
        Index("ix_guardian_verification_subsystem",  "target_subsystem"),
    )

    def __repr__(self) -> str:
        return (
            f"<GuardianVerificationRecord subsystem={self.target_subsystem!r} "
            f"passed={self.passed}>"
        )
