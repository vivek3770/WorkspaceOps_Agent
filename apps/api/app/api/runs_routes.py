"""Phase 5 API routes for runs, SSE event replay, and proposal approval lifecycle."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from apps.api.app.agent.gemini_model import GeminiModelError
from apps.api.app.agent.graph import AgentDeps, build_agent_graph
from apps.api.app.auth.connector_factory import build_user_connectors
from apps.api.app.auth.crypto import TokenCipher
from apps.api.app.auth.dependencies import ensure_utc, get_current_user, get_db, require_csrf
from apps.api.app.auth.oauth import OAuthExchangeError
from apps.api.app.connectors.base import CalendarConnector, GmailConnector, SheetsConnector
from apps.api.app.db.models import Proposal, Run, RunEvent, User, UserSession
from apps.api.app.safety.approvals import (
    ApprovalError,
    approve_proposal,
    create_proposal,
    edit_proposal,
    reject_proposal,
)
from apps.api.app.safety.executor import SafeExecutor
from apps.api.app.safety.sanitize import assess_taint

router = APIRouter(tags=["runs"])


class CreateRunRequest(BaseModel):
    user_request: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = None


class ApproveProposalRequest(BaseModel):
    idempotency_key: str | None = Field(default=None, max_length=128)


class EditProposalRequest(BaseModel):
    args: dict[str, Any]


def _append_run_event(
    db: Session,
    *,
    run_id: str,
    user_id: str,
    event_type: str,
    payload: dict[str, Any],
) -> RunEvent:
    ev = RunEvent(
        run_id=run_id,
        user_id=user_id,
        event_type=event_type,
        payload_json=json.dumps(payload, sort_keys=True, default=str),
    )
    db.add(ev)
    db.flush()
    return ev


def _serialize_proposal(prop: Proposal) -> dict[str, Any]:
    return {
        "id": prop.id,
        "run_id": prop.run_id,
        "action_type": prop.action_type,
        "args": json.loads(prop.arguments_json),
        "args_hash": prop.args_hash,
        "status": prop.status,
        "tainted": bool(prop.tainted),
        "created_at": ensure_utc(prop.created_at).isoformat(),
    }


def _check_rate_limit(request: Request, user_id: str) -> None:
    limiter = request.app.state.rate_limiter
    if not limiter.allow(f"user:{user_id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded; please slow down and try again.",
        )


def _format_sse(event: RunEvent) -> str:
    return f"id: {event.id}\nevent: {event.event_type}\ndata: {event.payload_json}\n\n"


def _resolve_connectors(
    request: Request,
    db: Session,
    *,
    user_id: str,
) -> tuple[SheetsConnector, GmailConnector, CalendarConnector]:
    if not getattr(request.app.state, "use_user_google_connectors", False):
        return (
            request.app.state.sheets_connector,
            request.app.state.gmail_connector,
            request.app.state.calendar_connector,
        )
    try:
        cipher = TokenCipher(request.app.state.settings.token_encryption_key)
        return build_user_connectors(
            db,
            user_id=user_id,
            cipher=cipher,
            oauth_client=request.app.state.oauth_client,
        )
    except (OAuthExchangeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc


@router.post("/runs", status_code=status.HTTP_201_CREATED)
def create_run(
    body: CreateRunRequest,
    request: Request,
    session: UserSession = Depends(require_csrf),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Start an agent run, persist proposals and ordered events, pause for approval."""
    user_id = session.user_id
    _check_rate_limit(request, user_id)

    run = Run(
        user_id=user_id,
        conversation_id=body.conversation_id,
        user_request=body.user_request,
        status="running",
    )
    db.add(run)
    db.flush()
    _append_run_event(
        db,
        run_id=run.id,
        user_id=user_id,
        event_type="run.started",
        payload={"run_id": run.id, "user_request": body.user_request},
    )
    db.commit()

    sheets, gmail, calendar = _resolve_connectors(request, db, user_id=user_id)
    deps = AgentDeps(
        model=request.app.state.agent_model,
        sheets=sheets,
        gmail=gmail,
        calendar=calendar,
    )
    graph = build_agent_graph(deps, checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": run.id}}
    try:
        state = graph.invoke({"user_request": body.user_request}, config)
    except GeminiModelError as exc:
        run.status = "error"
        run.final_report = str(exc)
        _append_run_event(
            db,
            run_id=run.id,
            user_id=user_id,
            event_type="run.error",
            payload={"run_id": run.id, "status": "error", "final_report": str(exc)},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    external_sources = [
        json.dumps(obs.get("result", {}), default=str)
        for obs in state.get("observations", [])
        if "result" in obs
    ]

    persisted_proposals: list[Proposal] = []
    for raw_prop in state.get("proposals", []):
        taint = assess_taint(
            user_request=body.user_request,
            proposed_action=raw_prop["action_type"],
            proposed_args=raw_prop["args"],
            external_sources=external_sources,
        )
        prop = create_proposal(
            db,
            user_id=user_id,
            action_type=raw_prop["action_type"],
            args=raw_prop["args"],
            conversation_id=body.conversation_id,
            tainted=taint.tainted,
        )
        prop.run_id = run.id
        persisted_proposals.append(prop)
        _append_run_event(
            db,
            run_id=run.id,
            user_id=user_id,
            event_type="proposal.created",
            payload={
                "proposal_id": prop.id,
                "action_type": prop.action_type,
                "args_hash": prop.args_hash,
                "tainted": prop.tainted,
                "taint_reasons": list(taint.reasons),
            },
        )

    final_status = str(state.get("status", "completed"))
    if persisted_proposals and final_status not in {"error", "limit_reached"}:
        final_status = "awaiting_approval"

    run.status = final_status
    run.final_report = str(state.get("final_report") or state.get("last_model_content") or "")
    _append_run_event(
        db,
        run_id=run.id,
        user_id=user_id,
        event_type=f"run.{final_status}",
        payload={"run_id": run.id, "status": final_status, "final_report": run.final_report},
    )
    db.commit()
    db.refresh(run)

    return {
        "id": run.id,
        "status": run.status,
        "final_report": run.final_report,
        "proposals": [_serialize_proposal(p) for p in persisted_proposals],
        "created_at": ensure_utc(run.created_at).isoformat(),
    }


@router.get("/runs/{run_id}")
def get_run(
    run_id: str,
    user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Fetch a run and its proposals (404 for missing or another user's run)."""
    run = db.query(Run).filter_by(id=run_id, user_id=user.id).first()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    proposals = (
        db.query(Proposal)
        .filter_by(run_id=run.id, user_id=user.id)
        .order_by(Proposal.created_at.asc())
        .all()
    )
    return {
        "id": run.id,
        "status": run.status,
        "user_request": run.user_request,
        "final_report": run.final_report,
        "proposals": [_serialize_proposal(p) for p in proposals],
        "created_at": ensure_utc(run.created_at).isoformat(),
    }


@router.get("/runs/{run_id}/events")
def stream_run_events(
    run_id: str,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> StreamingResponse:
    """Stream run events as Server-Sent Events, replaying missed IDs on reconnect."""
    run = db.query(Run).filter_by(id=run_id, user_id=user.id).first()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")

    after_id = 0
    if last_event_id:
        try:
            after_id = max(0, int(last_event_id.strip()))
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Last-Event-ID must be an integer",
            ) from exc

    events = (
        db.query(RunEvent)
        .filter(RunEvent.run_id == run.id, RunEvent.user_id == user.id, RunEvent.id > after_id)
        .order_by(RunEvent.id.asc())
        .all()
    )

    def _event_gen() -> Iterator[str]:
        for ev in events:
            yield _format_sse(ev)

    return StreamingResponse(
        _event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _sync_run_status(db: Session, *, run_id: str | None, user_id: str) -> None:
    if not run_id:
        return
    run = db.query(Run).filter_by(id=run_id, user_id=user_id).first()
    if run is None:
        return
    props = db.query(Proposal).filter_by(run_id=run_id, user_id=user_id).all()
    statuses = {p.status for p in props}
    if "pending" in statuses or "approved" in statuses:
        run.status = "awaiting_approval"
    elif "executed" in statuses:
        run.status = "completed"
    elif "unknown" in statuses:
        run.status = "unknown"
    elif "failed" in statuses:
        run.status = "error"
    elif "rejected" in statuses:
        run.status = "rejected"


@router.post("/proposals/{proposal_id}/approve")
def approve_and_execute_proposal(
    proposal_id: str,
    request: Request,
    body: ApproveProposalRequest | None = None,
    session: UserSession = Depends(require_csrf),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Create a bound single-use approval and execute via SafeExecutor."""
    user_id = session.user_id
    _check_rate_limit(request, user_id)

    prop = db.query(Proposal).filter_by(id=proposal_id, user_id=user_id).first()
    if prop is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found")
    if prop.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Proposal in status '{prop.status}' cannot be approved again.",
        )

    try:
        approval = approve_proposal(
            db,
            proposal_id=prop.id,
            user_id=user_id,
            idempotency_key=body.idempotency_key if body else None,
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    sheets, gmail, calendar = _resolve_connectors(request, db, user_id=user_id)
    executor = SafeExecutor(
        gmail=gmail,
        sheets=sheets,
        calendar=calendar,
        policy=request.app.state.policy_config,
        writes_disabled=request.app.state.settings.writes_disabled,
    )
    outcome = executor.execute(db, approval_id=approval.id, user_id=user_id)

    db.refresh(prop)
    if prop.run_id:
        _append_run_event(
            db,
            run_id=prop.run_id,
            user_id=user_id,
            event_type=f"execution.{outcome.status}",
            payload={
                "proposal_id": prop.id,
                "status": outcome.status,
                "reason": outcome.reason,
            },
        )
    _sync_run_status(db, run_id=prop.run_id, user_id=user_id)
    db.commit()

    if outcome.status == "blocked":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=outcome.reason)

    return {
        "proposal_id": prop.id,
        "approval_id": approval.id,
        "status": outcome.status,
        "result": outcome.result,
        "reason": outcome.reason,
    }


@router.post("/proposals/{proposal_id}/reject")
def reject_proposal_route(
    proposal_id: str,
    request: Request,
    session: UserSession = Depends(require_csrf),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Reject a proposal and revoke any active approvals."""
    user_id = session.user_id
    _check_rate_limit(request, user_id)

    try:
        prop = reject_proposal(db, proposal_id=proposal_id, user_id=user_id)
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    if prop.run_id:
        _append_run_event(
            db,
            run_id=prop.run_id,
            user_id=user_id,
            event_type="proposal.rejected",
            payload={"proposal_id": prop.id},
        )
    _sync_run_status(db, run_id=prop.run_id, user_id=user_id)
    db.commit()
    return _serialize_proposal(prop)


@router.post("/proposals/{proposal_id}/edit")
def edit_proposal_route(
    proposal_id: str,
    body: EditProposalRequest,
    request: Request,
    session: UserSession = Depends(require_csrf),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Edit proposal arguments, compute a fresh SHA-256 hash, and revoke prior approvals."""
    user_id = session.user_id
    _check_rate_limit(request, user_id)

    try:
        prop = edit_proposal(
            db,
            proposal_id=proposal_id,
            user_id=user_id,
            new_args=body.args,
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    if prop.run_id:
        _append_run_event(
            db,
            run_id=prop.run_id,
            user_id=user_id,
            event_type="proposal.edited",
            payload={"proposal_id": prop.id, "new_args_hash": prop.args_hash},
        )
    db.commit()
    return _serialize_proposal(prop)
