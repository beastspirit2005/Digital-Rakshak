"""
Guardian Configuration
======================
Pydantic-settings model for all Guardian operational parameters.
Loaded once at startup and injected throughout the Guardian subsystem.

All values are overridable via environment variables prefixed with GUARDIAN_.
"""

import os
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional


class GuardianSettings(BaseSettings):
    """
    Runtime configuration for Rakshak Guardian.
    Defaults are conservative: L0 autonomy, frequent observation, strict cooldowns.
    """

    # ── Feature Gate ─────────────────────────────────────────────────────────
    GUARDIAN_ENABLED: bool = True
    GUARDIAN_CHAOS_ENABLED: bool = False
    """
    Whether the chaos testing / failure injection harness is allowed to execute.
    MUST NEVER be enabled in production environments.
    """

    # ── Observation Loop ──────────────────────────────────────────────────────
    GUARDIAN_OBSERVATION_INTERVAL_SECONDS: int = 30
    """How often (seconds) the Sentinel observation cycle runs in daemon mode."""

    GUARDIAN_HEARTBEAT_TIMEOUT_SECONDS: int = 90
    """How many seconds of silence from a daemon/worker before it is considered MISSING."""

    GUARDIAN_METRICS_RETENTION_DAYS: int = 90
    """Maximum age (days) for guardian_metrics rows before TTL cleanup."""

    # ── Autonomy Policy ───────────────────────────────────────────────────────
    GUARDIAN_CERTIFIED: bool = False
    """
    Phase 0.5A certification gate. Guardian MUST remain strictly at L0 (Observe Only)
    and cannot execute recovery actions or elevate engine autonomy while False.
    """

    GUARDIAN_CERTIFICATION_REF: Optional[str] = None
    """Signed certification identifier recorded when Phase 0.5A sign-off is granted."""

    GUARDIAN_DEFAULT_AUTONOMY_LEVEL: str = "L0"
    """
    Starting autonomy level applied to all engines until explicitly overridden via admin UI.
    L0 = Observe only  |  L1 = Recommend  |  L2 = Controlled recovery  |  L3 = Governed intervention
    """

    GUARDIAN_MAX_AUTO_RETRIES: int = 3
    """Maximum automatic recovery attempts for any single action before requiring human escalation."""

    GUARDIAN_COOLDOWN_MINUTES: int = 15
    """Minimum elapsed time between repeated recovery attempts for the same subsystem."""

    GUARDIAN_CIRCUIT_BREAKER_THRESHOLD: int = 3
    """Consecutive failures before Guardian trips a protective circuit breaker for a subsystem."""

    # ── Escalation ────────────────────────────────────────────────────────────
    GUARDIAN_ESCALATION_TIMEOUT_MINUTES: int = 10
    """
    Time (minutes) before an unacknowledged P0/P1 incident auto-escalates
    from in-app alert to email notification.
    """

    GUARDIAN_P0_SMS_TIMEOUT_MINUTES: int = 20
    """Time (minutes) before a P0 incident triggers SMS to on-call contacts."""

    GUARDIAN_ADMIN_ALERT_EMAIL: Optional[str] = None
    """Primary email address for Guardian escalation alerts. Falls back to settings.ADMIN_EMAIL."""

    # ── Vercel Cron & Token Authentication ────────────────────────────────────
    GUARDIAN_CRON_SECRET: Optional[str] = None
    """
    Shared secret for authenticating Vercel Cron Job calls to the Guardian observe endpoint.
    Must be explicitly set in environment variables (fail-closed in production).
    """

    GUARDIAN_APPROVAL_TOKEN_SECRET: Optional[str] = None
    """
    HMAC-SHA256 signing secret for single-use Guardian approval_tokens.
    Must be explicitly set (>=16 chars) in production.
    """

    # ── Blast Radius Limits ───────────────────────────────────────────────────
    GUARDIAN_MAX_BLAST_RADIUS_SUBSYSTEMS: int = 3
    """
    Maximum number of subsystems that can be affected before an action requires
    L3 human approval, even if the risk level is LOW.
    """

    model_config = SettingsConfigDict(
        env_file=[
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"),
            ".env",
        ],
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


# ── Singleton instance ────────────────────────────────────────────────────────
guardian_settings = GuardianSettings()
