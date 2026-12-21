"""Abstract connector interfaces for Sheets, Gmail, and Calendar."""

from __future__ import annotations

from abc import ABC, abstractmethod

from apps.api.app.connectors.models import (
    CreateDraftInput,
    CreateDraftOutput,
    CreateEventInput,
    CreateEventOutput,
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
    UpdateCellsInput,
    UpdateCellsOutput,
)


class SheetsConnector(ABC):
    @abstractmethod
    def read_sheet(self, data: ReadSheetInput) -> ReadSheetOutput:
        """Read bounded rows from a Google Sheet."""

    @abstractmethod
    def update_cells(self, data: UpdateCellsInput) -> UpdateCellsOutput:
        """Write literal values to a Google Sheet range."""


class GmailConnector(ABC):
    @abstractmethod
    def search_email(self, data: SearchEmailInput) -> SearchEmailOutput:
        """Search Gmail messages using Gmail query syntax."""

    @abstractmethod
    def read_email(self, data: ReadEmailInput) -> ReadEmailOutput:
        """Read a single email with body size truncation."""

    @abstractmethod
    def create_draft(self, data: CreateDraftInput) -> CreateDraftOutput:
        """Create a Gmail draft."""

    @abstractmethod
    def send_email(self, data: SendEmailInput) -> SendEmailOutput:
        """Send an email exactly once; return status='unknown' on timeout."""


class CalendarConnector(ABC):
    @abstractmethod
    def find_free_slots(self, data: FindFreeSlotsInput) -> FindFreeSlotsOutput:
        """Find available calendar slots using free/busy data."""

    @abstractmethod
    def create_event(self, data: CreateEventInput) -> CreateEventOutput:
        """Create a calendar event preserving its time zone."""
