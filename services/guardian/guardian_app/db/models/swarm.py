"""Guardian Multi-Swarm Supervision & Release Governance Models."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID

from guardian_app.db.session import Base


class GuardianSwarmState(Base):
    """Independent Guardian supervisory registry mirror & circuit-breaker state."""

    __tablename__ = "guardian_swarm_states"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    swarm_key = Column(String(100), unique=True, nullable=False, index=True)
    name = Column(String(200), nullable=False)
    category = Column(String(64), nullable=False)
    execution_mode = Column(String(24), nullable=False, default="ACTIVE")  # ACTIVE | STANDBY | ISOLATED
    current_version = Column(String(32), nullable=False, default="1.0.0")
    available_versions = Column(JSONB, nullable=False, default=list, server_default="[]")
    capabilities = Column(JSONB, nullable=False, default=list, server_default="[]")
    compatibility_info = Column(JSONB, nullable=False, default=dict, server_default="{}")
    security_evaluation_status = Column(String(32), nullable=False, default="PASSED")
    health_status = Column(String(24), nullable=False, default="HEALTHY")
    circuit_state = Column(String(24), nullable=False, default="CLOSED")  # CLOSED | OPEN | HALF_OPEN
    consecutive_failures = Column(Integer, nullable=False, default=0)
    circuit_opened_at = Column(DateTime(timezone=True), nullable=True)
    last_failover_at = Column(DateTime(timezone=True), nullable=True)
    last_health_check = Column(DateTime(timezone=True), nullable=True)
    metrics_snapshot = Column(JSONB, nullable=False, default=dict, server_default="{}")
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        Index("ix_guardian_swarm_states_mode", "execution_mode"),
        Index("ix_guardian_swarm_states_circuit", "circuit_state"),
    )


class SwarmHealthEvent(Base):
    """Audit trail of abnormal swarm telemetry & state transitions."""

    __tablename__ = "guardian_swarm_health_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    swarm_key = Column(String(100), nullable=False, index=True)
    event_type = Column(String(48), nullable=False)  # HEARTBEAT | DEGRADED | CIRCUIT_OPEN | FAILOVER | ISOLATED | RECOVERED
    health_status = Column(String(24), nullable=False)
    failure_rate = Column(Float, nullable=False, default=0.0)
    avg_latency_ms = Column(Float, nullable=False, default=0.0)
    invalid_output_rate = Column(Float, nullable=False, default=0.0)
    dependency_failures = Column(Integer, nullable=False, default=0)
    security_violations = Column(Integer, nullable=False, default=0)
    details = Column(JSONB, nullable=False, default=dict, server_default="{}")
    recorded_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), index=True)


class SwarmFailoverEvent(Base):
    """Idempotent audit log of failover decisions, recommendations & reconciliations."""

    __tablename__ = "guardian_swarm_failover_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    idempotency_key = Column(String(128), unique=True, nullable=False, index=True)
    primary_swarm_key = Column(String(100), nullable=False, index=True)
    standby_swarm_key = Column(String(100), nullable=False)
    trigger_reason = Column(Text, nullable=False)
    autonomy_level = Column(String(8), nullable=False, default="L0")
    requires_approval = Column(Boolean, nullable=False, default=True)
    status = Column(String(32), nullable=False, default="RECOMMENDED")  # RECOMMENDED | BLOCKED_L0 | EXECUTED | VERIFIED | FAILED
    reconciled_task_count = Column(Integer, nullable=False, default=0)
    outcome_verified = Column(Boolean, nullable=False, default=False)
    details = Column(JSONB, nullable=False, default=dict, server_default="{}")
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at = Column(DateTime(timezone=True), nullable=True)


class AgentReleaseRecord(Base):
    """Release & rollback lineage across supervised agents/swarms."""

    __tablename__ = "guardian_agent_release_records"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    agent_key = Column(String(100), nullable=False, index=True)
    version = Column(String(32), nullable=False)
    generation_number = Column(Integer, nullable=False, default=1)
    previous_version = Column(String(32), nullable=True)
    release_stage = Column(
        String(32),
        nullable=False,
        default="PRODUCTION",
    )  # DEVELOPMENT | OFFLINE_EVAL | SECURITY_VALIDATION | REGRESSION_TEST | SHADOW | CANARY | PENDING_APPROVAL | PRODUCTION | ROLLED_BACK | REJECTED
    manifest_snapshot = Column(JSONB, nullable=False, default=dict, server_default="{}")
    shadow_agreement_rate = Column(Float, nullable=False, default=0.0)
    canary_percent = Column(Integer, nullable=False, default=0)
    is_approved = Column(Boolean, nullable=False, default=True)
    approved_by_snapshot = Column(String(255), nullable=True)
    human_approved_at = Column(DateTime(timezone=True), nullable=True)
    evaluation_record_id = Column(UUID(as_uuid=True), nullable=True)
    rollback_target_version = Column(String(32), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class AgentEvaluationRecord(Base):
    """Benchmark comparison metrics gating agent promotion & regression checks."""

    __tablename__ = "guardian_agent_evaluation_records"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    agent_key = Column(String(100), nullable=False, index=True)
    candidate_version = Column(String(32), nullable=False)
    baseline_version = Column(String(32), nullable=True)
    evaluation_stage = Column(String(32), nullable=False, default="OFFLINE_EVAL")
    accuracy = Column(Float, nullable=False, default=0.0)
    precision = Column(Float, nullable=False, default=0.0)
    recall = Column(Float, nullable=False, default=0.0)
    false_positive_rate = Column(Float, nullable=False, default=0.0)
    false_negative_rate = Column(Float, nullable=False, default=0.0)
    evidence_grounding_score = Column(Float, nullable=False, default=0.0)
    avg_latency_ms = Column(Float, nullable=False, default=0.0)
    resource_consumption_mb = Column(Float, nullable=False, default=0.0)
    security_robustness_score = Column(Float, nullable=False, default=0.0)
    regression_delta = Column(Float, nullable=False, default=0.0)
    security_passed = Column(Boolean, nullable=False, default=False)
    regression_passed = Column(Boolean, nullable=False, default=False)
    overall_passed = Column(Boolean, nullable=False, default=False)
    metrics_payload = Column(JSONB, nullable=False, default=dict, server_default="{}")
    evaluated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
