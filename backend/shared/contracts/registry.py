"""
Phase 2 Contracts — Agent & Swarm Registry and Task Execution Envelopes
========================================================================
Defines strict Pydantic contracts shared across RAIC, Registry APIs,
Transactional Outbox / Redis Streams dispatchers, and DR-IO orchestrator.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


SwarmExecutionMode = Literal["ACTIVE", "STANDBY", "ISOLATED"]
HealthState = Literal["HEALTHY", "DEGRADED", "UNHEALTHY", "UNKNOWN"]
SecurityEvalStatus = Literal["APPROVED", "PENDING_REVIEW", "RESTRICTED", "ISOLATED"]
FindingClass = Literal[
    "VERIFIED_EVIDENCE",
    "ANALYTICAL_INFERENCE",
    "UNVERIFIED_INTELLIGENCE",
]


class AgentCapabilitySchema(BaseModel):
    capability_key: str = Field(..., min_length=2, max_length=120)
    supported_tasks: List[str] = Field(default_factory=list)
    supported_evidence_types: List[str] = Field(default_factory=lambda: ["text/plain"])
    expected_latency_ms: int = Field(default=500, ge=1)
    cost_tier: Literal["LOW", "MEDIUM", "HIGH"] = "LOW"
    required_data_scopes: List[str] = Field(default_factory=list)


class AgentRegistrationRequest(BaseModel):
    agent_key: str = Field(..., min_length=2, max_length=100, pattern=r"^[a-z0-9_]+$")
    display_name: str = Field(..., min_length=2, max_length=150)
    description: str = Field(default="")
    owner_subsystem: Literal["RAIC", "DOMAIN", "DR-DAE"] = "RAIC"
    version: str = Field(default="1.0.0", min_length=1, max_length=32)
    model_version: str = Field(default="1.0", max_length=64)
    runtime_class: str = Field(default="", max_length=150)
    is_reusable: bool = True
    required_permissions: List[str] = Field(default_factory=list)
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    output_schema: Dict[str, Any] = Field(default_factory=dict)
    capabilities: List[AgentCapabilitySchema] = Field(default_factory=list)


class AgentHealthReportRequest(BaseModel):
    health_status: HealthState
    availability: bool = True
    success_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    failure_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    avg_latency_ms: float = Field(default=0.0, ge=0.0)
    invalid_output_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    dependency_status: Dict[str, str] = Field(default_factory=dict)
    security_status: Literal["CLEAN", "FLAGGED", "ISOLATED"] = "CLEAN"


class SwarmManifestSchema(BaseModel):
    swarm_key: str = Field(..., min_length=2, max_length=100)
    name: str = Field(..., min_length=2, max_length=150)
    category: str = Field(..., min_length=2, max_length=64)
    priority: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"] = "HIGH"
    description: str = ""
    current_version: str = "1.0.0"
    available_versions: List[str] = Field(default_factory=lambda: ["1.0.0"])
    execution_mode: SwarmExecutionMode = "ACTIVE"
    health_status: HealthState = "HEALTHY"
    deployment_status: str = "ACTIVE"
    security_evaluation_status: SecurityEvalStatus = "APPROVED"
    capabilities: List[str] = Field(default_factory=list)
    member_agent_keys: List[str] = Field(default_factory=list)
    compatibility_info: Dict[str, Any] = Field(default_factory=dict)
    performance_metrics: Dict[str, Any] = Field(default_factory=dict)
    last_health_check: Optional[datetime] = None


class SwarmModeUpdateRequest(BaseModel):
    execution_mode: SwarmExecutionMode
    reason: str = Field(..., min_length=5, max_length=500)


class TaskAssignmentContract(BaseModel):
    """
    Authorized, schema-validated task invocation contract passed to an agent.
    Agents cannot escalate permissions or query arbitrary tables outside scoped inputs.
    """
    task_id: str
    plan_id: Optional[str] = None
    case_id: str
    swarm_key: Optional[str] = None
    agent_key: str
    agent_version: str = "1.0.0"
    task_type: str
    idempotency_key: str
    required_permissions: List[str] = Field(default_factory=list)
    granted_permissions: List[str] = Field(default_factory=list)
    input_payload: Dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    is_idempotent: bool = True


class AgentFindingContract(BaseModel):
    """
    Mandatory normalized finding envelope returned by every registered agent execution
    (Spec Part 2E). Confidence scores alone never count as verified proof.
    """
    task_id: str
    agent_id: str
    agent_version: str
    finding_classification: FindingClass = "ANALYTICAL_INFERENCE"
    findings: List[str] = Field(default_factory=list)
    evidence_references: List[str] = Field(default_factory=list)
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    data_provenance: Dict[str, Any] = Field(default_factory=dict)
    limitations: List[str] = Field(default_factory=list)
    execution_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    errors: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)
