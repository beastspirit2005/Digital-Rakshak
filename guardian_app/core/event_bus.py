"""Guardian Independent Event Bus (Redis Streams + Ring Buffer)."""

from __future__ import annotations

import collections
import json
import logging
import time
from typing import Any, Callable, Coroutine, List, Optional

from guardian_app.config import guardian_settings
from guardian_app.schemas.events import GuardianEventEnvelope

GUARDIAN_STREAM_NAME = "dr:guardian:events"


class GuardianEventBus:
    def __init__(self, in_memory_maxlen: int = 1000) -> None:
        self._redis: Optional[Any] = None
        self._connected: bool = False
        self._last_connect_attempt: float = 0.0
        self._connect_cooldown: float = 30.0
        self._logger = logging.getLogger("guardian_app.core.event_bus")
        self._memory_buffer: collections.deque = collections.deque(maxlen=in_memory_maxlen)
        self._subscribers: List[Callable[[GuardianEventEnvelope], Coroutine[Any, Any, None]]] = []

    async def _get_redis(self) -> Optional[Any]:
        if self._connected and self._redis:
            return self._redis
        now = time.monotonic()
        if now - self._last_connect_attempt < self._connect_cooldown:
            return None
        self._last_connect_attempt = now
        try:
            import redis.asyncio as aioredis
            redis_url = getattr(guardian_settings, "GUARDIAN_REDIS_URL", None)
            if not redis_url:
                return None
            self._redis = aioredis.from_url(
                redis_url, decode_responses=True, socket_connect_timeout=2.0, socket_timeout=2.0
            )
            await self._redis.ping()
            self._connected = True
            return self._redis
        except Exception as exc:
            self._connected = False
            self._redis = None
            self._logger.debug("GuardianEventBus Redis unavailable (%s).", exc)
            return None

    def subscribe(self, callback: Callable[[GuardianEventEnvelope], Coroutine[Any, Any, None]]) -> None:
        self._subscribers.append(callback)

    async def publish(self, event: GuardianEventEnvelope) -> bool:
        self._memory_buffer.append(event)
        for cb in self._subscribers:
            try:
                await cb(event)
            except Exception as exc:
                self._logger.warning("Subscriber error: %s", exc)

        redis_client = await self._get_redis()
        if redis_client:
            try:
                await redis_client.xadd(
                    GUARDIAN_STREAM_NAME,
                    {
                        "event_id": event.event_id,
                        "correlation_id": event.correlation_id,
                        "incident_id": event.incident_id or "",
                        "engine_name": event.engine_name,
                        "event_type": event.event_type,
                        "severity": event.severity,
                        "autonomy_level": event.autonomy_level,
                        "timestamp": event.timestamp,
                        "payload": json.dumps(event.payload),
                    },
                    maxlen=50000,
                    approximate=True,
                )
                return True
            except Exception as exc:
                self._connected = False
                self._logger.warning("GuardianEventBus publish failed: %s", exc)
        return False
