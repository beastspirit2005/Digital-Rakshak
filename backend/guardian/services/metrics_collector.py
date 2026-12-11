"""
Guardian Metrics Collector Service
===================================
Provides time-series ingestion, aggregation, latency percentile computation,
and retention pruning (TTL cleanup) for the `guardian_metrics` table.
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import select, func, delete
from sqlalchemy.ext.asyncio import AsyncSession

from guardian.config import guardian_settings
from guardian.models.metrics import GuardianMetric

logger = logging.getLogger(__name__)


class MetricsCollectorService:
    """Service for querying and managing platform telemetry metrics."""

    @staticmethod
    async def record_metric(
        db: AsyncSession,
        subsystem: str,
        metric_name: str,
        metric_value: float,
        labels: Optional[Dict[str, Any]] = None,
    ) -> GuardianMetric:
        """Appends a new metric data point."""
        entry = GuardianMetric(
            subsystem=subsystem.lower(),
            metric_name=metric_name,
            metric_value=float(metric_value),
            labels=labels or {},
        )
        db.add(entry)
        await db.commit()
        return entry

    @staticmethod
    async def get_subsystem_summary(
        db: AsyncSession,
        subsystem: str,
        hours: int = 24,
    ) -> Dict[str, Any]:
        """Calculates min, max, avg, and sample count for all metrics of a subsystem."""
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        stmt = (
            select(
                GuardianMetric.metric_name,
                func.count(GuardianMetric.id).label("count"),
                func.avg(GuardianMetric.metric_value).label("avg"),
                func.min(GuardianMetric.metric_value).label("min"),
                func.max(GuardianMetric.metric_value).label("max"),
            )
            .where(
                GuardianMetric.subsystem == subsystem.lower(),
                GuardianMetric.recorded_at >= since,
            )
            .group_by(GuardianMetric.metric_name)
        )
        res = await db.execute(stmt)
        rows = res.all()

        summary: Dict[str, Any] = {}
        for row in rows:
            summary[row.metric_name] = {
                "count": row.count,
                "avg": round(float(row.avg), 2) if row.avg is not None else 0.0,
                "min": round(float(row.min), 2) if row.min is not None else 0.0,
                "max": round(float(row.max), 2) if row.max is not None else 0.0,
            }
        return summary

    @staticmethod
    async def prune_expired_metrics(db: AsyncSession) -> int:
        """Deletes metrics older than retention policy (default 90 days)."""
        retention_days = guardian_settings.GUARDIAN_METRICS_RETENTION_DAYS
        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)

        stmt = delete(GuardianMetric).where(GuardianMetric.recorded_at < cutoff)
        res = await db.execute(stmt)
        await db.commit()
        deleted = res.rowcount or 0
        if deleted > 0:
            logger.info(f"Guardian: Pruned {deleted} expired telemetry metrics older than {retention_days} days.")
        return deleted
