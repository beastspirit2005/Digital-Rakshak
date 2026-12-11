import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Index, String
from sqlalchemy.dialects.postgresql import JSONB, UUID

from guardian_app.db.session import Base


class EngineStatus(str, enum.Enum):
    REGISTERED = "REGISTERED"
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"
    FAILED = "FAILED"


class EngineHealthStatus(str, enum.Enum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"


class AutonomyLevel(str, enum.Enum):
    L0 = "L0"
    L1 = "L1"
    L2 = "L2"
    L3 = "L3"


class GuardianEngine(Base):
    __tablename__ = "guardian_engines"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    engine_name = Column(String(100), unique=True, nullable=False, index=True)
    version = Column(String(20), nullable=False, default="1.0.0")
    description = Column(String(500), nullable=True)

    status = Column(String(30), nullable=False, default=EngineStatus.REGISTERED.value)
    autonomy_level = Column(String(5), nullable=False, default=AutonomyLevel.L0.value)
    health_status = Column(String(30), nullable=False, default=EngineHealthStatus.UNKNOWN.value)
    last_heartbeat = Column(DateTime(timezone=True), nullable=True)

    configuration = Column(JSONB, nullable=False, default=dict, server_default="{}")
    registered_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        Index("ix_guardian_engines_status", "status"),
        Index("ix_guardian_engines_autonomy", "autonomy_level"),
    )
