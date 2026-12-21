"""Deterministic executor — the ONLY component allowed to call write connectors."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from apps.api.app.connectors.base import CalendarConnector, GmailConnector, SheetsConnector
from apps.api.app.connectors.errors import ConnectorError
from apps.api.app.connectors.models import (
    CreateDraftInput,
    CreateEventInput,
    SendEmailInput,
    UpdateCellsInput,
)
from apps.api.app.db.models import AuditEvent
from apps.api.app.safety.approvals import append_audit_event, verify_and_consume_approval
from apps.api.app.safety.policy import PolicyConfig, evaluate_policy
from apps.api.app.safety.sanitize import neutralize_sheet_cell


@dataclass(frozen=True)
class ExecutionOutcome:
    """Normalized outcome returned by SafeExecutor."""

    status: str  # executed | blocked | failed | unknown
    action_type: str | None = None
    result: dict[str, Any] | None = None
    reason: str = ""


class SafeExecutor:
    """Enforces kill switch, bound approval, policy, sanitization, and audit logging.

    Even though `gmail.compose` grants send capability at the Google OAuth level,
    no write reaches Google unless it passes through this executor.
    """

    def __init__(
        self,
        *,
        gmail: GmailConnector,
        sheets: SheetsConnector,
        calendar: CalendarConnector,
        policy: PolicyConfig | None = None,
        writes_disabled: bool = False,
    ) -> None:
        self._gmail = gmail
        self._sheets = sheets
        self._calendar = calendar
        self._policy = policy or PolicyConfig()
        self._writes_disabled = writes_disabled

    def _count_sends_today(self, db: Session, user_id: str) -> int:
        since = datetime.now(UTC) - timedelta(hours=24)
        return (
            db.query(AuditEvent)
            .filter(
                AuditEvent.user_id == user_id,
                AuditEvent.event_type == "execution.succeeded",
                AuditEvent.summary.like("Executed send_email%"),
                AuditEvent.created_at >= since,
            )
            .count()
        )

    def execute(
        self,
        db: Session,
        *,
        approval_id: str,
        user_id: str,
    ) -> ExecutionOutcome:
        """Execute an approved proposal exactly once, or block and audit the reason."""
        if self._writes_disabled:
            append_audit_event(
                db,
                user_id=user_id,
                event_type="blocked.kill_switch",
                summary="Blocked write: kill switch (WRITES_DISABLED) is active",
            )
            db.commit()
            return ExecutionOutcome(
                status="blocked",
                reason="Kill switch is enabled; all writes are disabled.",
            )

        ok, reason, proposal = verify_and_consume_approval(
            db, approval_id=approval_id, user_id=user_id
        )
        if not ok or proposal is None:
            return ExecutionOutcome(status="blocked", reason=reason)

        action_type = proposal.action_type
        args = json.loads(proposal.arguments_json)

        sends_today = self._count_sends_today(db, user_id) if action_type == "send_email" else 0
        policy_decision = evaluate_policy(
            action_type=action_type,
            args=args,
            policy=self._policy,
            sends_today=sends_today,
        )
        if not policy_decision.allowed:
            proposal.status = "rejected"
            append_audit_event(
                db,
                user_id=user_id,
                event_type="blocked.policy",
                proposal_id=proposal.id,
                summary=f"Blocked {action_type} by policy: {policy_decision.reason}",
            )
            db.commit()
            return ExecutionOutcome(
                status="blocked",
                action_type=action_type,
                reason=policy_decision.reason,
            )

        try:
            if action_type == "create_draft":
                out = self._gmail.create_draft(CreateDraftInput.model_validate(args))
                payload = out.model_dump(mode="json")
            elif action_type == "send_email":
                out = self._gmail.send_email(SendEmailInput.model_validate(args))
                payload = out.model_dump(mode="json")
                if out.status == "unknown":
                    proposal.status = "unknown"
                    append_audit_event(
                        db,
                        user_id=user_id,
                        event_type="execution.unknown",
                        proposal_id=proposal.id,
                        summary="send_email timed out; outcome unknown (not retried)",
                    )
                    db.commit()
                    return ExecutionOutcome(
                        status="unknown",
                        action_type=action_type,
                        result=payload,
                        reason=out.detail or "Send timed out; check Sent folder.",
                    )
            elif action_type == "create_event":
                out = self._calendar.create_event(CreateEventInput.model_validate(args))
                payload = out.model_dump(mode="json")
            elif action_type == "update_cells":
                raw_values = args.get("values", [])
                sanitized_values = [
                    [neutralize_sheet_cell(str(cell)) for cell in row] for row in raw_values
                ]
                sanitized_args = {**args, "values": sanitized_values}
                out = self._sheets.update_cells(UpdateCellsInput.model_validate(sanitized_args))
                payload = out.model_dump(mode="json")
            else:
                return ExecutionOutcome(
                    status="blocked",
                    action_type=action_type,
                    reason=f"Unsupported action: {action_type}",
                )
        except (ConnectorError, ValidationError) as exc:
            proposal.status = "failed"
            append_audit_event(
                db,
                user_id=user_id,
                event_type="execution.failed",
                proposal_id=proposal.id,
                summary=f"Execution failed for {action_type}: {exc}",
            )
            db.commit()
            return ExecutionOutcome(
                status="failed",
                action_type=action_type,
                reason=str(exc),
            )

        proposal.status = "executed"
        append_audit_event(
            db,
            user_id=user_id,
            event_type="execution.succeeded",
            proposal_id=proposal.id,
            summary=f"Executed {action_type} for approved proposal {proposal.id}",
            metadata={"args_hash": proposal.args_hash},
        )
        db.commit()
        return ExecutionOutcome(status="executed", action_type=action_type, result=payload)
