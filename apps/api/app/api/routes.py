"""Core API routes for health, current user, conversations, and audit events."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from apps.api.app.auth.dependencies import ensure_utc, get_current_session, get_current_user, get_db
from apps.api.app.db.models import AuditEvent, Conversation, OAuthToken, User, UserSession

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/health", tags=["system"])
def health(request: Request) -> JSONResponse:
    """Return 200 when the database is reachable, 503 otherwise."""
    try:
        session_factory = request.app.state.session_factory
        db: Session = session_factory()
        try:
            db.execute(text("SELECT 1"))
        finally:
            db.close()
    except Exception:
        logger.warning("Health check failed: database unreachable")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "error", "database": "unreachable"},
        )
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={"status": "ok", "database": "reachable"},
    )


@router.get("/me", tags=["auth"])
def me(
    request: Request,
    user: User = Depends(get_current_user),  # noqa: B008
    session: UserSession = Depends(get_current_session),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Return the signed-in user's profile, CSRF token, reconnect flag, and LLM mode."""
    token_row = db.query(OAuthToken).filter_by(user_id=user.id).first()
    llm_mode = getattr(request.app.state, "llm_mode", "demo")
    llm_model = (
        request.app.state.settings.llm_model if llm_mode == "live" else "scripted-fake-model"
    )
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "avatar_url": user.avatar_url,
        "csrf_token": session.csrf_token,
        "needs_reconnect": True if token_row is None else bool(token_row.needs_reconnect),
        "llm_mode": llm_mode,
        "llm_model": llm_model,
    }


@router.get("/conversations", tags=["conversations"])
def list_conversations(
    user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    """List conversations belonging strictly to the authenticated user."""
    rows = (
        db.query(Conversation)
        .filter_by(user_id=user.id)
        .order_by(Conversation.updated_at.desc())
        .all()
    )
    return [
        {
            "id": row.id,
            "title": row.title,
            "created_at": ensure_utc(row.created_at).isoformat(),
            "updated_at": ensure_utc(row.updated_at).isoformat(),
        }
        for row in rows
    ]


@router.get("/conversations/{conversation_id}", tags=["conversations"])
def get_conversation(
    conversation_id: str,
    user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Fetch a single conversation owned by the user (returns 404 otherwise)."""
    row = db.query(Conversation).filter_by(id=conversation_id, user_id=user.id).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )
    return {
        "id": row.id,
        "title": row.title,
        "created_at": ensure_utc(row.created_at).isoformat(),
        "updated_at": ensure_utc(row.updated_at).isoformat(),
    }


@router.get("/audit", tags=["audit"])
def list_audit_events(
    user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    """Return audit events belonging strictly to the authenticated user."""
    rows = (
        db.query(AuditEvent)
        .filter_by(user_id=user.id)
        .order_by(AuditEvent.created_at.desc())
        .limit(100)
        .all()
    )
    return [
        {
            "id": row.id,
            "event_type": row.event_type,
            "proposal_id": row.proposal_id,
            "summary": row.summary,
            "created_at": ensure_utc(row.created_at).isoformat(),
        }
        for row in rows
    ]
