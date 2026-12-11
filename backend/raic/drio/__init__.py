"""DR-IO (Digital Rakshak Investigative Orchestrator) Package."""

from raic.drio.agent_selection import (
    AgentSelectionEngine,
    PlanPolicyValidator,
    resolve_authorized_permissions,
)
from raic.drio.case_understanding import CaseUnderstandingEngine
from raic.drio.correlation_engine import EvidenceCorrelationEngine
from raic.drio.orchestrator import DRIOExecutionResult, DRIOOrchestrator
from raic.drio.planning_engine import InvestigationPlanningEngine
from raic.drio.schemas import (
    ContradictionItem,
    EvidenceItemInput,
    InvestigationObjective,
    InvestigationReportEnvelope,
    InvestigationReviewRequest,
    PlannedTaskSpec,
    PolicyValidationResult,
    ReportFindingItem,
    StartInvestigationRequest,
    StructuredCaseContext,
)
from raic.drio.task_distributor import TaskDistributionEngine

__all__ = [
    "DRIOOrchestrator",
    "DRIOExecutionResult",
    "CaseUnderstandingEngine",
    "InvestigationPlanningEngine",
    "AgentSelectionEngine",
    "PlanPolicyValidator",
    "TaskDistributionEngine",
    "EvidenceCorrelationEngine",
    "resolve_authorized_permissions",
    "StructuredCaseContext",
    "EvidenceItemInput",
    "InvestigationObjective",
    "PlannedTaskSpec",
    "PolicyValidationResult",
    "ContradictionItem",
    "ReportFindingItem",
    "InvestigationReportEnvelope",
    "StartInvestigationRequest",
    "InvestigationReviewRequest",
]
