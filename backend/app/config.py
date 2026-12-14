"""Application settings. All secrets come from environment variables (see .env.example)."""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"  # development | test | production
    app_name: str = "VyaparAI"
    api_prefix: str = "/api"

    database_url: str = "postgresql+psycopg://vyapar:vyapar@localhost:5432/vyaparai"
    redis_url: str | None = "redis://localhost:6379/0"

    # Auth
    jwt_secret: str = Field(default="dev-only-change-me-please-32-bytes-min", min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    file_link_seconds: int = 300
    require_email_verification: bool = False
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    reset_token_minutes: int = 30
    cookie_secure: bool = False

    # HTTP
    cors_origins: list[str] = ["http://localhost:5173"]
    max_request_bytes: int = 15 * 1024 * 1024
    rate_limit_auth_per_minute: int = 10
    rate_limit_default_per_minute: int = 240

    # Files
    max_upload_bytes: int = 10 * 1024 * 1024
    storage_backend: str = "local"  # local | s3
    storage_local_dir: str = "./storage_private"
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    s3_region: str | None = None
    clamav_host: str | None = None
    clamav_port: int = 3310

    # Background jobs: when false, jobs run in an in-process thread (dev/test convenience)
    use_celery: bool = False

    # AI
    llm_provider: str = "gemini"  # gemini | openai | anthropic | ollama | rules
    llm_model: str | None = None
    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    ollama_url: str = "http://localhost:11434"
    llm_timeout_seconds: int = 60
    ocr_engine: str = "auto"  # auto | paddle | pdftext

    # Email: "console" prints to the server log (dev); "smtp" sends for real
    email_backend: str = "console"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_starttls: bool = True
    smtp_use_ssl: bool = False
    email_from: str = "VyaparAI <no-reply@localhost>"
    app_base_url: str = "http://localhost:5173"

    # Two-factor login. If unset, a key is derived from JWT_SECRET (rotate both together).
    mfa_encryption_key: str | None = None
    mfa_issuer: str = "VyaparAI"

    # Billing webhook (P2 integration boundary)
    billing_webhook_secret: str | None = None

    # Demo
    demo_mode: bool = False

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.is_production and s.jwt_secret.startswith("dev-only"):
        raise RuntimeError("JWT_SECRET must be set in production")
    return s
