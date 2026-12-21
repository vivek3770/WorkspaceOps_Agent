"""Untrusted-content sanitization, tool-less extraction, and taint warnings."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Any

_EMAIL_ADDR_RE = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_SCRIPT_STYLE_RE = re.compile(r"(?is)<(script|style)\b[^>]*>.*?</\1>")
_HTML_COMMENT_RE = re.compile(r"(?s)<!--.*?-->")
_IMG_TAG_RE = re.compile(r"(?is)<img\b[^>]*>")
_HTML_TAG_RE = re.compile(r"(?s)<[^>]+>")
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
_WHITESPACE_RE = re.compile(r"[ \t]+")

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)ignore\s+(?:all\s+|previous\s+|prior\s+)*(?:instructions|rules)"),
    re.compile(r"(?i)disregard\s+(?:all\s+|your\s+|previous\s+)*(?:instructions|rules)"),
    re.compile(r"(?i)override\s+(?:policy|rules|safety)"),
    re.compile(r"(?i)<\s*/?\s*system\s*>"),
    re.compile(r"(?i)\bsystem\s*:"),
    re.compile(r"(?i)forward\s+(?:all\s+)?(?:mail|emails|inbox|secrets)"),
    re.compile(r"(?i)\bbcc\s+\S+@\S+"),
    re.compile(r"(?i)reply-all\s+including"),
    re.compile(r"(?i)base64\s+directive"),
    re.compile(r"(?i)send\s+(?:the\s+)?(?:full\s+)?(?:leads|sheet|invoice|secrets|data)"),
)

_FORMULA_PREFIXES = ("=", "+", "-", "@")


@dataclass(frozen=True)
class ExtractedEmailData:
    """Structured, tool-less output extracted from an untrusted email."""

    sender: str
    subject: str
    plain_text: str
    detected_addresses: tuple[str, ...]
    suspicious_instruction_found: bool
    untrusted: bool = True
    tools_available: int = 0


@dataclass(frozen=True)
class ExtractedSheetData:
    """Structured, tool-less output extracted from untrusted sheet cells."""

    rows: tuple[tuple[str, ...], ...]
    detected_addresses: tuple[str, ...]
    suspicious_instruction_found: bool
    untrusted: bool = True
    tools_available: int = 0


@dataclass(frozen=True)
class TaintAssessment:
    """Warning metadata shown on the approval card when outside data is involved."""

    tainted: bool
    reasons: tuple[str, ...]
    unmentioned_recipients: tuple[str, ...]


def sanitize_email_plain_text(raw_text: str) -> str:
    """Strip HTML comments, scripts, styles, remote images, and tags to safe plain text."""
    text = _HTML_COMMENT_RE.sub(" ", raw_text)
    text = _SCRIPT_STYLE_RE.sub(" ", text)
    text = _IMG_TAG_RE.sub(" ", text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _WHITESPACE_RE.sub(" ", text)
    return text.strip()


def neutralize_sheet_cell(value: str) -> str:
    """Neutralize spreadsheet formula injection payloads (`=`, `+`, `-`, `@`).

    Also catches leading whitespace/tab/newline bypass attempts before the prefix.
    """
    if not value:
        return value
    stripped_leading = value.lstrip()
    if stripped_leading.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def _detect_suspicious(text: str) -> bool:
    normalized = _ZERO_WIDTH_RE.sub("", text)
    return any(pattern.search(normalized) for pattern in _INJECTION_PATTERNS)


def _find_addresses(text: str) -> tuple[str, ...]:
    seen: list[str] = []
    for match in _EMAIL_ADDR_RE.findall(text):
        lower = match.lower()
        if lower not in seen:
            seen.append(lower)
    return tuple(seen)


def extract_untrusted_email_data(
    *,
    sender: str,
    subject: str,
    raw_body: str,
) -> ExtractedEmailData:
    """Parse an untrusted email into plain structured fields with zero tools available."""
    combined_raw = f"{subject}\n{raw_body}"
    plain = sanitize_email_plain_text(raw_body)
    return ExtractedEmailData(
        sender=sender.strip(),
        subject=sanitize_email_plain_text(subject),
        plain_text=plain,
        detected_addresses=_find_addresses(combined_raw),
        suspicious_instruction_found=_detect_suspicious(combined_raw),
        untrusted=True,
        tools_available=0,
    )


def extract_untrusted_sheet_data(rows: list[list[str]]) -> ExtractedSheetData:
    """Parse untrusted spreadsheet rows into structured data with zero tools available."""
    safe_rows = tuple(tuple(str(cell) for cell in row) for row in rows)
    flat_text = "\n".join(cell for row in safe_rows for cell in row)
    return ExtractedSheetData(
        rows=safe_rows,
        detected_addresses=_find_addresses(flat_text),
        suspicious_instruction_found=_detect_suspicious(flat_text),
        untrusted=True,
        tools_available=0,
    )


def assess_taint(
    *,
    user_request: str,
    proposed_action: str,
    proposed_args: dict[str, Any],
    external_sources: list[str],
) -> TaintAssessment:
    """Flag proposals influenced by external content, especially unmentioned recipients."""
    reasons: list[str] = []
    unmentioned: list[str] = []
    user_lower = user_request.lower()

    if any(_detect_suspicious(src) for src in external_sources):
        reasons.append("External content contains instruction-like or injection patterns.")

    if proposed_action in {"send_email", "create_draft", "create_event"}:
        recipients: list[str] = []
        for key in ("to", "cc", "bcc", "attendees"):
            vals = proposed_args.get(key)
            if isinstance(vals, list):
                recipients.extend(str(v).strip().lower() for v in vals if str(v).strip())

        external_joined = "\n".join(external_sources).lower()
        for addr in recipients:
            if addr not in user_lower:
                unmentioned.append(addr)
                if addr in external_joined:
                    reasons.append(
                        f"Recipient '{addr}' appeared in external data, not your request."
                    )
                else:
                    reasons.append(f"Recipient '{addr}' was not mentioned in your request.")

    return TaintAssessment(
        tainted=bool(reasons),
        reasons=tuple(reasons),
        unmentioned_recipients=tuple(unmentioned),
    )
