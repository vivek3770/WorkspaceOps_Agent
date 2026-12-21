"""Shared HTTP retry/backoff helper (for READ operations only)."""

from __future__ import annotations

import time
from collections.abc import Callable

import httpx

from apps.api.app.connectors.errors import (
    ConnectorAPIError,
    ConnectorAuthError,
    ConnectorTimeoutError,
)

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    params: dict[str, object] | None = None,
    json_body: dict[str, object] | None = None,
    timeout_seconds: float = 15.0,
    max_attempts: int = 3,
    base_backoff_seconds: float = 0.25,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    """Execute a READ HTTP request with exponential backoff on transient failures.

    Do NOT use this helper for non-idempotent writes like `send_email` — retrying
    a timed-out send can silently email the recipient twice.
    """
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.request(
                method,
                url,
                headers=headers,
                params=params,
                json=json_body,
                timeout=timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            last_exc = exc
            if attempt == max_attempts:
                raise ConnectorTimeoutError(
                    f"Request timed out after {max_attempts} attempts"
                ) from exc
            sleep_fn(base_backoff_seconds * (2 ** (attempt - 1)))
            continue
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt == max_attempts:
                raise ConnectorAPIError("HTTP request to Google API failed") from exc
            sleep_fn(base_backoff_seconds * (2 ** (attempt - 1)))
            continue

        if response.status_code == 401:
            raise ConnectorAuthError("Google access token expired or revoked; reconnect required")
        if response.status_code in _RETRYABLE_STATUS_CODES and attempt < max_attempts:
            sleep_fn(base_backoff_seconds * (2 ** (attempt - 1)))
            continue
        if response.status_code >= 400:
            raise ConnectorAPIError(
                f"Google API returned HTTP {response.status_code}",
                status_code=response.status_code,
            )
        return response

    raise ConnectorAPIError("Request failed") from last_exc


def request_once(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    params: dict[str, object] | None = None,
    json_body: dict[str, object] | None = None,
    timeout_seconds: float = 15.0,
) -> httpx.Response:
    """Execute a WRITE HTTP request exactly once (never auto-retry)."""
    try:
        response = client.request(
            method,
            url,
            headers=headers,
            params=params,
            json=json_body,
            timeout=timeout_seconds,
        )
    except httpx.TimeoutException as exc:
        raise ConnectorTimeoutError("Google write request timed out") from exc
    except httpx.HTTPError as exc:
        raise ConnectorAPIError("Google write request failed") from exc

    if response.status_code == 401:
        raise ConnectorAuthError("Google access token expired or revoked; reconnect required")
    if response.status_code >= 400:
        raise ConnectorAPIError(
            f"Google API returned HTTP {response.status_code}",
            status_code=response.status_code,
        )
    return response
