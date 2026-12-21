"""FastAPI dependencies for database sessions, authentication, and CSRF checks."""

from __future__ import annotations

import hmac
from collections.abc import Generator
from datetime import UTC, datetime

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from apps.api.app.auth.crypto import hash_secret
from apps.api.app.config import Settings
from apps.api.app.db.models import User, UserSession


def ensure_utc(dt: datetime) -> datetime:
    """Normalize SQLite naive datetimes back to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def get_settings_dep(request: Request) -> Settings:
    """Return runtime settings attached to the FastAPI app state."""
    return request.app.state.settings


def get_db(request: Request) -> Generator[Session]:
    """Yield a database session per request and always close it cleanly."""
    session_factory = request.app.state.session_factory
    db: Session = session_factory()
    try:
        yield db
    finally:
        db.close()


def get_current_session(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> UserSession:
    """Validate the HTTP-only session cookie against server-side session storage."""
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    token_hash = hash_secret(raw_token)
    session = db.query(UserSession).filter_by(session_token_hash=token_hash).first()
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session",
        )

    if ensure_utc(session.expires_at) <= datetime.now(UTC):
        db.delete(session)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired",
        )

    return session


def get_current_user(
    session: UserSession = Depends(get_current_session),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> User:
    """Return the authenticated User owning the current session."""
    user = db.query(User).filter_by(id=session.user_id).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    return user


def require_csrf(
    request: Request,
    session: UserSession = Depends(get_current_session),  # noqa: B008
) -> UserSession:
    """Verify X-CSRF-Token matches the session's CSRF token using constant-time compare."""
    header_token = request.headers.get("X-CSRF-Token")
    if not header_token or not hmac.compare_digest(header_token, session.csrf_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing or invalid CSRF token",
        )
    return session
