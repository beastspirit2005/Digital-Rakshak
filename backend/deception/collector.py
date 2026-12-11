"""
DR-DAE Interaction Telemetry Collector & Defensive Session Limiter
================================================================
Records immutable hash-chained telemetry of hostile decoy interactions and
enforces strictly defensive per-session rate caps without counterattack.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from domain.models.deception import (
    DeceptionEnvironment,
    DeceptionInteraction,
    DeceptionResource,
)
from deception.isolation import passive_fingerprint_payload

GENESIS_INTERACTION_HASH = "0" * 64


class InteractionCollector:
    """Appends SHA-256 hash-chained decoy telemetry and tracks defensive sliding-window rates."""

    _local_rate_windows: Dict[str, List[float]] = defaultdict(list)

    @classmethod
    async def check_and_increment_rate_limit(
        cls,
        *,
        env_key: str,
        session_id: str,
        limit_per_minute: int,
    ) -> Tuple[bool, int]:
        """
        Defensive resource-limit check. Prefers Redis atomic INCR/EXPIRE;
        falls back cleanly to bounded in-process sliding window.
        Returns (allowed, current_count).
        """
        try:
            from infrastructure.event_bus.redis_streams import event_bus

            r_client = await event_bus._get_redis()
            if r_client is not None:
                bucket = int(time.time() // 60)
                rkey = f"dr:dae:rl:{env_key}:{session_id}:{bucket}"
                cnt = int(await r_client.incr(rkey))
                if cnt == 1:
                    await r_client.expire(rkey, 75)
                return cnt <= max(1, limit_per_minute), cnt
        except Exception:
            pass

        now = time.monotonic()
        key = f"{env_key}:{session_id}"
        window = [ts for ts in cls._local_rate_windows[key] if (now - ts) < 60.0]
        window.append(now)
        cls._local_rate_windows[key] = window[-200:]
        return len(window) <= max(1, limit_per_minute), len(window)

    @staticmethod
    def _compute_interaction_hash(
        *,
        prev_hash: str,
        env_id: uuid.UUID,
        session_identifier: str,
        sequence_number: int,
        http_method: str,
        endpoint_path: str,
        payload_sha256: str,
        observed_iso: str,
    ) -> str:
        canonical = json.dumps(
            {
                "previous_hash": prev_hash,
                "environment_id": str(env_id),
                "session_identifier": session_identifier,
                "sequence_number": sequence_number,
                "http_method": http_method,
                "endpoint_path": endpoint_path,
                "payload_sha256": payload_sha256,
                "observed_at": observed_iso,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    async def record_interaction(
        cls,
        db: AsyncSession,
        *,
        environment: DeceptionEnvironment,
        resource: Optional[DeceptionResource],
        session_identifier: str,
        http_method: str,
        endpoint_path: str,
        attempted_resource: str,
        raw_payload: bytes,
        client_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
        request_metadata: Optional[Dict[str, Any]] = None,
        canary_triggered: bool = False,
    ) -> DeceptionInteraction:
        payload_sha256, safe_excerpt, truncated = passive_fingerprint_payload(raw_payload or b"")
        now_utc = datetime.now(timezone.utc)
        observed_iso = now_utc.isoformat()

        seq_count = int(
            (
                await db.execute(
                    select(func.count(DeceptionInteraction.id)).where(
                        DeceptionInteraction.environment_id == environment.id,
                        DeceptionInteraction.session_identifier == session_identifier,
                    )
                )
            ).scalar()
            or 0
        ) + 1

        last_row = (
            await db.execute(
                select(DeceptionInteraction.event_hash)
                .where(DeceptionInteraction.environment_id == environment.id)
                .order_by(desc(DeceptionInteraction.observed_at))
                .limit(1)
            )
        ).scalar_one_or_none()
        prev_hash = str(last_row or GENESIS_INTERACTION_HASH)

        ev_hash = cls._compute_interaction_hash(
            prev_hash=prev_hash,
            env_id=environment.id,
            session_identifier=session_identifier,
            sequence_number=seq_count,
            http_method=http_method.upper()[:16],
            endpoint_path=endpoint_path[:255],
            payload_sha256=payload_sha256,
            observed_iso=observed_iso,
        )

        ip_hash = hashlib.sha256(client_ip.encode("utf-8")).hexdigest() if client_ip else None
        meta = dict(request_metadata or {})
        meta["payload_truncated"] = truncated

        interaction = DeceptionInteraction(
            id=uuid.uuid4(),
            environment_id=environment.id,
            resource_id=resource.id if resource else None,
            session_identifier=session_identifier[:128],
            sequence_number=seq_count,
            source_ip_hash=ip_hash,
            network_indicator=client_ip[:128] if client_ip else None,
            user_agent=user_agent[:255] if user_agent else None,
            http_method=http_method.upper()[:16],
            endpoint_path=endpoint_path[:255],
            attempted_resource=attempted_resource[:255],
            payload_sha256=payload_sha256,
            sanitized_payload_excerpt=safe_excerpt,
            request_metadata=meta,
            canary_triggered=canary_triggered,
            previous_hash=prev_hash,
            event_hash=ev_hash,
            observed_at=now_utc,
        )
        db.add(interaction)
        if resource is not None:
            resource.hit_count = int(resource.hit_count or 0) + 1
        await db.flush()
        return interaction
