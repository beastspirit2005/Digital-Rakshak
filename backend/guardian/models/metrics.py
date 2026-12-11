"""
Guardian Time-Series Metrics Model
=====================================
Lightweight append-only table for storing continuous health metrics from
all 10 Guardian engines and monitored subsystems.

Rows are written every observation cycle. The TTL cleanup job
(triggered by Guardian itself in IMPROVE phase) prunes rows older than
guardian_settings.GUARDIAN_METRICS_RETENTION_DAYS (default 90 days).
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, String, DateTime, Float, Index
from sqlalchemy.dialects.postgresql import UUID, JSONB

from infrastructure.db.session import Base


class GuardianMetric(Base):
    """
    Single time-series data point for a named metric of a named subsystem.

    Example rows:
        subsystem="postgres"  metric_name="pool_checked_out"  metric_value=12.0
        subsystem="redis"     metric_name="stream_lag"         metric_value=0.0
        subsystem="groq_api"  metric_name="latency_ms"         metric_value=320.5
    """

    __tablename__ = "guardian_metrics"

    id           = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    subsystem    = Column(String(100), nullable=False)
    metric_name  = Column(String(100), nullable=False)
    metric_value = Column(Float,       nullable=False)
    labels       = Column(JSONB, nullable=False, default=dict, server_default="{}")
    recorded_at  = Column(DateTime(timezone=True), nullable=False,
                          default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        # Primary query pattern: "give me all latency_ms for postgres in last 30 minutes"
        Index("ix_guardian_metrics_subsystem_metric_time",
              "subsystem", "metric_name", "recorded_at"),
        # TTL cleanup pattern: "delete all rows older than N days"
        Index("ix_guardian_metrics_recorded_at", "recorded_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<GuardianMetric subsystem={self.subsystem!r} "
            f"metric={self.metric_name!r} value={self.metric_value}>"
        )
