"""Standalone Guardian FastAPI Application."""

from __future__ import annotations

from datetime import datetime, timezone
from fastapi import FastAPI

from guardian_app.api.cron import guardian_cron_router
from guardian_app.api.routes import guardian_router
from guardian_app.config import guardian_settings

app = FastAPI(
    title="Digital Rakshak Guardian Control Plane",
    version="2.0.0",
)


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "service": "digital-rakshak-guardian",
        "certified": guardian_settings.GUARDIAN_CERTIFIED,
        "default_autonomy": guardian_settings.GUARDIAN_DEFAULT_AUTONOMY_LEVEL,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


app.include_router(guardian_router)
app.include_router(guardian_cron_router)
