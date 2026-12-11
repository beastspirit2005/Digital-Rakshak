"""Standalone Guardian Serverless Cron Endpoint."""

from __future__ import annotations

import hmac
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from guardian_app.config import guardian_settings
from guardian_app.core.coordinator import get_guardian_coordinator
from guardian_app.db.session import get_db
from guardian_app.schemas.events import PlatformPulseSnapshot

logger = logging.getLogger(__name__)
guardian_cron_router = APIRouter(prefix="/v1/guardian/cron", tags=["Guardian Cron"])

LEGACY_INSECURE_CRON_SECRET = "dr_guardian_cron_secret_v1"


def verify_cron_secret(
    x_guardian_cron_secret: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
) -> None:
    secret = (getattr(guardian_settings, "GUARDIAN_CRON_SECRET", None) or "").strip()
    if not secret or secret == LEGACY_INSECURE_CRON_SECRET or len(secret) < 16:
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
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized cron invocation")


@guardian_cron_router.post("/observe", response_model=PlatformPulseSnapshot)
async def trigger_cron_observation(
    db: AsyncSession = Depends(get_db),
    _: None = Depends(verify_cron_secret),
):
    return await get_guardian_coordinator().run_observation_cycle(db)
