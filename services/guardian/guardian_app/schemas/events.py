"""Guardian Event Envelopes & API Schemas."""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

VALID_SEVERITIES = {"P0", "P1", "P2", "P3", "P4"}
VALID_EVENT_TYPES = {
    "SIGNAL",
    "INCIDENT_OPEN",
    "DIAGNOSIS",
    "PROPOSAL",
    "APPROVAL",
    "REJECTION",
    "ACTION",
    "VERIFY_PASS",
    "VERIFY_FAIL",
    "ESCALATION",
    "RESOLVED",
    "NOTE",
}
VALID_AUTONOMY = {"L0", "L1", "L2", "L3"}


class GuardianEventEnvelope(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    correlation_id: str
    incident_id: Optional[str] = None
    engine_name: str
    event_type: str
    severity: str
    autonomy_level: str = "L0"
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    payload: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("severity")
    @classmethod
    def validate_severity(cls, v: str) -> str:
        if v not in VALID_SEVERITIES:
            raise ValueError(f"severity must be one of {VALID_SEVERITIES}")
        return v

    @field_validator("event_type")
    @classmethod
    def validate_event_type(cls, v: str) -> str:
        if v not in VALID_EVENT_TYPES:
            raise ValueError(f"event_type must be one of {VALID_EVENT_TYPES}")
        return v

    @field_validator("autonomy_level")
    @classmethod
    def validate_autonomy(cls, v: str) -> str:
        if v not in VALID_AUTONOMY:
            raise ValueError(f"autonomy_level must be one of {VALID_AUTONOMY}")
        return v

    model_config = {"frozen": True}


class SubsystemStatus(BaseModel):
    subsystem: str
    status: str
    latency_ms: Optional[float] = None
    error_message: Optional[str] = None
    metrics: Dict[str, Any] = Field(default_factory=dict)
    checked_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class PlatformPulseSnapshot(BaseModel):
    snapshot_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    overall_status: str
    guardian_reachable: bool = True
    subsystems: List[SubsystemStatus] = Field(default_factory=list)
    active_incident_count: int = 0
    p0_count: int = 0
    p1_count: int = 0
    generated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class IncidentSummary(BaseModel):
    id: str
    incident_number: int
    title: str
    severity: str
    status: str
    source_engine: Optional[str]
    affected_subsystems: List[str] = Field(default_factory=list)
    detected_at: str
    resolved_at: Optional[str] = None

    model_config = {"from_attributes": True}


class IncidentTimelineEntry(BaseModel):
    id: str
    event_type: str
    engine_name: Optional[str]
    actor: Optional[str]
    payload: Dict[str, Any]
    previous_hash: str
    event_hash: str
    created_at: str

    model_config = {"from_attributes": True}


class IncidentDetail(BaseModel):
    id: str
    incident_number: int
    title: str
    description: Optional[str]
    severity: str
    status: str
    source_engine: Optional[str]
    affected_subsystems: List[str]
    affected_workflows: List[str]
    root_cause_hypothesis: Optional[str]
    confidence_score: float
    initial_telemetry: Dict[str, Any]
    detected_at: str
    resolved_at: Optional[str] = None
    escalated_at: Optional[str] = None
    timeline: List[IncidentTimelineEntry] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class ManualIncidentRequest(BaseModel):
    title: str = Field(..., min_length=5, max_length=255)
    description: Optional[str] = None
    severity: str = Field("P2")
    affected_subsystems: List[str] = Field(default_factory=list)
    notes: Optional[str] = None

    @field_validator("severity")
    @classmethod
    def validate_severity(cls, v: str) -> str:
        if v not in VALID_SEVERITIES:
            raise ValueError(f"severity must be one of {VALID_SEVERITIES}")
        return v


class RecoveryPlanSummary(BaseModel):
    id: str
    incident_id: str
    proposed_by_engine: str
    action_type: str
    action_description: Optional[str]
    risk_level: str
    requires_approval: bool
    status: str
    created_at: str

    model_config = {"from_attributes": True}


class ApprovalRequest(BaseModel):
    notes: Optional[str] = None


class RejectionRequest(BaseModel):
    reason: str = Field(..., min_length=5, max_length=500)


class EngineAutonomyUpdate(BaseModel):
    engine_name: str
    autonomy_level: str
    reason: Optional[str] = Field(None, max_length=500)

    @field_validator("autonomy_level")
    @classmethod
    def validate_autonomy(cls, v: str) -> str:
        if v not in VALID_AUTONOMY:
            raise ValueError(f"autonomy_level must be one of {VALID_AUTONOMY}")
        return v


class GuardianSettingsResponse(BaseModel):
    observation_interval_seconds: int
    heartbeat_timeout_seconds: int
    default_autonomy_level: str
    max_auto_retries: int
    cooldown_minutes: int
    escalation_timeout_minutes: int


class SwarmFailoverRequest(BaseModel):
    standby_swarm_key: str = Field(..., min_length=2, max_length=100)
    reason: str = Field(..., min_length=3, max_length=500)
    idempotency_key: Optional[str] = Field(None, max_length=128)
    required_capabilities: Optional[List[str]] = None
    force: bool = False


class SwarmIsolateRequest(BaseModel):
    target_mode: str = Field("ISOLATED", description="ACTIVE | STANDBY | ISOLATED")
    reason: str = Field(..., min_length=3, max_length=500)


class SwarmRollbackRequest(BaseModel):
    target_version: Optional[str] = Field(None, max_length=32)
    reason: str = Field(..., min_length=3, max_length=500)


class AgentEvaluationSubmissionRequest(BaseModel):
    candidate_version: str = Field(..., min_length=1, max_length=32)
    baseline_version: Optional[str] = Field(None, max_length=32)
    evaluation_stage: str = Field("OFFLINE_EVAL", max_length=32)
    accuracy: float = Field(..., ge=0.0, le=1.0)
    precision: float = Field(..., ge=0.0, le=1.0)
    recall: float = Field(..., ge=0.0, le=1.0)
    false_positive_rate: float = Field(0.0, ge=0.0, le=1.0)
    false_negative_rate: float = Field(0.0, ge=0.0, le=1.0)
    evidence_grounding_score: float = Field(1.0, ge=0.0, le=1.0)
    avg_latency_ms: float = Field(0.0, ge=0.0)
    resource_consumption_mb: float = Field(16.0, ge=0.0)
    security_robustness_score: float = Field(1.0, ge=0.0, le=1.0)
    generation_number: int = Field(2, ge=1, le=100)
    shadow_agreement_rate: float = Field(0.0, ge=0.0, le=1.0)
    metrics_payload: Dict[str, Any] = Field(default_factory=dict)


class AgentReleaseApprovalRequest(BaseModel):
    candidate_version: str = Field(..., min_length=1, max_length=32)
    execute_remote: bool = False
    notes: Optional[str] = Field(None, max_length=1000)


class AgentRollbackRequest(BaseModel):
    target_version: Optional[str] = Field(None, max_length=32)
    reason: str = Field(..., min_length=3, max_length=500)
    execute_remote: bool = False
