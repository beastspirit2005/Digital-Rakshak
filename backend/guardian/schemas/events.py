"""
Guardian Event Envelopes & Health Signal Schemas
=================================================
Every piece of data flowing between Guardian engines, the coordinator,
and the event bus is wrapped in one of these typed Pydantic v2 models.

This guarantees that:
  1. No untyped dicts cross engine boundaries.
  2. Every event carries a correlation_id for distributed tracing.
  3. Severity and autonomy level are always validated against known values.
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


# ── Shared enums (string literals for JSON-safe serialisation) ───────────────

VALID_SEVERITIES   = {"P0", "P1", "P2", "P3", "P4"}
VALID_EVENT_TYPES  = {"SIGNAL", "INCIDENT_OPEN", "DIAGNOSIS", "PROPOSAL",
                      "APPROVAL", "REJECTION", "ACTION", "VERIFY_PASS",
                      "VERIFY_FAIL", "ESCALATION", "RESOLVED", "NOTE"}
VALID_AUTONOMY     = {"L0", "L1", "L2", "L3"}


# ── Core Envelope ─────────────────────────────────────────────────────────────

class GuardianEventEnvelope(BaseModel):
    """
    Standard typed wrapper for every event emitted within the Guardian system.
    Used for internal engine communication, the event bus, and audit logging.
    """

    event_id:       str = Field(default_factory=lambda: str(uuid.uuid4()))
    correlation_id: str = Field(..., description="Distributed trace correlation ID")
    incident_id:    Optional[str] = Field(None, description="Guardian incident UUID if associated")
    engine_name:    str = Field(..., description="Name of the originating Guardian engine")
    event_type:     str = Field(..., description="SIGNAL|INCIDENT_OPEN|DIAGNOSIS|PROPOSAL|ACTION|VERIFY_*|ESCALATION|RESOLVED|NOTE")
    severity:       str = Field(..., description="P0|P1|P2|P3|P4")
    autonomy_level: str = Field("L0", description="L0|L1|L2|L3")
    timestamp:      str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    payload:        Dict[str, Any] = Field(default_factory=dict)

    @field_validator("severity")
    @classmethod
    def validate_severity(cls, v: str) -> str:
        if v not in VALID_SEVERITIES:
            raise ValueError(f"severity must be one of {VALID_SEVERITIES}, got {v!r}")
        return v

    @field_validator("event_type")
    @classmethod
    def validate_event_type(cls, v: str) -> str:
        if v not in VALID_EVENT_TYPES:
            raise ValueError(f"event_type must be one of {VALID_EVENT_TYPES}, got {v!r}")
        return v

    @field_validator("autonomy_level")
    @classmethod
    def validate_autonomy(cls, v: str) -> str:
        if v not in VALID_AUTONOMY:
            raise ValueError(f"autonomy_level must be one of {VALID_AUTONOMY}, got {v!r}")
        return v

    model_config = {"frozen": True}


# ── Health Signal ─────────────────────────────────────────────────────────────

class SubsystemStatus(BaseModel):
    """Health status of a single monitored subsystem."""

    subsystem:        str
    status:           str                        # HEALTHY | DEGRADED | DOWN | UNKNOWN
    latency_ms:       Optional[float] = None
    error_message:    Optional[str]   = None
    metrics:          Dict[str, Any]  = Field(default_factory=dict)
    checked_at:       str             = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class PlatformPulseSnapshot(BaseModel):
    """
    Top-level platform health snapshot produced by the Sentinel engine
    at the end of each observation cycle.
    Served by GET /api/v1/guardian/pulse.
    """

    snapshot_id:          str = Field(default_factory=lambda: str(uuid.uuid4()))
    overall_status:       str                            # HEALTHY | DEGRADED | CRITICAL | UNKNOWN
    subsystems:           List[SubsystemStatus] = Field(default_factory=list)
    active_incident_count: int = 0
    p0_count:             int = 0
    p1_count:             int = 0
    generated_at:         str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


# ── Incident API Schemas ──────────────────────────────────────────────────────

class IncidentSummary(BaseModel):
    """Condensed incident record for list views."""

    id:                str
    incident_number:   int
    title:             str
    severity:          str
    status:            str
    source_engine:     Optional[str]
    affected_subsystems: List[str] = Field(default_factory=list)
    detected_at:       str
    resolved_at:       Optional[str] = None

    model_config = {"from_attributes": True}


class IncidentTimelineEntry(BaseModel):
    """Single entry in an incident's hash-chained event log."""

    id:            str
    event_type:    str
    engine_name:   Optional[str]
    actor:         Optional[str]
    payload:       Dict[str, Any]
    previous_hash: str
    event_hash:    str
    created_at:    str

    model_config = {"from_attributes": True}


class IncidentDetail(BaseModel):
    """Full incident record including hash-chained timeline."""

    id:                     str
    incident_number:        int
    title:                  str
    description:            Optional[str]
    severity:               str
    status:                 str
    source_engine:          Optional[str]
    affected_subsystems:    List[str]
    affected_workflows:     List[str]
    root_cause_hypothesis:  Optional[str]
    confidence_score:       float
    initial_telemetry:      Dict[str, Any]
    detected_at:            str
    resolved_at:            Optional[str]
    escalated_at:           Optional[str]
    timeline:               List[IncidentTimelineEntry] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class ManualIncidentRequest(BaseModel):
    """Request body for admin-initiated manual incident creation."""

    title:               str = Field(..., min_length=5, max_length=255)
    description:         Optional[str] = None
    severity:            str = Field("P2")
    affected_subsystems: List[str] = Field(default_factory=list)
    notes:               Optional[str] = None

    @field_validator("severity")
    @classmethod
    def validate_severity(cls, v: str) -> str:
        if v not in VALID_SEVERITIES:
            raise ValueError(f"severity must be one of {VALID_SEVERITIES}")
        return v


# ── Recovery Plan API Schemas ─────────────────────────────────────────────────

class RecoveryPlanSummary(BaseModel):
    id:                 str
    incident_id:        str
    proposed_by_engine: str
    action_type:        str
    action_description: Optional[str]
    risk_level:         str
    requires_approval:  bool
    status:             str
    created_at:         str

    model_config = {"from_attributes": True}


class ApprovalRequest(BaseModel):
    """Request body for approving a recovery plan."""
    notes: Optional[str] = None


class RejectionRequest(BaseModel):
    """Request body for rejecting a recovery plan."""
    reason: str = Field(..., min_length=5, max_length=500)


# ── Settings API Schemas ──────────────────────────────────────────────────────

class EngineAutonomyUpdate(BaseModel):
    """PATCH body to change an engine's autonomy level."""
    engine_name:    str
    autonomy_level: str
    reason:         Optional[str] = Field(None, max_length=500)

    @field_validator("autonomy_level")
    @classmethod
    def validate_autonomy(cls, v: str) -> str:
        if v not in VALID_AUTONOMY:
            raise ValueError(f"autonomy_level must be one of {VALID_AUTONOMY}")
        return v


class GuardianSettingsResponse(BaseModel):
    observation_interval_seconds:   int
    heartbeat_timeout_seconds:      int
    default_autonomy_level:         str
    max_auto_retries:               int
    cooldown_minutes:               int
    escalation_timeout_minutes:     int
