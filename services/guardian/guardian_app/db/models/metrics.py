import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Float, Index, String
from sqlalchemy.dialects.postgresql import JSONB, UUID

from guardian_app.db.session import Base


class GuardianMetric(Base):
    __tablename__ = "guardian_metrics"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    subsystem = Column(String(100), nullable=False)
    metric_name = Column(String(100), nullable=False)
    metric_value = Column(Float, nullable=False)
    labels = Column(JSONB, nullable=False, default=dict, server_default="{}")
    recorded_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        Index("ix_guardian_metrics_subsystem_metric_time", "subsystem", "metric_name", "recorded_at"),
        Index("ix_guardian_metrics_recorded_at", "recorded_at"),
    )
