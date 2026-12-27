"""Google OAuth sign-in, callback, status, and logout endpoints."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from apps.api.app.auth.crypto import TokenCipher, generate_random_token, hash_secret
from apps.api.app.auth.dependencies import (
    ensure_utc,
    get_current_user,
    get_db,
    get_settings_dep,
    require_csrf,
)
from apps.api.app.auth.oauth import (
    GoogleOAuthClient,
    OAuthExchangeError,
    build_authorization_url,
    build_pkce_challenge,
    generate_pkce_verifier,
)
from apps.api.app.config import Settings
from apps.api.app.db.models import AuditEvent, OAuthFlow, OAuthToken, User, UserSession

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])


def _get_cipher(settings: Settings) -> TokenCipher:
    try:
        return TokenCipher(settings.token_encryption_key)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server encryption key is not configured",
        ) from exc


def _get_oauth_client(request: Request) -> GoogleOAuthClient:
    return request.app.state.oauth_client


@router.get("/google/login")
def google_login(
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> RedirectResponse:
    """Start Google OAuth 2.0 Authorization Code + PKCE flow."""
    if not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Google OAuth client ID is not configured",
        )

    cipher = _get_cipher(settings)
    state = generate_random_token(32)
    verifier = generate_pkce_verifier(64)
    challenge = build_pkce_challenge(verifier)

    flow = OAuthFlow(
        state_hash=hash_secret(state),
        encrypted_code_verifier=cipher.encrypt(verifier),
        expires_at=datetime.now(UTC) + timedelta(minutes=settings.oauth_flow_ttl_minutes),
    )
    db.add(flow)
    db.commit()

    auth_url = build_authorization_url(
        client_id=settings.google_client_id,
        redirect_uri=settings.google_redirect_uri,
        state=state,
        code_challenge=challenge,
    )
    logger.info("Starting Google OAuth login redirect")
    return RedirectResponse(url=auth_url, status_code=status.HTTP_302_FOUND)


@router.get("/google/callback")
def google_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> RedirectResponse:
    """Handle Google's redirect, store encrypted tokens, and issue an HTTP-only session."""
    if error:
        logger.warning("Google OAuth callback returned error parameter")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google sign-in was cancelled or denied",
        )
    if not code or not state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing OAuth code or state",
        )

    state_hash = hash_secret(state)
    flow = db.query(OAuthFlow).filter_by(state_hash=state_hash).first()
    if flow is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or already used OAuth state",
        )

    # Consume state immediately so it cannot be replayed.
    expires_at = ensure_utc(flow.expires_at)
    encrypted_verifier = flow.encrypted_code_verifier
    db.delete(flow)
    db.commit()

    if expires_at <= datetime.now(UTC):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OAuth login request expired; please try again",
        )

    cipher = _get_cipher(settings)
    code_verifier = cipher.decrypt(encrypted_verifier)
    oauth_client = _get_oauth_client(request)

    try:
        token_result = oauth_client.exchange_code(
            code=code,
            code_verifier=code_verifier,
            redirect_uri=settings.google_redirect_uri,
        )
        google_user = oauth_client.verify_id_token(token_result.id_token)
    except OAuthExchangeError as exc:
        logger.warning("OAuth token exchange or verification failed")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    user = db.query(User).filter_by(google_sub=google_user.sub).first()
    if user is None:
        user = User(
            google_sub=google_user.sub,
            email=google_user.email,
            display_name=google_user.display_name,
            avatar_url=google_user.avatar_url,
        )
        db.add(user)
        db.flush()
    else:
        user.email = google_user.email
        user.display_name = google_user.display_name
        user.avatar_url = google_user.avatar_url

    token_expires_at = datetime.now(UTC) + timedelta(seconds=token_result.expires_in)
    encrypted_access = cipher.encrypt(token_result.access_token)
    encrypted_refresh = (
        cipher.encrypt(token_result.refresh_token) if token_result.refresh_token else None
    )

    token_row = db.query(OAuthToken).filter_by(user_id=user.id).first()
    if token_row is None:
        token_row = OAuthToken(
            user_id=user.id,
            encrypted_access_token=encrypted_access,
            encrypted_refresh_token=encrypted_refresh,
            scopes=token_result.scope,
            expires_at=token_expires_at,
            needs_reconnect=False,
        )
        db.add(token_row)
    else:
        token_row.encrypted_access_token = encrypted_access
        if encrypted_refresh is not None:
            token_row.encrypted_refresh_token = encrypted_refresh
        token_row.scopes = token_result.scope
        token_row.expires_at = token_expires_at
        token_row.needs_reconnect = False

    raw_session_token = generate_random_token(32)
    csrf_token = generate_random_token(32)
    db.add(
        UserSession(
            session_token_hash=hash_secret(raw_session_token),
            user_id=user.id,
            csrf_token=csrf_token,
            expires_at=datetime.now(UTC) + timedelta(hours=settings.session_ttl_hours),
        )
    )
    db.add(
        AuditEvent(
            user_id=user.id,
            event_type="auth.sign_in",
            summary="User signed in with Google",
            metadata_json="{}",
        )
    )
    db.commit()

    logger.info("Google OAuth sign-in succeeded", extra={"user_id": user.id})
    response = RedirectResponse(url=settings.frontend_url, status_code=status.HTTP_302_FOUND)
    max_age = settings.session_ttl_hours * 3600
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_session_token,
        max_age=max_age,
        httponly=True,
        secure=settings.is_secure_cookies,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=max_age,
        httponly=False,
        secure=settings.is_secure_cookies,
        samesite="lax",
        path="/",
    )
    return response


@router.get("/status")
def auth_status(
    request: Request,
    user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Return connection, reconnect, and LLM mode status without ever exposing tokens."""
    token_row = db.query(OAuthToken).filter_by(user_id=user.id).first()
    llm_mode = getattr(request.app.state, "llm_mode", "demo")
    llm_model = (
        request.app.state.settings.llm_model if llm_mode == "live" else "scripted-fake-model"
    )
    if token_row is None:
        return {
            "connected": False,
            "needs_reconnect": True,
            "token_expires_at": None,
            "scopes": [],
            "llm_mode": llm_mode,
            "llm_model": llm_model,
        }

    return {
        "connected": True,
        "needs_reconnect": bool(token_row.needs_reconnect),
        "token_expires_at": ensure_utc(token_row.expires_at).isoformat(),
        "scopes": token_row.scopes.split() if token_row.scopes else [],
        "llm_mode": llm_mode,
        "llm_model": llm_model,
    }


@router.post("/logout")
def logout(
    response: Response,
    session: UserSession = Depends(require_csrf),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> dict[str, str]:
    """Invalidate the current server-side session and clear auth cookies."""
    user_id = session.user_id
    db.delete(session)
    db.add(
        AuditEvent(
            user_id=user_id,
            event_type="auth.sign_out",
            summary="User signed out",
            metadata_json="{}",
        )
    )
    db.commit()

    response.delete_cookie(key=settings.session_cookie_name, path="/")
    response.delete_cookie(key=settings.csrf_cookie_name, path="/")
    logger.info("User signed out", extra={"user_id": user_id})
    return {"status": "signed_out"}
