"""Phase 2 connector unit and contract tests (fakes + mocked Google REST HTTP)."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from pydantic import ValidationError

from apps.api.app.auth.oauth import OAuthExchangeError, RealGoogleOAuthClient
from apps.api.app.connectors.calendar import GoogleCalendarConnector
from apps.api.app.connectors.errors import ConnectorAuthError
from apps.api.app.connectors.fakes import (
    FakeCalendarConnector,
    FakeGmailConnector,
    FakeSheetsConnector,
)
from apps.api.app.connectors.gmail import GoogleGmailConnector
from apps.api.app.connectors.models import (
    CreateDraftInput,
    CreateEventInput,
    FindFreeSlotsInput,
    ReadEmailInput,
    ReadSheetInput,
    SearchEmailInput,
    SendEmailInput,
    UpdateCellsInput,
)
from apps.api.app.connectors.sheets import GoogleSheetsConnector

IST = ZoneInfo("Asia/Kolkata")


# ---------------------------------------------------------------------------
# Input validation tests
# ---------------------------------------------------------------------------


def test_send_email_rejects_invalid_address() -> None:
    with pytest.raises(ValidationError):
        SendEmailInput(to=["not-an-email"], subject="Hello", body="Hi")


def test_create_draft_rejects_invalid_address() -> None:
    with pytest.raises(ValidationError):
        CreateDraftInput(to=["missing-domain@"], subject="Draft", body="Hi")


def test_create_event_rejects_end_before_or_equal_start() -> None:
    start = datetime(2026, 12, 24, 15, 0, tzinfo=IST)
    with pytest.raises(ValidationError):
        CreateEventInput(
            title="Bad meeting",
            start=start,
            end=start - timedelta(minutes=15),
            time_zone="Asia/Kolkata",
        )
    with pytest.raises(ValidationError):
        CreateEventInput(
            title="Zero length meeting",
            start=start,
            end=start,
            time_zone="Asia/Kolkata",
        )


def test_create_event_rejects_naive_datetime() -> None:
    with pytest.raises(ValidationError):
        CreateEventInput(
            title="No TZ",
            start=datetime(2026, 12, 24, 15, 0),
            end=datetime(2026, 12, 24, 15, 30),
            time_zone="Asia/Kolkata",
        )


def test_read_sheet_rejects_bad_range_and_oversized_span() -> None:
    with pytest.raises(ValidationError):
        ReadSheetInput(spreadsheet_id="sheet-1", cell_range="not a range!!")
    with pytest.raises(ValidationError):
        ReadSheetInput(spreadsheet_id="sheet-1", cell_range="Leads!A1:Z1000")


def test_update_cells_rejects_bad_range_and_too_many_rows() -> None:
    with pytest.raises(ValidationError):
        UpdateCellsInput(spreadsheet_id="sheet-1", cell_range="bad!!", values=[["x"]])
    with pytest.raises(ValidationError):
        UpdateCellsInput(
            spreadsheet_id="sheet-1",
            cell_range="Leads!A1:A250",
            values=[["row"]] * 201,
        )


# ---------------------------------------------------------------------------
# Time zone tests
# ---------------------------------------------------------------------------


def test_ist_late_night_event_preserves_exact_local_date_and_utc_offset() -> None:
    # 11:30 PM IST on Dec 24, 2026 is 6:00 PM UTC on Dec 24, 2026.
    # Ending 30 min later lands on Dec 25 at 00:00 IST (18:30 UTC Dec 24).
    payload = CreateEventInput(
        title="Late IST review",
        start=datetime(2026, 12, 24, 23, 30, tzinfo=IST),
        end=datetime(2026, 12, 25, 0, 0, tzinfo=IST),
        time_zone="Asia/Kolkata",
    )
    assert payload.start.astimezone(IST).date().isoformat() == "2026-12-24"
    assert payload.start.astimezone(UTC).isoformat() == "2026-12-24T18:00:00+00:00"
    assert payload.end.astimezone(UTC).isoformat() == "2026-12-24T18:30:00+00:00"

    captured_body: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_body
        captured_body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "evt-ist-1",
                "htmlLink": "https://calendar.google.com/event?eid=ist1",
                "summary": captured_body["summary"],
                "start": captured_body["start"],
                "end": captured_body["end"],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    connector = GoogleCalendarConnector(access_token="tok", http_client=client)
    result = connector.create_event(payload)

    assert result.event_id == "evt-ist-1"
    assert captured_body["start"]["timeZone"] == "Asia/Kolkata"
    assert captured_body["start"]["dateTime"].startswith("2026-12-24T23:30:00")
    assert captured_body["end"]["dateTime"].startswith("2026-12-25T00:00:00")


# ---------------------------------------------------------------------------
# Contract tests (fakes + mocked real Google REST connectors)
# ---------------------------------------------------------------------------


def _make_mock_sheets(rows: list[list[str]]) -> GoogleSheetsConnector:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"range": "Leads!A1:D10", "values": rows})
        body = json.loads(request.content.decode("utf-8"))
        assert request.url.params.get("valueInputOption") == "RAW"
        return httpx.Response(
            200,
            json={
                "updatedRange": body["range"],
                "updatedCells": sum(len(r) for r in body["values"]),
            },
        )

    return GoogleSheetsConnector(
        access_token="tok",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def _make_mock_gmail(long_body: str) -> GoogleGmailConnector:
    encoded = base64.urlsafe_b64encode(long_body.encode("utf-8")).decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": "m1", "threadId": "t1"}]})
        if request.method == "GET" and path.endswith("/messages/m1"):
            return httpx.Response(
                200,
                json={
                    "id": "m1",
                    "threadId": "t1",
                    "snippet": "Hello lead",
                    "payload": {
                        "headers": [
                            {"name": "From", "value": "lead@example.com"},
                            {"name": "To", "value": "test@example.com"},
                            {"name": "Subject", "value": "Demo follow-up"},
                            {"name": "Date", "value": "Mon, 21 Dec 2026 10:00:00 +0530"},
                        ],
                        "mimeType": "text/plain",
                        "body": {"data": encoded},
                    },
                },
            )
        if request.method == "POST" and path.endswith("/drafts"):
            return httpx.Response(200, json={"id": "d1", "message": {"id": "dm1"}})
        if request.method == "POST" and path.endswith("/messages/send"):
            return httpx.Response(200, json={"id": "s1", "threadId": "st1"})
        return httpx.Response(404)

    return GoogleGmailConnector(
        access_token="tok",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def _make_mock_calendar() -> GoogleCalendarConnector:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/freeBusy"):
            return httpx.Response(
                200,
                json={
                    "calendars": {
                        "primary": {
                            "busy": [
                                {
                                    "start": "2026-12-24T10:00:00Z",
                                    "end": "2026-12-24T11:00:00Z",
                                }
                            ]
                        }
                    }
                },
            )
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "e1",
                "htmlLink": "https://calendar.google.com/event?eid=e1",
                "summary": body["summary"],
                "start": body["start"],
                "end": body["end"],
            },
        )

    return GoogleCalendarConnector(
        access_token="tok",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


@pytest.mark.parametrize("mode", ["fake", "real_mocked"])
def test_sheets_contract_and_row_limit(mode: str) -> None:
    rows = [["Name", "Email"]] + [[f"Lead {i}", f"lead{i}@example.com"] for i in range(10)]
    connector = (
        FakeSheetsConnector(sheets={"sheet-1": {"Leads!A1:B20": rows}})
        if mode == "fake"
        else _make_mock_sheets(rows)
    )
    read_out = connector.read_sheet(
        ReadSheetInput(spreadsheet_id="sheet-1", cell_range="Leads!A1:B20", max_rows=5)
    )
    assert len(read_out.rows) == 5
    assert read_out.truncated is True

    update_out = connector.update_cells(
        UpdateCellsInput(
            spreadsheet_id="sheet-1",
            cell_range="Leads!A1:B1",
            values=[["Name", "Email"]],
        )
    )
    assert update_out.updated_cells == 2

    if mode == "fake":
        assert isinstance(connector, FakeSheetsConnector)
        assert [c.operation for c in connector.calls] == ["read_sheet", "update_cells"]


@pytest.mark.parametrize("mode", ["fake", "real_mocked"])
def test_gmail_contract_and_body_char_limit(mode: str) -> None:
    long_body = "x" * 200
    connector = (
        FakeGmailConnector(
            messages=[
                {
                    "message_id": "m1",
                    "thread_id": "t1",
                    "sender": "lead@example.com",
                    "recipients": ["test@example.com"],
                    "subject": "Demo follow-up",
                    "snippet": "Hello lead",
                    "body": long_body,
                    "date": "Mon, 21 Dec 2026 10:00:00 +0530",
                }
            ]
        )
        if mode == "fake"
        else _make_mock_gmail(long_body)
    )
    search_out = connector.search_email(SearchEmailInput(query="demo", max_results=5))
    assert len(search_out.messages) == 1
    assert search_out.messages[0].message_id == "m1"

    msg_out = connector.read_email(ReadEmailInput(message_id="m1", max_body_chars=50))
    assert len(msg_out.body) == 50
    assert msg_out.truncated is True

    draft_out = connector.create_draft(
        CreateDraftInput(to=["lead@example.com"], subject="Re: Demo", body="Draft text")
    )
    assert draft_out.draft_id

    send_out = connector.send_email(
        SendEmailInput(to=["lead@example.com"], subject="Re: Demo", body="Sent text")
    )
    assert send_out.status == "sent"
    assert send_out.message_id

    if mode == "fake":
        assert isinstance(connector, FakeGmailConnector)
        assert [c.operation for c in connector.calls] == [
            "search_email",
            "read_email",
            "create_draft",
            "send_email",
        ]


@pytest.mark.parametrize("mode", ["fake", "real_mocked"])
def test_calendar_contract(mode: str) -> None:
    connector = (
        FakeCalendarConnector(
            busy_intervals=[
                (
                    datetime(2026, 12, 24, 10, 0, tzinfo=UTC),
                    datetime(2026, 12, 24, 11, 0, tzinfo=UTC),
                )
            ]
        )
        if mode == "fake"
        else _make_mock_calendar()
    )
    free_out = connector.find_free_slots(
        FindFreeSlotsInput(
            time_min=datetime(2026, 12, 24, 9, 0, tzinfo=UTC),
            time_max=datetime(2026, 12, 24, 12, 0, tzinfo=UTC),
            duration_minutes=30,
            time_zone="UTC",
        )
    )
    assert len(free_out.slots) >= 2
    assert all((slot.end - slot.start) >= timedelta(minutes=30) for slot in free_out.slots)

    evt_out = connector.create_event(
        CreateEventInput(
            title="Review",
            start=datetime(2026, 12, 24, 11, 0, tzinfo=UTC),
            end=datetime(2026, 12, 24, 11, 30, tzinfo=UTC),
            time_zone="UTC",
        )
    )
    assert evt_out.event_id

    if mode == "fake":
        assert isinstance(connector, FakeCalendarConnector)
        assert [c.operation for c in connector.calls] == ["find_free_slots", "create_event"]


# ---------------------------------------------------------------------------
# Retry & timeout safety tests
# ---------------------------------------------------------------------------


def test_send_email_timeout_is_never_retried_and_marked_unknown() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("timed out after send", request=request)

    connector = GoogleGmailConnector(
        access_token="tok",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    result = connector.send_email(
        SendEmailInput(to=["lead@example.com"], subject="Hello", body="Important message")
    )
    assert attempts == 1, "Timed-out send_email must NEVER be retried blindly"
    assert result.status == "unknown"
    assert result.message_id is None


def test_read_sheet_retries_transient_503_with_backoff() -> None:
    attempts = 0
    sleeps: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(503, json={"error": {"message": "Service unavailable"}})
        return httpx.Response(200, json={"range": "Leads!A1:A1", "values": [["ok"]]})

    connector = GoogleSheetsConnector(
        access_token="tok",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep_fn=sleeps.append,
    )
    result = connector.read_sheet(ReadSheetInput(spreadsheet_id="s1", cell_range="Leads!A1:A1"))
    assert attempts == 3
    assert result.rows == [["ok"]]
    assert len(sleeps) == 2
    assert sleeps[1] > sleeps[0]


def test_connector_401_raises_auth_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Invalid Credentials"}})

    connector = GoogleSheetsConnector(
        access_token="expired",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(ConnectorAuthError):
        connector.read_sheet(ReadSheetInput(spreadsheet_id="s1", cell_range="Leads!A1:A2"))


# ---------------------------------------------------------------------------
# Token refresh helper & staging UI hidden-button fix
# ---------------------------------------------------------------------------


def test_oauth_refresh_token_success_and_invalid_grant() -> None:
    def ok_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"access_token": "ya29.new-token", "expires_in": 3600})

    client_ok = RealGoogleOAuthClient(
        client_id="cid",
        client_secret="".join(["sec", "-value"]),
        http_client=httpx.Client(transport=httpx.MockTransport(ok_handler)),
    )
    refreshed = client_ok.refresh_access_token("".join(["1//04", "old-refresh"]))
    assert refreshed.access_token == "ya29.new-token"
    assert refreshed.expires_in == 3600

    def expired_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    client_bad = RealGoogleOAuthClient(
        client_id="cid",
        client_secret="".join(["sec", "-value"]),
        http_client=httpx.Client(transport=httpx.MockTransport(expired_handler)),
    )
    with pytest.raises(OAuthExchangeError, match="reconnect"):
        client_bad.refresh_access_token("".join(["1//04", "expired-refresh"]))


def test_staging_page_hidden_class_overrides_button_display() -> None:
    html_path = Path(__file__).resolve().parents[4] / "apps" / "web" / "index.html"
    content = html_path.read_text(encoding="utf-8")
    assert ".hidden { display: none !important; }" in content
