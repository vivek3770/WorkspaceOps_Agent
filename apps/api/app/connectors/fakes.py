"""Deterministic fake connectors that record every call for testing and demo mode."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from apps.api.app.connectors.base import CalendarConnector, GmailConnector, SheetsConnector
from apps.api.app.connectors.models import (
    CreateDraftInput,
    CreateDraftOutput,
    CreateEventInput,
    CreateEventOutput,
    EmailSummary,
    FindFreeSlotsInput,
    FindFreeSlotsOutput,
    ReadEmailInput,
    ReadEmailOutput,
    ReadSheetInput,
    ReadSheetOutput,
    SearchEmailInput,
    SearchEmailOutput,
    SendEmailInput,
    SendEmailOutput,
    TimeSlot,
    UpdateCellsInput,
    UpdateCellsOutput,
)


@dataclass(frozen=True)
class RecordedCall:
    operation: str
    args: dict[str, Any]


def compute_free_slots(
    *,
    time_min: datetime,
    time_max: datetime,
    busy_intervals: list[tuple[datetime, datetime]],
    duration_minutes: int,
    time_zone: str,
) -> list[TimeSlot]:
    """Compute open slots inside [time_min, time_max] excluding busy intervals."""
    tz = ZoneInfo(time_zone)
    start_utc = time_min.astimezone(UTC)
    end_utc = time_max.astimezone(UTC)
    duration = timedelta(minutes=duration_minutes)

    normalized_busy = sorted(
        (b_start.astimezone(UTC), b_end.astimezone(UTC))
        for b_start, b_end in busy_intervals
        if b_end.astimezone(UTC) > start_utc and b_start.astimezone(UTC) < end_utc
    )

    slots: list[TimeSlot] = []
    cursor = start_utc
    for b_start, b_end in normalized_busy:
        if b_start > cursor and (b_start - cursor) >= duration:
            slots.append(TimeSlot(start=cursor.astimezone(tz), end=b_start.astimezone(tz)))
        if b_end > cursor:
            cursor = b_end
    if end_utc > cursor and (end_utc - cursor) >= duration:
        slots.append(TimeSlot(start=cursor.astimezone(tz), end=end_utc.astimezone(tz)))
    return slots


class FakeSheetsConnector(SheetsConnector):
    def __init__(self, sheets: dict[str, dict[str, list[list[str]]]] | None = None) -> None:
        self._sheets = sheets or {}
        self.calls: list[RecordedCall] = []

    def read_sheet(self, data: ReadSheetInput) -> ReadSheetOutput:
        self.calls.append(RecordedCall("read_sheet", data.model_dump()))
        rows = self._sheets.get(data.spreadsheet_id, {}).get(data.cell_range, [])
        truncated = len(rows) > data.max_rows
        return ReadSheetOutput(
            spreadsheet_id=data.spreadsheet_id,
            cell_range=data.cell_range,
            rows=rows[: data.max_rows],
            truncated=truncated,
        )

    def update_cells(self, data: UpdateCellsInput) -> UpdateCellsOutput:
        self.calls.append(RecordedCall("update_cells", data.model_dump()))
        self._sheets.setdefault(data.spreadsheet_id, {})[data.cell_range] = data.values
        return UpdateCellsOutput(
            spreadsheet_id=data.spreadsheet_id,
            updated_range=data.cell_range,
            updated_cells=sum(len(row) for row in data.values),
        )


class FakeGmailConnector(GmailConnector):
    def __init__(self, messages: list[dict[str, Any]] | None = None) -> None:
        self._messages = list(messages or [])
        self.drafts: list[CreateDraftInput] = []
        self.sent: list[SendEmailInput] = []
        self.calls: list[RecordedCall] = []

    def search_email(self, data: SearchEmailInput) -> SearchEmailOutput:
        self.calls.append(RecordedCall("search_email", data.model_dump()))
        q = data.query.lower()
        matches: list[EmailSummary] = []
        for msg in self._messages:
            haystack = " ".join(
                [
                    str(msg.get("subject", "")),
                    str(msg.get("body", "")),
                    str(msg.get("sender", "")),
                    str(msg.get("snippet", "")),
                ]
            ).lower()
            if q in haystack:
                matches.append(
                    EmailSummary(
                        message_id=str(msg["message_id"]),
                        thread_id=str(msg.get("thread_id", msg["message_id"])),
                        sender=str(msg.get("sender", "")),
                        subject=str(msg.get("subject", "")),
                        snippet=str(msg.get("snippet", "")),
                        date=str(msg.get("date", "")),
                    )
                )
            if len(matches) >= data.max_results:
                break
        return SearchEmailOutput(messages=matches)

    def read_email(self, data: ReadEmailInput) -> ReadEmailOutput:
        self.calls.append(RecordedCall("read_email", data.model_dump()))
        for msg in self._messages:
            if str(msg["message_id"]) == data.message_id:
                body = str(msg.get("body", ""))
                truncated = len(body) > data.max_body_chars
                return ReadEmailOutput(
                    message_id=str(msg["message_id"]),
                    thread_id=str(msg.get("thread_id", msg["message_id"])),
                    sender=str(msg.get("sender", "")),
                    recipients=list(msg.get("recipients", [])),
                    subject=str(msg.get("subject", "")),
                    date=str(msg.get("date", "")),
                    body=body[: data.max_body_chars],
                    truncated=truncated,
                )
        raise KeyError(f"Message not found: {data.message_id}")

    def create_draft(self, data: CreateDraftInput) -> CreateDraftOutput:
        self.calls.append(RecordedCall("create_draft", data.model_dump()))
        self.drafts.append(data)
        idx = len(self.drafts)
        return CreateDraftOutput(draft_id=f"fake-draft-{idx}", message_id=f"fake-draft-msg-{idx}")

    def send_email(self, data: SendEmailInput) -> SendEmailOutput:
        self.calls.append(RecordedCall("send_email", data.model_dump()))
        self.sent.append(data)
        idx = len(self.sent)
        return SendEmailOutput(
            status="sent",
            message_id=f"fake-sent-{idx}",
            thread_id=data.thread_id or f"fake-thread-{idx}",
        )


class FakeCalendarConnector(CalendarConnector):
    def __init__(self, busy_intervals: list[tuple[datetime, datetime]] | None = None) -> None:
        self._busy_intervals = list(busy_intervals or [])
        self.events: list[CreateEventInput] = []
        self.calls: list[RecordedCall] = []

    def find_free_slots(self, data: FindFreeSlotsInput) -> FindFreeSlotsOutput:
        self.calls.append(RecordedCall("find_free_slots", data.model_dump()))
        slots = compute_free_slots(
            time_min=data.time_min,
            time_max=data.time_max,
            busy_intervals=self._busy_intervals,
            duration_minutes=data.duration_minutes,
            time_zone=data.time_zone,
        )
        return FindFreeSlotsOutput(
            calendar_id=data.calendar_id,
            time_zone=data.time_zone,
            slots=slots,
        )

    def create_event(self, data: CreateEventInput) -> CreateEventOutput:
        self.calls.append(RecordedCall("create_event", data.model_dump()))
        self.events.append(data)
        tz = ZoneInfo(data.time_zone)
        idx = len(self.events)
        return CreateEventOutput(
            event_id=f"fake-event-{idx}",
            html_link=f"https://calendar.google.com/event?eid=fake-{idx}",
            title=data.title,
            start=data.start.astimezone(tz),
            end=data.end.astimezone(tz),
            time_zone=data.time_zone,
        )
