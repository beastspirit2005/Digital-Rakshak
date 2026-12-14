from domain.models.user import User
from domain.models.case import Case
from domain.models.evidence import Evidence, ChainOfCustodyLog
from domain.models.threat_pattern import ThreatPattern
from domain.models.takedown import TakedownPolicy
from domain.models.scam_pattern import ScamPattern
from domain.models.support import SupportTicket
from domain.models.settings import PlatformSettings
from domain.models.help_message import HelpMessage
from infrastructure.db.knowledge import RegulatoryGuideline, MistakeCorrection, FraudPattern
from domain.models.audit_log import AIAuditLog
from domain.models.transaction import (
    Transaction,
    TransactionFeature,
    TransactionScore,
    TransactionDecision,
    DeviceProfile,
    BeneficiaryProfile,
    TransactionFeedback,
    PolicyRule,
    TransactionType,
    TransactionStatus,
    RiskBand,
    FrictionAction,
    FeedbackDecision,
)
# Multi-tenant B2B models
from domain.models.organization import (
    Organization,
    OrganizationMember,
    ApiKey,
    Subscription,
    UsageQuota,
    OrgTier,
    OrgMemberRole,
    MarketSegment,
    PlanCode,
    SubscriptionStatus,
)

# Investigator Connect & Directory models
from domain.models.case_assignment import CaseAssignment
from domain.models.case_event import CaseEvent
from domain.models.audit_event import AuditEvent
from domain.models.official_directory import OfficialLocation
from domain.models.chat_safety import (
    CaseMessage,
    SafetyReport,
    PreservedEvidencePackage,
)

# Bank-Specific Fraud Intelligence & Escalation models
from domain.models.bank import (
    BankRegistry,
    FinancialTransaction,
    BankEscalation,
    BankDeliveryAttempt,
    BankResponse,
    BankIntegrationType,
    EscalationRole,
    ApprovalTier,
    EscalationStatus,
    TransactionVerificationStatus,
    BankResponseActionType,
)

# Phase 2 Agent, Swarm, Task & Generic Outbox models
from domain.models.registry import (
    AgentDefinition,
    AgentVersion,
    AgentCapability,
    AgentDeployment,
    AgentHealthRecord,
    SwarmDefinition,
    SwarmVersion,
    SwarmMembership,
    SwarmDeployment,
    SwarmHealthRecord,
    InvestigationPlan,
    InvestigationTask,
    AgentExecution,
    AgentFinding,
    EvidenceReference,
    InvestigationReport,
    PlatformOutboxEvent,
)

# Phase 7 DR-DAE Defensive Deception models
from domain.models.deception import (
    DeceptionEnvironment,
    DeceptionResource,
    DeceptionInteraction,
    DeceptionIncident,
    ThreatIndicator,
)

# Phase 8 DR-VIS Voice Intelligence models
from domain.models.voice import (
    VoiceSession,
    ConversationTurn,
    VoiceAction,
    VoiceActionApproval,
    VoiceAuditEvent,
)

# Phase 10 Agent Evolution Framework models
from domain.models.evolution import (
    AgentEvaluationDataset,
    PlatformAgentReleaseRecord,
    PlatformAgentEvaluationRecord,
    AgentShadowComparisonLog,
)

# Pro & B2B Live Website/Tracker Shield models
from domain.models.pro_shield import (
    MonitoredTarget,
    MonitorAlert,
    ProCompanionToken,
    FamilyShieldMember,
)
