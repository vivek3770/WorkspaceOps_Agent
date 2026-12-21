"""Real Gmail API v1 REST connector."""

from __future__ import annotations

import base64
import time
from collections.abc import Callable
from email.message import EmailMessage
from typing import Any
from urllib.parse import quote

import httpx

from apps.api.app.connectors.base import GmailConnector
from apps.api.app.connectors.errors import ConnectorTimeoutError
from apps.api.app.connectors.http_helpers import request_once, request_with_retry
from apps.api.app.connectors.models import (
    CreateDraftInput,
    CreateDraftOutput,
    EmailSummary,
    ReadEmailInput,
    ReadEmailOutput,
    SearchEmailInput,
    SearchEmailOutput,
    SendEmailInput,
    SendEmailOutput,
)

GMAIL_BASE_URL = "https://gmail.googleapis.com/gmail/v1/users/me"


def _encode_raw_message(to: list[str], subject: str, body: str) -> str:
    msg = EmailMessage()
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg.set_content(body, subtype="plain", charset="utf-8")
    return base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")


def _header_map(payload: dict[str, Any]) -> dict[str, str]:
    headers = payload.get("headers", [])
    return {
        str(h["name"]).lower(): str(h.get("value", ""))
        for h in headers
        if isinstance(h, dict) and "name" in h
    }


def _decode_b64url(data: str) -> str:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", errors="replace")


def _extract_plain_text(payload: dict[str, Any]) -> str:
    """Extract plain text only (never render HTML or load remote images)."""
    mime = str(payload.get("mimeType", ""))
    body_data = payload.get("body", {}).get("data")
    if mime == "text/plain" and isinstance(body_data, str):
        return _decode_b64url(body_data)
    for part in payload.get("parts", []) or []:
        if isinstance(part, dict):
            found = _extract_plain_text(part)
            if found:
                return found
    if isinstance(body_data, str) and not payload.get("parts"):
        return _decode_b64url(body_data)
    return ""


class GoogleGmailConnector(GmailConnector):
    """Gmail connector using Gmail REST API v1 with strict limits and safe sends."""

    def __init__(
        self,
        *,
        access_token: str,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 15.0,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._headers = {"Authorization": f"Bearer {access_token}"}
        self._client = http_client or httpx.Client(timeout=timeout_seconds)
        self._timeout = timeout_seconds
        self._sleep_fn = sleep_fn

    def search_email(self, data: SearchEmailInput) -> SearchEmailOutput:
        resp = request_with_retry(
            self._client,
            "GET",
            f"{GMAIL_BASE_URL}/messages",
            headers=self._headers,
            params={"q": data.query, "maxResults": data.max_results},
            timeout_seconds=self._timeout,
            sleep_fn=self._sleep_fn,
        )
        summaries: list[EmailSummary] = []
        for item in resp.json().get("messages", []) or []:
            msg_id = str(item["id"])
            detail_resp = request_with_retry(
                self._client,
                "GET",
                f"{GMAIL_BASE_URL}/messages/{quote(msg_id, safe='')}",
                headers=self._headers,
                params={
                    "format": "metadata",
                    "metadataHeaders": ["From", "Subject", "Date"],
                },
                timeout_seconds=self._timeout,
                sleep_fn=self._sleep_fn,
            )
            detail = detail_resp.json()
            headers = _header_map(detail.get("payload", {}))
            summaries.append(
                EmailSummary(
                    message_id=msg_id,
                    thread_id=str(detail.get("threadId", item.get("threadId", msg_id))),
                    sender=headers.get("from", ""),
                    subject=headers.get("subject", ""),
                    snippet=str(detail.get("snippet", "")),
                    date=headers.get("date", ""),
                )
            )
        return SearchEmailOutput(messages=summaries)

    def read_email(self, data: ReadEmailInput) -> ReadEmailOutput:
        resp = request_with_retry(
            self._client,
            "GET",
            f"{GMAIL_BASE_URL}/messages/{quote(data.message_id, safe='')}",
            headers=self._headers,
            params={"format": "full"},
            timeout_seconds=self._timeout,
            sleep_fn=self._sleep_fn,
        )
        detail = resp.json()
        payload = detail.get("payload", {})
        headers = _header_map(payload)
        raw_body = _extract_plain_text(payload) or str(detail.get("snippet", ""))
        truncated = len(raw_body) > data.max_body_chars
        recipients = [addr.strip() for addr in headers.get("to", "").split(",") if addr.strip()]
        return ReadEmailOutput(
            message_id=str(detail["id"]),
            thread_id=str(detail.get("threadId", detail["id"])),
            sender=headers.get("from", ""),
            recipients=recipients,
            subject=headers.get("subject", ""),
            date=headers.get("date", ""),
            body=raw_body[: data.max_body_chars],
            truncated=truncated,
        )

    def create_draft(self, data: CreateDraftInput) -> CreateDraftOutput:
        message_body: dict[str, Any] = {
            "raw": _encode_raw_message(data.to, data.subject, data.body),
        }
        if data.thread_id:
            message_body["threadId"] = data.thread_id
        resp = request_once(
            self._client,
            "POST",
            f"{GMAIL_BASE_URL}/drafts",
            headers=self._headers,
            json_body={"message": message_body},
            timeout_seconds=self._timeout,
        )
        body = resp.json()
        msg_obj = body.get("message") or {}
        return CreateDraftOutput(
            draft_id=str(body["id"]),
            message_id=str(msg_obj["id"]) if msg_obj.get("id") else None,
        )

    def send_email(self, data: SendEmailInput) -> SendEmailOutput:
        message_body: dict[str, Any] = {
            "raw": _encode_raw_message(data.to, data.subject, data.body),
        }
        if data.thread_id:
            message_body["threadId"] = data.thread_id
        try:
            # NEVER retry send_email on timeout — retrying can send duplicate emails.
            resp = request_once(
                self._client,
                "POST",
                f"{GMAIL_BASE_URL}/messages/send",
                headers=self._headers,
                json_body=message_body,
                timeout_seconds=self._timeout,
            )
        except ConnectorTimeoutError:
            return SendEmailOutput(
                status="unknown",
                message_id=None,
                thread_id=data.thread_id,
                detail="Send timed out; check your Sent folder before retrying.",
            )
        body = resp.json()
        return SendEmailOutput(
            status="sent",
            message_id=str(body["id"]),
            thread_id=str(body["threadId"]) if body.get("threadId") else None,
        )
