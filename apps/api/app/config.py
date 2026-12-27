"""Application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the FastAPI backend.

    Never hardcode secrets here — load them from `.env` locally or the host's
    secret manager (Render / Vercel) in staging and production.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "staging", "production"] = "development"
    database_url: str = "sqlite:///./workspace_ops_dev.db"

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/auth/google/callback"

    frontend_url: str = "http://localhost:3000"
    allowed_origins: str = ""

    session_secret: str = ""
    token_encryption_key: str = ""

    session_cookie_name: str = "session_id"
    csrf_cookie_name: str = "csrf_token"
    session_ttl_hours: int = Field(default=24, ge=1, le=720)
    oauth_flow_ttl_minutes: int = Field(default=10, ge=1, le=30)

    writes_disabled: bool = False
    rate_limit_per_minute: int = Field(default=60, ge=1, le=10_000)
    max_request_bytes: int = Field(default=64 * 1024, ge=64, le=10 * 1024 * 1024)

    # LLM settings (set LLM_PROVIDER=gemini + LLM_API_KEY in env / Render).
    llm_provider: Literal["fake", "placeholder", "gemini"] = "fake"
    llm_api_key: str = ""
    llm_model: str = "gemini-3.5-flash-lite"

    # Safety policy settings (comma-separated domains; blank = allow any valid email).
    policy_allowed_domains: str = ""
    policy_max_recipients: int = Field(default=5, ge=1, le=20)
    policy_daily_send_cap: int = Field(default=10, ge=1, le=500)

    @property
    def allowed_recipient_domains(self) -> tuple[str, ...]:
        """Return parsed lowercase domain allowlist tuple."""
        if not self.policy_allowed_domains.strip():
            return ()
        return tuple(d.strip().lower() for d in self.policy_allowed_domains.split(",") if d.strip())

    @property
    def is_secure_cookies(self) -> bool:
        """Require HTTPS-only cookies outside local development."""
        return self.app_env != "development"

    @property
    def cors_origins(self) -> list[str]:
        """Return explicit allowed browser origins (never wildcard with credentials)."""
        origins = [self.frontend_url.rstrip("/")]
        if self.allowed_origins.strip():
            for raw in self.allowed_origins.split(","):
                cleaned = raw.strip().rstrip("/")
                if cleaned and cleaned not in origins:
                    origins.append(cleaned)
        return origins


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings."""
    return Settings()
