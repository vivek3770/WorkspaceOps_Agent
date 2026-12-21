"""FastAPI application factory for Workspace Ops Agent."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from apps.api.app.api.auth_routes import router as auth_router
from apps.api.app.api.routes import router as core_router
from apps.api.app.auth.oauth import GoogleOAuthClient, RealGoogleOAuthClient
from apps.api.app.config import Settings, get_settings
from apps.api.app.db.session import create_db_engine, create_session_factory
from apps.api.app.logging_config import configure_logging


def create_app(
    *,
    settings: Settings | None = None,
    oauth_client: GoogleOAuthClient | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    configure_logging()
    runtime_settings = settings or get_settings()

    app = FastAPI(
        title="Workspace Ops Agent API",
        version="0.1.0",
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

    app.add_middleware(
        CORSMiddleware,
        allow_origins=runtime_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )

    app.include_router(core_router)
    app.include_router(auth_router)
    return app


app = create_app()
