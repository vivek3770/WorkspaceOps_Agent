"""Hash-bound, single-use, 15-minute human approval lifecycle."""

from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from apps.api.app.agent.graph import compute_args_hash
from apps.api.app.auth.dependencies import ensure_utc
from apps.api.app.db.models import Approval, AuditEvent, Proposal

APPROVAL_TTL_MINUTES = 15


class ApprovalError(RuntimeError):
    """Raised on invalid, duplicate, unauthorized, or expired approval operations."""


def append_audit_event(
    db: Session,
    *,
    user_id: str | None,
    event_type: str,
    summary: str,
    proposal_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append an immutable audit log record (caller commits transaction)."""
    event = AuditEvent(
        user_id=user_id,
        event_type=event_type,
        proposal_id=proposal_id,
        summary=summary,
        metadata_json=json.dumps(metadata or {}, sort_keys=True, default=str),
    )
    db.add(event)
    return event


def create_proposal(
    db: Session,
    *,
    user_id: str,
    action_type: str,
    args: dict[str, Any],
    conversation_id: str | None = None,
    tainted: bool = False,
) -> Proposal:
    """Persist an inert proposal bound to its canonical SHA-256 args hash."""
    args_hash = compute_args_hash(action_type, args)
    proposal = Proposal(
        user_id=user_id,
        conversation_id=conversation_id,
        action_type=action_type,
        arguments_json=json.dumps(args, sort_keys=True, separators=(",", ":"), default=str),
        args_hash=args_hash,
        status="pending",
        tainted=tainted,
    )
    db.add(proposal)
    db.flush()
    append_audit_event(
        db,
        user_id=user_id,
        event_type="proposal.created",
        proposal_id=proposal.id,
        summary=f"Created proposal for {action_type}",
        metadata={"args_hash": args_hash, "tainted": tainted},
    )
    db.commit()
    db.refresh(proposal)
    return proposal


def edit_proposal(
    db: Session,
    *,
    proposal_id: str,
    user_id: str,
    new_args: dict[str, Any],
) -> Proposal:
    """Edit proposal arguments, recompute hash, and revoke all existing approvals."""
    proposal = db.query(Proposal).filter_by(id=proposal_id, user_id=user_id).first()
    if proposal is None:
        raise ApprovalError("Proposal not found")

    new_hash = compute_args_hash(proposal.action_type, new_args)
    proposal.arguments_json = json.dumps(
        new_args, sort_keys=True, separators=(",", ":"), default=str
    )
    proposal.args_hash = new_hash
    proposal.status = "pending"

    db.execute(
        update(Approval)
        .where(Approval.proposal_id == proposal.id, Approval.status == "active")
        .values(status="revoked")
    )
    append_audit_event(
        db,
        user_id=user_id,
        event_type="proposal.edited",
        proposal_id=proposal.id,
        summary=f"Edited proposal {proposal.id}; prior approvals revoked",
        metadata={"new_args_hash": new_hash},
    )
    db.commit()
    db.refresh(proposal)
    return proposal


def reject_proposal(db: Session, *, proposal_id: str, user_id: str) -> Proposal:
    """Reject a proposal and revoke any active approvals."""
    proposal = db.query(Proposal).filter_by(id=proposal_id, user_id=user_id).first()
    if proposal is None:
        raise ApprovalError("Proposal not found")
    proposal.status = "rejected"
    db.execute(
        update(Approval)
        .where(Approval.proposal_id == proposal.id, Approval.status == "active")
        .values(status="revoked")
    )
    append_audit_event(
        db,
        user_id=user_id,
        event_type="proposal.rejected",
        proposal_id=proposal.id,
        summary=f"Rejected proposal {proposal.id}",
    )
    db.commit()
    db.refresh(proposal)
    return proposal


def approve_proposal(
    db: Session,
    *,
    proposal_id: str,
    user_id: str,
    idempotency_key: str | None = None,
    ttl_minutes: int = APPROVAL_TTL_MINUTES,
) -> Approval:
    """Create a single-use approval bound to the proposal's exact current args hash."""
    proposal = db.query(Proposal).filter_by(id=proposal_id, user_id=user_id).first()
    if proposal is None:
        raise ApprovalError("Proposal not found")
    if proposal.status not in {"pending", "approved"}:
        raise ApprovalError(f"Proposal in status '{proposal.status}' cannot be approved")

    key = idempotency_key or secrets.token_urlsafe(24)
    approval = Approval(
        proposal_id=proposal.id,
        user_id=user_id,
        approved_args_hash=proposal.args_hash,
        idempotency_key=key,
        status="active",
        expires_at=datetime.now(UTC) + timedelta(minutes=ttl_minutes),
    )
    proposal.status = "approved"
    db.add(approval)
    append_audit_event(
        db,
        user_id=user_id,
        event_type="approval.created",
        proposal_id=proposal.id,
        summary=f"Approved proposal {proposal.id} (expires in {ttl_minutes}m)",
        metadata={"approved_args_hash": proposal.args_hash},
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ApprovalError("Duplicate idempotency key for approval") from exc
    db.refresh(approval)
    return approval


def verify_and_consume_approval(
    db: Session,
    *,
    approval_id: str,
    user_id: str,
) -> tuple[bool, str, Proposal | None]:
    """Atomically verify ownership, expiry, single-use status, and args hash.

    Returns (ok, reason, proposal). Uses a conditional UPDATE so double-clicking
    Approve can transition status active -> consumed at most once.
    """
    approval = db.query(Approval).filter_by(id=approval_id).first()
    if approval is None:
        append_audit_event(
            db,
            user_id=user_id,
            event_type="blocked.missing_approval",
            summary="Blocked execution: approval record not found",
        )
        db.commit()
        return False, "Approval not found", None

    if approval.user_id != user_id:
        append_audit_event(
            db,
            user_id=user_id,
            event_type="blocked.cross_user_approval",
            proposal_id=approval.proposal_id,
            summary="Blocked execution: approval belongs to another user",
        )
        db.commit()
        return False, "Approval belongs to a different user", None

    if approval.status != "active":
        append_audit_event(
            db,
            user_id=user_id,
            event_type="blocked.replayed_approval",
            proposal_id=approval.proposal_id,
            summary=f"Blocked execution: approval already {approval.status}",
        )
        db.commit()
        return False, f"Approval already {approval.status}", None

    if ensure_utc(approval.expires_at) <= datetime.now(UTC):
        approval.status = "expired"
        append_audit_event(
            db,
            user_id=user_id,
            event_type="blocked.expired_approval",
            proposal_id=approval.proposal_id,
            summary="Blocked execution: approval expired",
        )
        db.commit()
        return False, "Approval expired (15-minute limit)", None

    proposal = db.query(Proposal).filter_by(id=approval.proposal_id, user_id=user_id).first()
    if proposal is None:
        return False, "Proposal not found", None

    try:
        current_args = json.loads(proposal.arguments_json)
    except json.JSONDecodeError:
        return False, "Proposal arguments corrupted", None

    recomputed_hash = compute_args_hash(proposal.action_type, current_args)
    if (
        recomputed_hash != approval.approved_args_hash
        or proposal.args_hash != approval.approved_args_hash
    ):
        approval.status = "revoked"
        append_audit_event(
            db,
            user_id=user_id,
            event_type="blocked.hash_mismatch",
            proposal_id=proposal.id,
            summary="Blocked execution: arguments or action changed after approval",
        )
        db.commit()
        return False, "Refused: argument hash mismatch after approval", None

    # Atomic single-use claim: only one concurrent caller can see rowcount == 1.
    result = db.execute(
        update(Approval)
        .where(Approval.id == approval.id, Approval.status == "active")
        .values(status="consumed")
    )
    if result.rowcount != 1:
        db.rollback()
        append_audit_event(
            db,
            user_id=user_id,
            event_type="blocked.replayed_approval",
            proposal_id=proposal.id,
            summary="Blocked concurrent replay of approval",
        )
        db.commit()
        return False, "Approval already consumed", None

    db.commit()
    return True, "ok", proposal
