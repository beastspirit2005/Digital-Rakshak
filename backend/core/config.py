import os
import secrets
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

class Settings(BaseSettings):
    PROJECT_NAME: str = "Digital Rakshak"
    API_V1_STR: str = "/v1"
    
    # Database
    DATABASE_URL: str
    NEO4J_URI: str
    NEO4J_USER: str
    NEO4J_PASSWORD: str
    
    # Auth
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120
    
    # AI & Google Identity
    GROQ_API_KEY: Optional[str] = None
    GOOGLE_API_KEY: Optional[str] = None  # For Gemini Flash vision (free tier)
    GOOGLE_CLIENT_ID: Optional[str] = None  # Google Identity Services (Sign in with Google / One Tap)
    OLLAMA_HOST: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "llama3:8b"
    FORCE_LOCAL_INFERENCE: bool = False
    DEFAULT_AI_MODE: str = "groq"
    
    # Redis — used for real-time event streaming and guest scan rate-limiting
    # Local: redis://localhost:6379/0
    # Production (Upstash): rediss://<TOKEN>@<HOST>:6380
    REDIS_URL: str = "redis://localhost:6379/0"
    # Set to "true" to start background stream consumer worker process
    STREAM_CONSUMER_ENABLED: bool = False

    # SMTP
    SMTP_HOST: str
    SMTP_PORT: int
    SMTP_USER: str
    SMTP_PASSWORD: str
    SMTP_FROM_EMAIL: str
    SMTP_FROM_NAME: str
    ADMIN_EMAIL: str

    # Supabase / Hybrid Storage
    SUPABASE_URL: Optional[str] = None
    SUPABASE_KEY: Optional[str] = None
    LOCAL_FILE_ENCRYPTION_KEY: str
    UPLOAD_DIR: str = "/tmp/uploads" if os.environ.get("VERCEL") == "1" else "uploads"

    # Razorpay — Payment gateway (India UPI AutoPay + Cards)
    # Create account at https://dashboard.razorpay.com
    RAZORPAY_KEY_ID: Optional[str] = None
    RAZORPAY_KEY_SECRET: Optional[str] = None
    RAZORPAY_WEBHOOK_SECRET: Optional[str] = None

    # Outbox Scheduler & Hardening (V2.4)
    CRON_SECRET: Optional[str] = None
    EVIDENCE_CHECKPOINT_SIGNING_KEY: Optional[str] = None
    OUTBOX_BATCH_SIZE: int = 10
    OUTBOX_LEASE_SECONDS: int = 30
    OUTBOX_TIMEOUT_BUDGET_SECONDS: int = 25

    # Guardian Hybrid Control Plane Bridge & BFF Proxy
    GUARDIAN_BRIDGE_MODE: str = "legacy"  # legacy | shadow | proxy
    GUARDIAN_SERVICE_URL: Optional[str] = None
    GUARDIAN_SERVICE_KEY_ID: str = "v1"
    GUARDIAN_SERVICE_SECRETS: Optional[str] = None
    GUARDIAN_CERTIFIED: bool = False
    GUARDIAN_REMOTE_ACTIONS_ENABLED: bool = False

    # Observability & Monitoring (V2.4)
    SENTRY_DSN: Optional[str] = None
    ENVIRONMENT: str = "production" if os.environ.get("VERCEL") == "1" else "development"
    RELEASE_VERSION: str = "v2.4.0"

    # Domain & Remote Address Routing
    FRONTEND_URL: str = "https://rakshak-backend.vercel.app"
    BACKEND_URL: str = "https://rakshak-backend.vercel.app/api" 

    _base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    model_config = SettingsConfigDict(
        env_file=[
            os.path.join(_base_dir, ".env"),
            ".env",
        ],
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @model_validator(mode="after")
    def _ensure_non_prod_ephemeral_cron_secret(self) -> "Settings":
        """
        Never ship a static default CRON_SECRET in source control.
        Production requires an explicit CRON_SECRET (>=16 chars) from the environment.
        Local development/test generates an ephemeral per-process secret if unset.
        """
        is_prod = self.ENVIRONMENT == "production" or os.environ.get("VERCEL") == "1"
        if not is_prod and not self.CRON_SECRET:
            self.CRON_SECRET = secrets.token_urlsafe(32)
        return self

settings = Settings()
