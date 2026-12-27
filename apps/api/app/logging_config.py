"""Structured JSON logging with automatic secret redaction."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

REDACTED = "[REDACTED]"

_SENSITIVE_EXTRA_KEYS = frozenset(
    {
        "access_token",
        "refresh_token",
        "id_token",
        "client_secret",
        "google_client_secret",
        "session_id",
        "session_secret",
        "token_encryption_key",
        "cookie",
        "set_cookie",
        "authorization",
        "code_verifier",
        "code",
        "password",
        "api_key",
        "llm_api_key",
    }
)

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Google OAuth access/refresh tokens and Gemini/Google API keys.
    re.compile(r"ya29\.[A-Za-z0-9\-._~+/=]+"),
    re.compile(r"1//[A-Za-z0-9\-._~+/=]+"),
    re.compile(r"AIza[A-Za-z0-9\-_]{20,}"),
    # Bearer headers and cookie values.
    re.compile(r"(?i)(authorization\s*:\s*bearer\s+)\S+"),
    re.compile(r"(?i)(bearer\s+)\S+"),
    re.compile(r"(?i)(session_id=)[A-Za-z0-9\-._~+/=]+"),
    # Key=value pairs for common secret names.
    re.compile(
        r"(?i)((?:access_token|refresh_token|id_token|client_secret|session_secret"
        r"|token_encryption_key|code_verifier|api_key)\s*[=:]\s*)\S+"
    ),
)

_STANDARD_RECORD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys())


def redact_text(value: str) -> str:
    """Scrub known secret and token patterns from a log string."""
    result = value
    for pattern in _SECRET_PATTERNS:
        if pattern.groups:
            result = pattern.sub(rf"\1{REDACTED}", result)
        else:
            result = pattern.sub(REDACTED, result)
    return result


class SecretRedactionFilter(logging.Filter):
    """Logging filter that redacts secrets from message text and extra fields."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except (TypeError, ValueError):
            rendered = str(record.msg)
        record.msg = redact_text(rendered)
        record.args = ()

        for key in list(record.__dict__.keys()):
            if key in _STANDARD_RECORD_ATTRS:
                continue
            if key.lower() in _SENSITIVE_EXTRA_KEYS:
                record.__dict__[key] = REDACTED
            elif isinstance(record.__dict__[key], str):
                record.__dict__[key] = redact_text(record.__dict__[key])
        return True


class JsonFormatter(logging.Formatter):
    """Emit one compact JSON object per log line for structured ingestion."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }
        for key, value in record.__dict__.items():
            if key in _STANDARD_RECORD_ATTRS or key.startswith("_"):
                continue
            if key.lower() in _SENSITIVE_EXTRA_KEYS:
                payload[key] = REDACTED
            elif isinstance(value, (str, int, float, bool)) or value is None:
                payload[key] = redact_text(value) if isinstance(value, str) else value
            else:
                payload[key] = redact_text(str(value))
        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=True)


def configure_logging(level: int = logging.INFO) -> None:
    """Configure root logger once with JSON output and secret redaction."""
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SecretRedactionFilter())
    root.addHandler(handler)
