"""
Guardian Engine Registry Model
================================
Tracks every Guardian engine that has registered with the coordinator.
One row per engine; updated on each heartbeat.
"""

import uuid
import enum
from datetime import datetime, timezone

from sqlalchemy import Column, String, DateTime, Index
from sqlalchemy.dialects.postgresql import UUID, JSONB

from infrastructure.db.session import Base


class EngineStatus(str, enum.Enum):
    REGISTERED = "REGISTERED"
    ACTIVE      = "ACTIVE"
    DISABLED    = "DISABLED"
    FAILED      = "FAILED"


class EngineHealthStatus(str, enum.Enum):
    HEALTHY  = "HEALTHY"
    DEGRADED = "DEGRADED"
    CRITICAL = "CRITICAL"
    UNKNOWN  = "UNKNOWN"


class AutonomyLevel(str, enum.Enum):
    L0 = "L0"   # Observe only — no actions
    L1 = "L1"   # Recommend — emit proposals, never execute
    L2 = "L2"   # Controlled recovery — execute pre-approved low-risk actions
    L3 = "L3"   # Governed intervention — execute with human approval gate


class GuardianEngine(Base):
    """
    Registry record for a Guardian specialised engine.

    Every engine that participates in the O-U-C-A-V-I lifecycle must register
    an entry here. The coordinator reads autonomy_level from this table before
    permitting any action — no engine bypasses this gate.
    """

    __tablename__ = "guardian_engines"

    id            = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    engine_name   = Column(String(100), unique=True, nullable=False, index=True)
    version       = Column(String(20),  nullable=False, default="1.0.0")
    description   = Column(String(500), nullable=True)

    # Operational state
    status         = Column(String(30), nullable=False, default=EngineStatus.REGISTERED.value)
    autonomy_level = Column(String(5),  nullable=False, default=AutonomyLevel.L0.value)
    health_status  = Column(String(30), nullable=False, default=EngineHealthStatus.UNKNOWN.value)
    last_heartbeat = Column(DateTime(timezone=True), nullable=True)

    # JSON bag for engine-specific metadata (e.g. thresholds, capability list)
    configuration  = Column(JSONB, nullable=False, default=dict, server_default="{}")

    registered_at  = Column(DateTime(timezone=True), nullable=False,
                            default=lambda: datetime.now(timezone.utc))
    updated_at     = Column(DateTime(timezone=True), nullable=False,
                            default=lambda: datetime.now(timezone.utc),
                            onupdate=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        Index("ix_guardian_engines_status", "status"),
        Index("ix_guardian_engines_autonomy", "autonomy_level"),
    )

    def __repr__(self) -> str:
        return (
            f"<GuardianEngine name={self.engine_name!r} "
            f"status={self.status} autonomy={self.autonomy_level}>"
        )
