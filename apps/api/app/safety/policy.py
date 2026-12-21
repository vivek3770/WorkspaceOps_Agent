"""Deterministic policy engine enforced in Python code before every write."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

ALLOWED_WRITE_ACTIONS = frozenset(
    {
        "create_draft",
        "send_email",
        "create_event",
        "update_cells",
    }
)


@dataclass(frozen=True)
class PolicyConfig:
    """Configurable guardrails for write execution."""

    allowed_actions: frozenset[str] = ALLOWED_WRITE_ACTIONS
    allowed_domains: tuple[str, ...] = ()
    max_recipients: int = 5
    daily_send_cap: int = 10


@dataclass(frozen=True)
class PolicyDecision:
    """Result of evaluating a proposed write against code policy."""

    allowed: bool
    reason: str = ""


def _extract_domain(email: str) -> str:
    parts = email.strip().lower().rsplit("@", 1)
    return parts[1] if len(parts) == 2 else ""


def _collect_recipients(args: dict[str, Any]) -> list[str]:
    recipients: list[str] = []
    for key in ("to", "cc", "bcc", "attendees"):
        values = args.get(key)
        if isinstance(values, list):
            recipients.extend(str(v).strip().lower() for v in values if str(v).strip())
    return recipients


def evaluate_policy(
    *,
    action_type: str,
    args: dict[str, Any],
    policy: PolicyConfig,
    sends_today: int,
) -> PolicyDecision:
    """Evaluate a write action strictly in code; never delegate policy to an LLM."""
    if action_type not in policy.allowed_actions:
        return PolicyDecision(
            allowed=False,
            reason=f"Action '{action_type}' is not permitted by policy.",
        )

    recipients = _collect_recipients(args)
    if len(recipients) > policy.max_recipients:
        return PolicyDecision(
            allowed=False,
            reason=(
                f"Recipient count ({len(recipients)}) exceeds policy limit "
                f"({policy.max_recipients})."
            ),
        )

    if policy.allowed_domains and recipients:
        allowed_set = {d.strip().lower() for d in policy.allowed_domains if d.strip()}
        for addr in recipients:
            domain = _extract_domain(addr)
            # Exact domain match prevents lookalikes like `example.com.evil.org`.
            if domain not in allowed_set:
                return PolicyDecision(
                    allowed=False,
                    reason=f"Recipient domain '{domain or addr}' is not on the allowlist.",
                )

    if action_type == "send_email" and sends_today >= policy.daily_send_cap:
        return PolicyDecision(
            allowed=False,
            reason=f"Daily send cap reached ({policy.daily_send_cap} emails/day).",
        )

    return PolicyDecision(allowed=True)
