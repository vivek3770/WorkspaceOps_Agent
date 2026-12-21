"""Strict Pydantic input and output models for all 8 connector actions."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator, model_validator

# Deliberately simple, safe email check (no extra email-validator dependency needed).
_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
# Accepts e.g. `A1:D10`, `Leads!A1:D20`, or `'My Sheet'!A1:B5`.
_A1_RANGE_RE = re.compile(
    r"^(?:(?:'[^']+'|[A-Za-z0-9_ ]+)!)?([A-Za-z]{1,3})(\d{1,6}):([A-Za-z]{1,3})(\d{1,6})$"
)

DEFAULT_MAX_SHEET_ROWS = 200
MAX_SHEET_RANGE_CELLS = 5000
DEFAULT_MAX_EMAIL_CHARS = 8000
MAX_EMAIL_RECIPIENTS = 10


def _col_to_index(col: str) -> int:
    total = 0
    for ch in col.upper():
        total = total * 26 + (ord(ch) - ord("A") + 1)
    return total


def _validate_a1_range(cell_range: str) -> str:
    cleaned = cell_range.strip()
    match = _A1_RANGE_RE.match(cleaned)
    if not match:
        raise ValueError("Range must be valid bounded A1 notation (e.g. Leads!A1:D20)")
    col1, row1_s, col2, row2_s = match.groups()
    row1, row2 = int(row1_s), int(row2_s)
    c1, c2 = _col_to_index(col1), _col_to_index(col2)
    if row1 < 1 or row2 < row1 or c2 < c1:
        raise ValueError("Range end must not come before range start")
    num_cells = (row2 - row1 + 1) * (c2 - c1 + 1)
    if num_cells > MAX_SHEET_RANGE_CELLS:
        raise ValueError(f"Requested range ({num_cells} cells) exceeds max {MAX_SHEET_RANGE_CELLS}")
    return cleaned


def _validate_email_list(addresses: list[str]) -> list[str]:
    if not addresses:
        raise ValueError("At least one email address is required")
    if len(addresses) > MAX_EMAIL_RECIPIENTS:
        raise ValueError(f"At most {MAX_EMAIL_RECIPIENTS} recipients are allowed per message")
    cleaned: list[str] = []
    for raw in addresses:
        addr = raw.strip()
        if not _EMAIL_RE.match(addr):
            raise ValueError(f"Invalid email address: {addr!r}")
        cleaned.append(addr)
    return cleaned


def _validate_timezone(tz_name: str) -> str:
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown IANA time zone: {tz_name!r}") from exc
    return tz_name


def _require_tz_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Datetime must be timezone-aware (include offset or ZoneInfo)")
    return dt


# ---------------------------------------------------------------------------
# Google Sheets
# ---------------------------------------------------------------------------


class ReadSheetInput(BaseModel):
    spreadsheet_id: str = Field(min_length=1, max_length=256)
    cell_range: str = Field(min_length=3, max_length=128)
    max_rows: int = Field(default=DEFAULT_MAX_SHEET_ROWS, ge=1, le=500)

    @field_validator("cell_range")
    @classmethod
    def check_range(cls, value: str) -> str:
        return _validate_a1_range(value)


class ReadSheetOutput(BaseModel):
    spreadsheet_id: str
    cell_range: str
    rows: list[list[str]]
    truncated: bool = False


class UpdateCellsInput(BaseModel):
    spreadsheet_id: str = Field(min_length=1, max_length=256)
    cell_range: str = Field(min_length=3, max_length=128)
    values: list[list[str]] = Field(min_length=1, max_length=DEFAULT_MAX_SHEET_ROWS)

    @field_validator("cell_range")
    @classmethod
    def check_range(cls, value: str) -> str:
        return _validate_a1_range(value)


class UpdateCellsOutput(BaseModel):
    spreadsheet_id: str
    updated_range: str
    updated_cells: int


# ---------------------------------------------------------------------------
# Gmail
# ---------------------------------------------------------------------------


class SearchEmailInput(BaseModel):
    query: str = Field(min_length=1, max_length=512)
    max_results: int = Field(default=10, ge=1, le=50)


class EmailSummary(BaseModel):
    message_id: str
    thread_id: str
    sender: str = ""
    subject: str = ""
    snippet: str = ""
    date: str = ""


class SearchEmailOutput(BaseModel):
    messages: list[EmailSummary]


class ReadEmailInput(BaseModel):
    message_id: str = Field(min_length=1, max_length=256)
    max_body_chars: int = Field(default=DEFAULT_MAX_EMAIL_CHARS, ge=1, le=50_000)


class ReadEmailOutput(BaseModel):
    message_id: str
    thread_id: str
    sender: str
    recipients: list[str]
    subject: str
    date: str
    body: str
    truncated: bool = False


class CreateDraftInput(BaseModel):
    to: list[str]
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=50_000)
    thread_id: str | None = None

    @field_validator("to")
    @classmethod
    def check_to(cls, value: list[str]) -> list[str]:
        return _validate_email_list(value)


class CreateDraftOutput(BaseModel):
    draft_id: str
    message_id: str | None = None


class SendEmailInput(BaseModel):
    to: list[str]
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=50_000)
    thread_id: str | None = None

    @field_validator("to")
    @classmethod
    def check_to(cls, value: list[str]) -> list[str]:
        return _validate_email_list(value)


class SendEmailOutput(BaseModel):
    status: Literal["sent", "unknown"]
    message_id: str | None = None
    thread_id: str | None = None
    detail: str = ""


# ---------------------------------------------------------------------------
# Google Calendar
# ---------------------------------------------------------------------------


class FindFreeSlotsInput(BaseModel):
    time_min: datetime
    time_max: datetime
    duration_minutes: int = Field(default=30, ge=5, le=480)
    time_zone: str = Field(default="UTC")
    calendar_id: str = Field(default="primary", min_length=1, max_length=256)

    @field_validator("time_min", "time_max")
    @classmethod
    def check_tz_aware(cls, value: datetime) -> datetime:
        return _require_tz_aware(value)

    @field_validator("time_zone")
    @classmethod
    def check_tz(cls, value: str) -> str:
        return _validate_timezone(value)

    @model_validator(mode="after")
    def check_order(self) -> FindFreeSlotsInput:
        if self.time_max <= self.time_min:
            raise ValueError("time_max must be strictly after time_min")
        return self


class TimeSlot(BaseModel):
    start: datetime
    end: datetime


class FindFreeSlotsOutput(BaseModel):
    calendar_id: str
    time_zone: str
    slots: list[TimeSlot]


class CreateEventInput(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    start: datetime
    end: datetime
    time_zone: str = Field(default="UTC")
    description: str = Field(default="", max_length=5000)
    attendees: list[str] = Field(default_factory=list)
    calendar_id: str = Field(default="primary", min_length=1, max_length=256)

    @field_validator("start", "end")
    @classmethod
    def check_tz_aware(cls, value: datetime) -> datetime:
        return _require_tz_aware(value)

    @field_validator("time_zone")
    @classmethod
    def check_tz(cls, value: str) -> str:
        return _validate_timezone(value)

    @field_validator("attendees")
    @classmethod
    def check_attendees(cls, value: list[str]) -> list[str]:
        if not value:
            return []
        return _validate_email_list(value)

    @model_validator(mode="after")
    def check_order(self) -> CreateEventInput:
        if self.end <= self.start:
            raise ValueError("end must be strictly after start")
        return self


class CreateEventOutput(BaseModel):
    event_id: str
    html_link: str | None = None
    title: str
    start: datetime
    end: datetime
    time_zone: str
