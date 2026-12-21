"""Real Google Calendar API v3 REST connector."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from apps.api.app.connectors.base import CalendarConnector
from apps.api.app.connectors.fakes import compute_free_slots
from apps.api.app.connectors.http_helpers import request_once, request_with_retry
from apps.api.app.connectors.models import (
    CreateEventInput,
    CreateEventOutput,
    FindFreeSlotsInput,
    FindFreeSlotsOutput,
)

CALENDAR_BASE_URL = "https://www.googleapis.com/calendar/v3"


def _parse_rfc3339(value: str) -> datetime:
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    return datetime.fromisoformat(value)


class GoogleCalendarConnector(CalendarConnector):
    """Calendar connector using `freeBusy` (calendar.freebusy) and `events.insert`."""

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

    def find_free_slots(self, data: FindFreeSlotsInput) -> FindFreeSlotsOutput:
        resp = request_with_retry(
            self._client,
            "POST",
            f"{CALENDAR_BASE_URL}/freeBusy",
            headers=self._headers,
            json_body={
                "timeMin": data.time_min.isoformat(),
                "timeMax": data.time_max.isoformat(),
                "timeZone": data.time_zone,
                "items": [{"id": data.calendar_id}],
            },
            timeout_seconds=self._timeout,
            sleep_fn=self._sleep_fn,
        )
        cal_data = resp.json().get("calendars", {}).get(data.calendar_id, {})
        busy = [
            (_parse_rfc3339(str(item["start"])), _parse_rfc3339(str(item["end"])))
            for item in cal_data.get("busy", []) or []
        ]
        slots = compute_free_slots(
            time_min=data.time_min,
            time_max=data.time_max,
            busy_intervals=busy,
            duration_minutes=data.duration_minutes,
            time_zone=data.time_zone,
        )
        return FindFreeSlotsOutput(
            calendar_id=data.calendar_id,
            time_zone=data.time_zone,
            slots=slots,
        )

    def create_event(self, data: CreateEventInput) -> CreateEventOutput:
        tz = ZoneInfo(data.time_zone)
        start_local = data.start.astimezone(tz)
        end_local = data.end.astimezone(tz)
        payload: dict[str, object] = {
            "summary": data.title,
            "description": data.description,
            "start": {"dateTime": start_local.isoformat(), "timeZone": data.time_zone},
            "end": {"dateTime": end_local.isoformat(), "timeZone": data.time_zone},
        }
        if data.attendees:
            payload["attendees"] = [{"email": email} for email in data.attendees]

        resp = request_once(
            self._client,
            "POST",
            f"{CALENDAR_BASE_URL}/calendars/{quote(data.calendar_id, safe='')}/events",
            headers=self._headers,
            json_body=payload,
            timeout_seconds=self._timeout,
        )
        body = resp.json()
        return CreateEventOutput(
            event_id=str(body["id"]),
            html_link=str(body["htmlLink"]) if body.get("htmlLink") else None,
            title=str(body.get("summary", data.title)),
            start=start_local,
            end=end_local,
            time_zone=data.time_zone,
        )
