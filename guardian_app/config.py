"""
Standalone Guardian Configuration
==================================
All settings are loaded independently from environment variables / `.env`.
Zero dependency on DigitalRakshak core configuration.
"""

from __future__ import annotations

import os
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class GuardianSettings(BaseSettings):
    ENVIRONMENT: str = "production" if os.environ.get("VERCEL") == "1" else "development"

    # Dedicated Guardian Persistence
    GUARDIAN_DATABASE_URL: str = "postgresql+asyncpg://guardian_admin:guardian_dev_pass@localhost:5455/digital_rakshak_guardian"
    GUARDIAN_REDIS_URL: str = "redis://localhost:6380/0"

    # Feature & Safety Gates
    GUARDIAN_ENABLED: bool = True
    GUARDIAN_CHAOS_ENABLED: bool = False
    GUARDIAN_CERTIFIED: bool = False
    GUARDIAN_CERTIFICATION_REF: Optional[str] = None
    GUARDIAN_DEFAULT_AUTONOMY_LEVEL: str = "L0"

    # Observation & Anti-Flapping Limits
    GUARDIAN_OBSERVATION_INTERVAL_SECONDS: int = 30
    GUARDIAN_HEARTBEAT_TIMEOUT_SECONDS: int = 90
    GUARDIAN_METRICS_RETENTION_DAYS: int = 90
    GUARDIAN_MAX_AUTO_RETRIES: int = 3
    GUARDIAN_COOLDOWN_MINUTES: int = 15
    GUARDIAN_MAX_BLAST_RADIUS_SUBSYSTEMS: int = 3

    # Escalation
    GUARDIAN_ESCALATION_TIMEOUT_MINUTES: int = 10
    GUARDIAN_ADMIN_ALERT_EMAIL: Optional[str] = None

    # Platform Bridge & Service-to-Service HMAC Auth
    PLATFORM_BASE_URL: str = "http://localhost:8000/v1"
    GUARDIAN_SERVICE_KEY_ID: str = "v1"
    GUARDIAN_SERVICE_SECRETS: Optional[str] = None

    # Cron & Single-Use Token Secrets (fail closed if missing/weak in prod)
    GUARDIAN_CRON_SECRET: Optional[str] = None
    GUARDIAN_APPROVAL_TOKEN_SECRET: Optional[str] = None

    model_config = SettingsConfigDict(
        env_file=[
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"),
            ".env",
        ],
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


guardian_settings = GuardianSettings()
