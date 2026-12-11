"""
Phase 2 & 3 Persistent Data Models — Agent & Swarm Registry, Task Lifecycle, Outbox
===================================================================================
Aligns directly with Part 9 Data Model Extensions while reusing existing platform
tables (`cases`, `evidence`, `audit_events`) without duplication.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from infrastructure.db.session import Base


# ── Agent Infrastructure ─────────────────────────────────────────────────────

class AgentDefinition(Base):
    __tablename__ = "agent_definitions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    agent_key = Column(String(100), unique=True, index=True, nullable=False)
    display_name = Column(String(150), nullable=False)
    description = Column(Text, nullable=True)
    owner_subsystem = Column(String(50), default="RAIC", nullable=False)
    is_reusable = Column(Boolean, default=True, nullable=False)
    required_permissions = Column(JSONB, default=list, nullable=False)
    current_version = Column(String(32), default="1.0.0", nullable=False)
    status = Column(String(32), default="ACTIVE", nullable=False, index=True)  # ACTIVE, STANDBY, ISOLATED, DEPRECATED
    health_status = Column(String(32), default="HEALTHY", nullable=False, index=True)
    availability = Column(Boolean, default=True, nullable=False)
    performance_metrics = Column(JSONB, default=dict, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    versions = relationship("AgentVersion", back_populates="agent", cascade="all, delete-orphan")
    capabilities = relationship("AgentCapability", back_populates="agent", cascade="all, delete-orphan")
    swarm_memberships = relationship("SwarmMembership", back_populates="agent", cascade="all, delete-orphan")
    health_records = relationship("AgentHealthRecord", back_populates="agent", cascade="all, delete-orphan")


class AgentVersion(Base):
    __tablename__ = "agent_versions"
    __table_args__ = (UniqueConstraint("agent_id", "version", name="uq_agent_version"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    agent_id = Column(UUID(as_uuid=True), ForeignKey("agent_definitions.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(String(32), nullable=False)
    model_version = Column(String(64), default="1.0", nullable=False)
    runtime_class = Column(String(150), nullable=True)
    input_schema = Column(JSONB, default=dict, nullable=False)
    output_schema = Column(JSONB, default=dict, nullable=False)
    compatibility_constraints = Column(JSONB, default=dict, nullable=False)
    status = Column(String(32), default="APPROVED", nullable=False)  # DRAFT, APPROVED, DEPRECATED, RETIRED
    is_approved = Column(Boolean, default=True, nullable=False)
    approved_by_snapshot = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

    agent = relationship("AgentDefinition", back_populates="versions")
    deployments = relationship("AgentDeployment", back_populates="agent_version", cascade="all, delete-orphan")


class AgentCapability(Base):
    __tablename__ = "agent_capabilities"
    __table_args__ = (UniqueConstraint("agent_id", "capability_key", name="uq_agent_capability"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    agent_id = Column(UUID(as_uuid=True), ForeignKey("agent_definitions.id", ondelete="CASCADE"), nullable=False, index=True)
    capability_key = Column(String(120), nullable=False, index=True)
    supported_tasks = Column(JSONB, default=list, nullable=False)
    supported_evidence_types = Column(JSONB, default=list, nullable=False)
    expected_latency_ms = Column(Integer, default=500, nullable=False)
    cost_tier = Column(String(32), default="LOW", nullable=False)
    required_data_scopes = Column(JSONB, default=list, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

    agent = relationship("AgentDefinition", back_populates="capabilities")


class AgentDeployment(Base):
    __tablename__ = "agent_deployments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    agent_version_id = Column(UUID(as_uuid=True), ForeignKey("agent_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    environment = Column(String(32), default="development", nullable=False)
    deployment_identifier = Column(String(128), nullable=False)
    worker_pool = Column(String(64), default="default", nullable=False)
    execution_mode = Column(String(32), default="ACTIVE", nullable=False)
    status = Column(String(32), default="HEALTHY", nullable=False)
    deployed_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

    agent_version = relationship("AgentVersion", back_populates="deployments")


class AgentHealthRecord(Base):
    __tablename__ = "agent_health_records"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    agent_id = Column(UUID(as_uuid=True), ForeignKey("agent_definitions.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_version_id = Column(UUID(as_uuid=True), ForeignKey("agent_versions.id", ondelete="SET NULL"), nullable=True)
    health_status = Column(String(32), default="HEALTHY", nullable=False, index=True)
    availability = Column(Boolean, default=True, nullable=False)
    success_rate = Column(Float, default=1.0, nullable=False)
    failure_rate = Column(Float, default=0.0, nullable=False)
    avg_latency_ms = Column(Float, default=0.0, nullable=False)
    invalid_output_rate = Column(Float, default=0.0, nullable=False)
    dependency_status = Column(JSONB, default=dict, nullable=False)
    security_status = Column(String(32), default="CLEAN", nullable=False)
    reported_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False, index=True)

    agent = relationship("AgentDefinition", back_populates="health_records")


# ── Swarm Infrastructure ─────────────────────────────────────────────────────

class SwarmDefinition(Base):
    __tablename__ = "swarm_definitions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    swarm_key = Column(String(100), unique=True, index=True, nullable=False)
    name = Column(String(150), nullable=False)
    category = Column(String(64), nullable=False, index=True)
    priority = Column(String(32), default="HIGH", nullable=False)
    description = Column(Text, nullable=True)
    current_version = Column(String(32), default="1.0.0", nullable=False)
    execution_mode = Column(String(32), default="ACTIVE", nullable=False, index=True)  # ACTIVE, STANDBY, ISOLATED
    health_status = Column(String(32), default="HEALTHY", nullable=False, index=True)
    deployment_status = Column(String(32), default="ACTIVE", nullable=False)
    security_evaluation_status = Column(String(32), default="APPROVED", nullable=False)
    capabilities = Column(JSONB, default=list, nullable=False)
    compatibility_info = Column(JSONB, default=dict, nullable=False)
    performance_metrics = Column(JSONB, default=dict, nullable=False)
    last_health_check = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    versions = relationship("SwarmVersion", back_populates="swarm", cascade="all, delete-orphan")
    memberships = relationship("SwarmMembership", back_populates="swarm", cascade="all, delete-orphan")
    health_records = relationship("SwarmHealthRecord", back_populates="swarm", cascade="all, delete-orphan")


class SwarmVersion(Base):
    __tablename__ = "swarm_versions"
    __table_args__ = (UniqueConstraint("swarm_id", "version", name="uq_swarm_version"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    swarm_id = Column(UUID(as_uuid=True), ForeignKey("swarm_definitions.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(String(32), nullable=False)
    deployment_identifier = Column(String(128), nullable=False)
    manifest_json = Column(JSONB, default=dict, nullable=False)
    compatibility_info = Column(JSONB, default=dict, nullable=False)
    execution_mode = Column(String(32), default="STANDBY", nullable=False)
    is_approved = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

    swarm = relationship("SwarmDefinition", back_populates="versions")
    deployments = relationship("SwarmDeployment", back_populates="swarm_version", cascade="all, delete-orphan")


class SwarmMembership(Base):
    """Many-to-many link so reusable specialist agents serve multiple swarms cleanly."""
    __tablename__ = "swarm_memberships"
    __table_args__ = (UniqueConstraint("swarm_id", "agent_id", name="uq_swarm_agent_member"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    swarm_id = Column(UUID(as_uuid=True), ForeignKey("swarm_definitions.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(UUID(as_uuid=True), ForeignKey("agent_definitions.id", ondelete="CASCADE"), nullable=False, index=True)
    role_in_swarm = Column(String(64), default="SPECIALIST", nullable=False)
    is_required = Column(Boolean, default=False, nullable=False)
    priority_order = Column(Integer, default=10, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

    swarm = relationship("SwarmDefinition", back_populates="memberships")
    agent = relationship("AgentDefinition", back_populates="swarm_memberships")


class SwarmDeployment(Base):
    __tablename__ = "swarm_deployments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    swarm_version_id = Column(UUID(as_uuid=True), ForeignKey("swarm_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    environment = Column(String(32), default="development", nullable=False)
    deployment_identifier = Column(String(128), nullable=False)
    active_mode = Column(String(32), default="ACTIVE", nullable=False)
    status = Column(String(32), default="HEALTHY", nullable=False)
    deployed_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

    swarm_version = relationship("SwarmVersion", back_populates="deployments")


class SwarmHealthRecord(Base):
    __tablename__ = "swarm_health_records"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    swarm_id = Column(UUID(as_uuid=True), ForeignKey("swarm_definitions.id", ondelete="CASCADE"), nullable=False, index=True)
    health_status = Column(String(32), default="HEALTHY", nullable=False, index=True)
    execution_mode = Column(String(32), default="ACTIVE", nullable=False)
    task_completion_rate = Column(Float, default=1.0, nullable=False)
    failure_rate = Column(Float, default=0.0, nullable=False)
    avg_latency_ms = Column(Float, default=0.0, nullable=False)
    invalid_output_rate = Column(Float, default=0.0, nullable=False)
    dependency_failures = Column(JSONB, default=dict, nullable=False)
    security_status = Column(String(32), default="CLEAN", nullable=False)
    recorded_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False, index=True)

    swarm = relationship("SwarmDefinition", back_populates="health_records")


# ── Investigation Task & Finding Infrastructure ──────────────────────────────

class InvestigationPlan(Base):
    __tablename__ = "investigation_plans"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    case_id = Column(UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    correlation_id = Column(String(128), nullable=False, index=True)
    fraud_category = Column(String(100), nullable=True)
    objectives = Column(JSONB, default=list, nullable=False)
    structured_context = Column(JSONB, default=dict, nullable=False)
    selected_agents = Column(JSONB, default=list, nullable=False)
    policy_validation_status = Column(String(32), default="PENDING", nullable=False)
    policy_violations = Column(JSONB, default=list, nullable=False)
    status = Column(String(32), default="PLANNED", nullable=False, index=True)
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    tasks = relationship("InvestigationTask", back_populates="plan", cascade="all, delete-orphan")


class InvestigationTask(Base):
    __tablename__ = "investigation_tasks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    plan_id = Column(UUID(as_uuid=True), ForeignKey("investigation_plans.id", ondelete="CASCADE"), nullable=True, index=True)
    case_id = Column(UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    swarm_id = Column(UUID(as_uuid=True), ForeignKey("swarm_definitions.id", ondelete="SET NULL"), nullable=True, index=True)
    agent_id = Column(UUID(as_uuid=True), ForeignKey("agent_definitions.id", ondelete="RESTRICT"), nullable=False, index=True)
    agent_version = Column(String(32), default="1.0.0", nullable=False)
    task_type = Column(String(100), nullable=False, index=True)
    idempotency_key = Column(String(128), unique=True, nullable=False, index=True)
    depends_on_task_ids = Column(JSONB, default=list, nullable=False)
    required_permissions = Column(JSONB, default=list, nullable=False)
    input_payload = Column(JSONB, default=dict, nullable=False)
    status = Column(String(32), default="PENDING", nullable=False, index=True)  # PENDING, DISPATCHED, RUNNING, SUCCEEDED, FAILED, TIMED_OUT, CANCELLED
    attempt_count = Column(Integer, default=0, nullable=False)
    max_attempts = Column(Integer, default=3, nullable=False)
    timeout_seconds = Column(Integer, default=30, nullable=False)
    is_idempotent = Column(Boolean, default=True, nullable=False)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)
    dispatched_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

    plan = relationship("InvestigationPlan", back_populates="tasks")
    executions = relationship("AgentExecution", back_populates="task", cascade="all, delete-orphan")
    findings = relationship("AgentFinding", back_populates="task", cascade="all, delete-orphan")


class AgentExecution(Base):
    __tablename__ = "agent_executions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    task_id = Column(UUID(as_uuid=True), ForeignKey("investigation_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(UUID(as_uuid=True), ForeignKey("agent_definitions.id", ondelete="RESTRICT"), nullable=False, index=True)
    agent_version = Column(String(32), nullable=False)
    worker_id = Column(String(128), nullable=False)
    status = Column(String(32), nullable=False)
    execution_time_ms = Column(Integer, default=0, nullable=False)
    error_message = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    task = relationship("InvestigationTask", back_populates="executions")


class AgentFinding(Base):
    __tablename__ = "agent_findings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    task_id = Column(UUID(as_uuid=True), ForeignKey("investigation_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id", ondelete="SET NULL"), nullable=True)
    case_id = Column(UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_key = Column(String(100), nullable=False, index=True)
    agent_version = Column(String(32), nullable=False)
    finding_type = Column(String(48), default="ANALYTICAL_INFERENCE", nullable=False)
    findings = Column(JSONB, default=list, nullable=False)
    evidence_references = Column(JSONB, default=list, nullable=False)
    confidence_score = Column(Float, default=0.0, nullable=False)
    data_provenance = Column(JSONB, default=dict, nullable=False)
    limitations = Column(JSONB, default=list, nullable=False)
    errors = Column(JSONB, default=list, nullable=False)
    executed_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

    task = relationship("InvestigationTask", back_populates="findings")
    evidence_links = relationship("EvidenceReference", back_populates="finding", cascade="all, delete-orphan")


class EvidenceReference(Base):
    __tablename__ = "evidence_references"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    finding_id = Column(UUID(as_uuid=True), ForeignKey("agent_findings.id", ondelete="CASCADE"), nullable=False, index=True)
    case_id = Column(UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    evidence_id = Column(UUID(as_uuid=True), ForeignKey("evidence.id", ondelete="SET NULL"), nullable=True, index=True)
    reference_type = Column(String(64), default="CASE_EVIDENCE", nullable=False)
    external_ref = Column(String(255), nullable=True)
    hash_digest = Column(String(64), nullable=True)
    verified_status = Column(String(32), default="UNVERIFIED", nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

    finding = relationship("AgentFinding", back_populates="evidence_links")


class InvestigationReport(Base):
    __tablename__ = "investigation_reports"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    plan_id = Column(UUID(as_uuid=True), ForeignKey("investigation_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    case_id = Column(UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    summary = Column(Text, nullable=False)
    verified_findings = Column(JSONB, default=list, nullable=False)
    analytical_inferences = Column(JSONB, default=list, nullable=False)
    unverified_intelligence = Column(JSONB, default=list, nullable=False)
    contradictions = Column(JSONB, default=list, nullable=False)
    missing_information = Column(JSONB, default=list, nullable=False)
    next_steps = Column(JSONB, default=list, nullable=False)
    human_review_status = Column(String(32), default="PENDING_REVIEW", nullable=False, index=True)
    reviewed_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


# ── Generic Durable Transactional Outbox (Task & Event Dispatch) ─────────────

class PlatformOutboxEvent(Base):
    """
    Durable Transactional Outbox for investigation task dispatches and swarm events.
    Guarantees database writes and Redis Stream dispatches never drift apart.
    """
    __tablename__ = "platform_outbox_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    event_type = Column(String(80), nullable=False, index=True)
    aggregate_type = Column(String(64), nullable=False, index=True)
    aggregate_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    correlation_id = Column(String(128), nullable=False, index=True)
    stream_name = Column(String(100), default="dr:tasks:stream", nullable=False)
    payload = Column(JSONB, default=dict, nullable=False)
    status = Column(String(32), default="PENDING", nullable=False, index=True)  # PENDING, PROCESSING, PUBLISHED, FAILED, DEAD_LETTER
    attempt_count = Column(Integer, default=0, nullable=False)
    available_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    locked_by = Column(String(128), nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    processed_at = Column(DateTime(timezone=True), nullable=True)
