"""Clear error types for Google Workspace connectors."""

from __future__ import annotations


class ConnectorError(RuntimeError):
    """Base error raised by all Sheets, Gmail, and Calendar connectors."""


class ConnectorAuthError(ConnectorError):
    """Access token was rejected (401/403) — refresh or reconnect Google."""


class ConnectorTimeoutError(ConnectorError):
    """Request timed out against a Google API endpoint."""


class ConnectorAPIError(ConnectorError):
    """Google API returned a non-success HTTP status."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
