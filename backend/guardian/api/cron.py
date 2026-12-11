"""
Guardian Serverless Cron Endpoints
====================================
HTTP endpoints triggered by Vercel Cron Jobs (or any external scheduler) to run
periodic Guardian resilience cycles in environments where background worker daemons
cannot run continuously.

Secured via `X-Guardian-Cron-Secret` header or `Authorization: Bearer <secret>`.
"""

import hashlib
import hmac
import logging
import os
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from infrastructure.db.session import get_db
from guardian.config import guardian_settings
from guardian.core.coordinator import get_guardian_coordinator
from guardian.schemas.events import PlatformPulseSnapshot

logger = logging.getLogger(__name__)

guardian_cron_router = APIRouter(prefix="/cron", tags=["Guardian Serverless Cron"])

_LEGACY_CRON_SECRET_SHA256 = "1c954868b1642e838159e0e7d123f2df0f677ff55014b8dafc40c19bd27c183b"


def verify_cron_secret(
    x_guardian_cron_secret: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
) -> None:
    """Verifies that the incoming request has the authorized cron secret using constant-time compare."""
    secret = (getattr(guardian_settings, "GUARDIAN_CRON_SECRET", None) or "").strip()
    is_legacy = bool(secret) and hashlib.sha256(secret.encode("utf-8")).hexdigest() == _LEGACY_CRON_SECRET_SHA256
    if not secret or is_legacy or len(secret) < 16:
        logger.error("GUARDIAN_CRON_SECRET is missing, insecure, or under 16 chars; failing closed.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Guardian cron endpoint is not securely configured.",
        )

    provided: Optional[str] = None
    if isinstance(x_guardian_cron_secret, str) and x_guardian_cron_secret.strip():
        provided = x_guardian_cron_secret.strip()
    elif isinstance(authorization, str):
        parts = authorization.split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
            provided = parts[1].strip()

    if provided and hmac.compare_digest(provided, secret):
        return

    logger.warning("Unauthorized Guardian cron attempt rejected.")
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Unauthorized cron invocation: invalid or missing secret",
    )


@guardian_cron_router.post("/observe", response_model=PlatformPulseSnapshot)
async def trigger_cron_observation(
    db: AsyncSession = Depends(get_db),
    _: None = Depends(verify_cron_secret),
):
    """
    Triggers one complete Guardian resilience cycle:
    OBSERVE → UNDERSTAND → COORDINATE → ACT → VERIFY → IMPROVE
    """
    coordinator = get_guardian_coordinator()
    pulse = await coordinator.run_observation_cycle(db)
    return pulse
