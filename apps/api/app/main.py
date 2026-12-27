"""FastAPI application factory for Workspace Ops Agent."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from apps.api.app.agent.gemini_model import GeminiAgentModel
from apps.api.app.agent.model import AgentModel, ScriptedFakeModel
from apps.api.app.api.auth_routes import router as auth_router
from apps.api.app.api.middleware import (
    RequestSizeLimitMiddleware,
    SlidingWindowRateLimiter,
    register_error_handlers,
)
from apps.api.app.api.routes import router as core_router
from apps.api.app.api.runs_routes import router as runs_router
from apps.api.app.auth.oauth import GoogleOAuthClient, RealGoogleOAuthClient
from apps.api.app.config import Settings, get_settings
from apps.api.app.connectors.base import CalendarConnector, GmailConnector, SheetsConnector
from apps.api.app.connectors.fakes import (
    FakeCalendarConnector,
    FakeGmailConnector,
    FakeSheetsConnector,
)
from apps.api.app.db.session import create_db_engine, create_session_factory
from apps.api.app.logging_config import configure_logging
from apps.api.app.safety.policy import PolicyConfig


def _build_default_model(settings: Settings) -> AgentModel:
    if settings.llm_provider == "gemini" and settings.llm_api_key:
        return GeminiAgentModel(
            api_key=settings.llm_api_key,
            model_name=settings.llm_model,
        )
    return ScriptedFakeModel([])


def create_app(
    *,
    settings: Settings | None = None,
    oauth_client: GoogleOAuthClient | None = None,
    agent_model: AgentModel | None = None,
    sheets_connector: SheetsConnector | None = None,
    gmail_connector: GmailConnector | None = None,
    calendar_connector: CalendarConnector | None = None,
    policy_config: PolicyConfig | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    configure_logging()
    runtime_settings = settings or get_settings()

    app = FastAPI(
        title="Workspace Ops Agent API",
        version="0.3.0",
        docs_url="/docs" if runtime_settings.app_env != "production" else None,
        redoc_url=None,
    )

    engine = create_db_engine(runtime_settings.database_url)
    app.state.settings = runtime_settings
    app.state.db_engine = engine
    app.state.session_factory = create_session_factory(engine)
    app.state.oauth_client = oauth_client or RealGoogleOAuthClient(
        client_id=runtime_settings.google_client_id,
        client_secret=runtime_settings.google_client_secret,
    )
    resolved_model = agent_model or _build_default_model(runtime_settings)
    app.state.agent_model = resolved_model
    app.state.llm_mode = "live" if isinstance(resolved_model, GeminiAgentModel) else "demo"
    # Use each user's real decrypted Google tokens ONLY when running live Gemini without
    # explicitly injected fake connectors (so tests never touch real Google APIs).
    connectors_injected = any(
        c is not None for c in (sheets_connector, gmail_connector, calendar_connector)
    )
    app.state.use_user_google_connectors = app.state.llm_mode == "live" and not connectors_injected
    app.state.sheets_connector = sheets_connector or FakeSheetsConnector()
    app.state.gmail_connector = gmail_connector or FakeGmailConnector()
    app.state.calendar_connector = calendar_connector or FakeCalendarConnector()
    app.state.policy_config = policy_config or PolicyConfig(
        allowed_domains=runtime_settings.allowed_recipient_domains,
        max_recipients=runtime_settings.policy_max_recipients,
        daily_send_cap=runtime_settings.policy_daily_send_cap,
    )
    app.state.rate_limiter = SlidingWindowRateLimiter(
        max_requests=runtime_settings.rate_limit_per_minute
    )

    register_error_handlers(app)
    app.add_middleware(RequestSizeLimitMiddleware, max_bytes=runtime_settings.max_request_bytes)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=runtime_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token", "Last-Event-ID"],
    )

    app.include_router(core_router)
    app.include_router(auth_router)
    app.include_router(runs_router)
    return app


app = create_app()
