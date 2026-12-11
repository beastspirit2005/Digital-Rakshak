"""
DR-IO (Digital Rakshak Investigative Orchestrator) Pydantic Contracts
====================================================================
Defines structured contracts for:
- Module A: Case Understanding (`StructuredCaseContext`)
- Module B: Investigation Planning (`InvestigationObjective`, `PlannedTaskSpec`)
- Module C: Policy Validation (`PolicyValidationResult`)
- Module F/G: Evidence Correlation, Contradiction Detection, & Reporting
  (`ContradictionItem`, `ReportFindingItem`, `InvestigationReportEnvelope`)
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


FindingClassification = Literal[
    "VERIFIED_EVIDENCE",
    "ANALYTICAL_INFERENCE",
    "UNVERIFIED_INTELLIGENCE",
]


class EvidenceItemInput(BaseModel):
    evidence_id: str
    evidence_type: str = "TEXT"
    content_text: Optional[str] = None
    file_path: Optional[str] = None
    mime_type: Optional[str] = None
    sha256: Optional[str] = None
    storage_location: Optional[str] = None
    integrity_status: Optional[str] = None
    extracted_metadata: Dict[str, Any] = Field(default_factory=dict)


class StructuredCaseContext(BaseModel):
    """Module A output: normalized representation of a cybercrime complaint."""

    case_id: str
    case_number: str
    fraud_category: str = Field(
        ...,
        description="Primary fraud classification (UPI_FRAUD, PHISHING, MULE_NETWORK, DIGITAL_ARREST, EVIDENCE_FORENSICS, GENERAL_CYBERCRIME)",
    )
    secondary_categories: List[str] = Field(default_factory=list)
    narrative: str = ""
    extracted_entities: Dict[str, List[str]] = Field(default_factory=dict)
    available_evidence: List[EvidenceItemInput] = Field(default_factory=list)
    missing_information: List[str] = Field(default_factory=list)
    investigation_scope: List[str] = Field(default_factory=list)
    location_metadata: Dict[str, Any] = Field(default_factory=dict)
    estimated_loss_inr: Optional[float] = None
    synthesized_transaction: Optional[Dict[str, Any]] = None
    raw_metadata: Dict[str, Any] = Field(default_factory=dict)


class InvestigationObjective(BaseModel):
    """Module B output: one discrete investigative objective mapped to a capability task."""

    objective_id: str
    title: str
    task_type: str
    required_evidence_type: Optional[str] = None
    preferred_swarm_key: Optional[str] = None
    priority: int = Field(default=1, ge=1, le=10)
    depends_on_objectives: List[str] = Field(default_factory=list)
    is_idempotent: bool = True
    rationale: str = ""


class PlannedTaskSpec(BaseModel):
    """Module C output: candidate agent assignment selected from the Registry."""

    objective_id: str
    task_type: str
    agent_key: str
    agent_version: str
    swarm_key: Optional[str] = None
    required_permissions: List[str] = Field(default_factory=list)
    selection_score: float = Field(default=0.0, ge=0.0, le=1.0)
    expected_latency_ms: int = 500
    cost_tier: str = "LOW"
    depends_on_objectives: List[str] = Field(default_factory=list)
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    is_idempotent: bool = True
    input_payload: Dict[str, Any] = Field(default_factory=dict)
    selection_rationale: str = ""


class PolicyValidationResult(BaseModel):
    """Deterministic Policy Validator verdict before any task enters execution."""

    approved: bool
    status: Literal["APPROVED", "PARTIAL_REJECTED", "REJECTED"]
    approved_tasks: List[PlannedTaskSpec] = Field(default_factory=list)
    rejected_tasks: List[Dict[str, Any]] = Field(default_factory=list)
    violations: List[str] = Field(default_factory=list)


class ContradictionItem(BaseModel):
    """Detected contradiction across agent findings or evidence integrity checks."""

    contradiction_id: str
    category: Literal[
        "POLARITY_CONFLICT",
        "EVIDENCE_INTEGRITY_CONFLICT",
        "CATEGORY_CONFLICT",
        "UNSUPPORTED_HIGH_CONFIDENCE",
    ]
    severity: Literal["LOW", "MEDIUM", "HIGH"] = "MEDIUM"
    description: str
    involved_agents: List[str] = Field(default_factory=list)
    involved_task_ids: List[str] = Field(default_factory=list)


class ReportFindingItem(BaseModel):
    """Epistemically tagged finding item for the consolidated InvestigationReport."""

    statement: str
    classification: FindingClassification
    source_agent: str
    task_id: str
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    evidence_references: List[str] = Field(default_factory=list)
    data_provenance: Dict[str, Any] = Field(default_factory=dict)
    limitations: List[str] = Field(default_factory=list)


class InvestigationReportEnvelope(BaseModel):
    """Module G consolidated output matching Part 2.2 G and DB InvestigationReport."""

    report_id: Optional[str] = None
    plan_id: str
    case_id: str
    correlation_id: str
    fraud_category: str
    overall_decision: Literal["SCAM", "SUSPICIOUS", "GENUINE", "INCONCLUSIVE"]
    overall_confidence: float = Field(..., ge=0.0, le=1.0)
    summary: str
    objectives: List[str] = Field(default_factory=list)
    agents_activated: List[str] = Field(default_factory=list)
    verified_findings: List[ReportFindingItem] = Field(default_factory=list)
    analytical_inferences: List[ReportFindingItem] = Field(default_factory=list)
    unverified_intelligence: List[ReportFindingItem] = Field(default_factory=list)
    contradictions: List[ContradictionItem] = Field(default_factory=list)
    missing_information: List[str] = Field(default_factory=list)
    next_steps: List[str] = Field(default_factory=list)
    verification_recommended: bool = False
    human_review_status: str = "PENDING_REVIEW"
    reviewed_by: Optional[str] = None
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class StartInvestigationRequest(BaseModel):
    case_id: str
    max_cost_tier: Literal["LOW", "MEDIUM", "HIGH"] = "HIGH"
    proposed_objectives: Optional[List[InvestigationObjective]] = None
    execute_immediately: bool = True


class InvestigationReviewRequest(BaseModel):
    review_status: Literal["APPROVED", "NEEDS_MORE_INFO", "REJECTED", "ESCALATED"]
    review_notes: Optional[str] = None
