"""Agent tool definitions (READ tools and propose_* tools ONLY).

The LLM never receives a tool that performs a side effect. Side effects run
only inside the separate execution node after human approval.
"""

from __future__ import annotations

from langchain_core.tools import StructuredTool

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

READ_TOOL_NAMES: tuple[str, ...] = (
    "read_sheet",
    "search_email",
    "read_email",
    "find_free_slots",
)

PROPOSE_TOOL_NAMES: tuple[str, ...] = (
    "propose_create_draft",
    "propose_send_email",
    "propose_create_event",
    "propose_update_cells",
)

ALLOWED_TOOL_NAMES: tuple[str, ...] = READ_TOOL_NAMES + PROPOSE_TOOL_NAMES

# Maps each propose_* tool name to the inert action_type stored on a proposal.
PROPOSE_TO_ACTION: dict[str, str] = {
    "propose_create_draft": "create_draft",
    "propose_send_email": "send_email",
    "propose_create_event": "create_event",
    "propose_update_cells": "update_cells",
}


def _schema_placeholder(**kwargs: object) -> dict[str, object]:
    """Tool schema carrier only — actual execution is routed by the StateGraph."""
    return dict(kwargs)


def build_agent_tools() -> list[StructuredTool]:
    """Return the exact LangChain StructuredTool interfaces exposed to the model."""
    return [
        StructuredTool.from_function(
            func=_schema_placeholder,
            name="read_sheet",
            description="Read a bounded range of cells from a Google Sheet (read-only).",
            args_schema=ReadSheetInput,
        ),
        StructuredTool.from_function(
            func=_schema_placeholder,
            name="search_email",
            description="Search Gmail messages matching a query (read-only).",
            args_schema=SearchEmailInput,
        ),
        StructuredTool.from_function(
            func=_schema_placeholder,
            name="read_email",
            description="Read a single Gmail message as plain text (read-only).",
            args_schema=ReadEmailInput,
        ),
        StructuredTool.from_function(
            func=_schema_placeholder,
            name="find_free_slots",
            description="Find open calendar slots using free/busy data (read-only).",
            args_schema=FindFreeSlotsInput,
        ),
        StructuredTool.from_function(
            func=_schema_placeholder,
            name="propose_create_draft",
            description="Propose creating a Gmail draft. Requires human approval before execution.",
            args_schema=CreateDraftInput,
        ),
        StructuredTool.from_function(
            func=_schema_placeholder,
            name="propose_send_email",
            description="Propose sending an email. Requires human approval before execution.",
            args_schema=SendEmailInput,
        ),
        StructuredTool.from_function(
            func=_schema_placeholder,
            name="propose_create_event",
            description=(
                "Propose creating a calendar event. Requires human approval before execution."
            ),
            args_schema=CreateEventInput,
        ),
        StructuredTool.from_function(
            func=_schema_placeholder,
            name="propose_update_cells",
            description=(
                "Propose updating Google Sheet cells. Requires human approval before execution."
            ),
            args_schema=UpdateCellsInput,
        ),
    ]
