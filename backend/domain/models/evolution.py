"""
Phase 10 Agent Evolution Framework Models
=========================================
Tracks versioned agent manifests, golden & adversarial evaluation datasets,
multi-criteria offline/regression/security evaluation benchmarks, shadow comparisons,
canary traffic policies, human approvals, and controlled rollback lineage.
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
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from infrastructure.db.session import Base


class AgentEvaluationDataset(Base):
    """Versioned golden and adversarial evaluation dataset for an agent or capability."""

    __tablename__ = "agent_evaluation_datasets"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    dataset_key = Column(String(120), unique=True, nullable=False, index=True)
    agent_key = Column(String(100), nullable=False, index=True)
    version = Column(String(32), nullable=False, default="1.0.0")
    task_type = Column(String(100), nullable=False, default="general_analysis")
    description = Column(Text, nullable=True)
    cases_json = Column(JSONB, nullable=False, default=list, server_default="[]")
    case_count = Column(Integer, nullable=False, default=0)
    adversarial_count = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)
    created_by_snapshot = Column(String(255), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class PlatformAgentReleaseRecord(Base):
    """
    Platform release governance record for a candidate or production agent generation.
    A newer generation can NEVER promote autonomously solely because its version is higher.
    """

    __tablename__ = "agent_release_records"
    __table_args__ = (
        UniqueConstraint("agent_key", "version", name="uq_platform_agent_release_key_ver"),
        Index("ix_platform_agent_release_stage", "lifecycle_stage"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    agent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("agent_definitions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_key = Column(String(100), nullable=False, index=True)
    version = Column(String(32), nullable=False)
    generation_number = Column(Integer, nullable=False, default=1)
    previous_approved_version = Column(String(32), nullable=True)
    rollback_target_version = Column(String(32), nullable=True)
    manifest_json = Column(JSONB, nullable=False, default=dict, server_default="{}")
    lifecycle_stage = Column(
        String(32),
        nullable=False,
        default="DEVELOPMENT",
    )  # DEVELOPMENT | OFFLINE_EVAL | SECURITY_VALIDATION | REGRESSION_TEST | SHADOW | CANARY | PENDING_APPROVAL | PRODUCTION | ROLLED_BACK | REJECTED

    shadow_enabled = Column(Boolean, nullable=False, default=False)
    shadow_traffic_percent = Column(Integer, nullable=False, default=0)
    shadow_runs_count = Column(Integer, nullable=False, default=0)
    shadow_agreement_rate = Column(Float, nullable=False, default=0.0)
    shadow_avg_latency_ms = Column(Float, nullable=False, default=0.0)

    canary_traffic_percent = Column(Integer, nullable=False, default=0)
    canary_tenant_allowlist = Column(JSONB, nullable=False, default=list, server_default="[]")
    canary_runs_count = Column(Integer, nullable=False, default=0)
    canary_error_rate = Column(Float, nullable=False, default=0.0)
    canary_avg_latency_ms = Column(Float, nullable=False, default=0.0)

    is_approved = Column(Boolean, nullable=False, default=False)
    guardian_release_approved = Column(Boolean, nullable=False, default=False)
    human_approved_by_snapshot = Column(String(255), nullable=True)
    human_approved_at = Column(DateTime(timezone=True), nullable=True)
    created_by_snapshot = Column(String(255), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class PlatformAgentEvaluationRecord(Base):
    """
    Multi-criteria evaluation & regression comparison against prior approved generation.
    Covers Spec Part 4.5: accuracy, precision, recall, FPR, FNR, evidence grounding,
    latency, resource consumption, security robustness, reliability, regression delta.
    """

    __tablename__ = "agent_evaluation_records"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    agent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("agent_definitions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    release_record_id = Column(
        UUID(as_uuid=True),
        ForeignKey("agent_release_records.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    agent_key = Column(String(100), nullable=False, index=True)
    candidate_version = Column(String(32), nullable=False)
    baseline_version = Column(String(32), nullable=True)
    dataset_key = Column(String(120), nullable=False)
    evaluation_stage = Column(
        String(32),
        nullable=False,
        default="OFFLINE_EVAL",
    )  # OFFLINE_EVAL | SECURITY_VALIDATION | REGRESSION_TEST | SHADOW_EXECUTION | CANARY_OBSERVATION

    accuracy = Column(Float, nullable=False, default=0.0)
    precision = Column(Float, nullable=False, default=0.0)
    recall = Column(Float, nullable=False, default=0.0)
    false_positive_rate = Column(Float, nullable=False, default=0.0)
    false_negative_rate = Column(Float, nullable=False, default=0.0)
    evidence_grounding_score = Column(Float, nullable=False, default=0.0)
    avg_latency_ms = Column(Float, nullable=False, default=0.0)
    resource_consumption_mb = Column(Float, nullable=False, default=0.0)
    security_robustness_score = Column(Float, nullable=False, default=0.0)
    reliability_rate = Column(Float, nullable=False, default=1.0)
    regression_delta = Column(Float, nullable=False, default=0.0)

    offline_eval_passed = Column(Boolean, nullable=False, default=False)
    security_validation_passed = Column(Boolean, nullable=False, default=False)
    regression_passed = Column(Boolean, nullable=False, default=False)
    overall_passed = Column(Boolean, nullable=False, default=False)

    failure_reasons = Column(JSONB, nullable=False, default=list, server_default="[]")
    metrics_summary = Column(JSONB, nullable=False, default=dict, server_default="{}")
    evaluated_by_snapshot = Column(String(255), nullable=True)
    evaluated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )


class AgentShadowComparisonLog(Base):
    """Per-case passive shadow or bounded canary comparison record."""

    __tablename__ = "agent_shadow_comparisons"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    release_record_id = Column(
        UUID(as_uuid=True),
        ForeignKey("agent_release_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_key = Column(String(100), nullable=False, index=True)
    candidate_version = Column(String(32), nullable=False)
    baseline_version = Column(String(32), nullable=False)
    case_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    execution_mode = Column(String(16), nullable=False, default="SHADOW")  # SHADOW | CANARY
    baseline_risk_band = Column(String(32), nullable=True)
    candidate_risk_band = Column(String(32), nullable=True)
    score_delta = Column(Float, nullable=False, default=0.0)
    baseline_latency_ms = Column(Float, nullable=False, default=0.0)
    candidate_latency_ms = Column(Float, nullable=False, default=0.0)
    agreed = Column(Boolean, nullable=False, default=False)
    evidence_grounded = Column(Boolean, nullable=False, default=True)
    candidate_error = Column(Text, nullable=True)
    recorded_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )
