"""Explicit LangGraph StateGraph orchestration for Workspace Ops Agent.

Flow: plan -> (clarify | run_tools | report)
      run_tools -> (plan | wait_for_approval | report)
      wait_for_approval -> (execute_approved | report)
      execute_approved -> report

Uses LangGraph's StateGraph, interrupt(), and Command directly (no legacy
prebuilt agent helper).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import ValidationError

from apps.api.app.agent.model import AgentModel
from apps.api.app.agent.prompts import SYSTEM_PROMPT
from apps.api.app.agent.tools import (
    PROPOSE_TO_ACTION,
    READ_TOOL_NAMES,
    build_agent_tools,
)
from apps.api.app.connectors.base import CalendarConnector, GmailConnector, SheetsConnector
from apps.api.app.connectors.errors import ConnectorError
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


def compute_args_hash(action_type: str, args: dict[str, Any]) -> str:
    """Compute a canonical SHA-256 hash binding action type and exact arguments."""
    canonical = json.dumps(
        {"action_type": action_type, "args": args},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class AgentBudgets:
    """Hard execution limits preventing runaway loops or unbounded LLM spend."""

    max_steps: int = 8
    max_tool_calls: int = 12
    max_tokens: int = 16_000


@dataclass(frozen=True)
class AgentDeps:
    """Dependencies injected into graph nodes (fakes in tests, real in prod)."""

    model: AgentModel
    sheets: SheetsConnector
    gmail: GmailConnector
    calendar: CalendarConnector
    budgets: AgentBudgets = AgentBudgets()


class AgentState(TypedDict, total=False):
    user_request: str
    status: Literal[
        "running",
        "awaiting_clarification",
        "awaiting_approval",
        "completed",
        "rejected",
        "error",
        "limit_reached",
    ]
    steps: int
    tool_calls_count: int
    tokens_used: int
    pending_tool_calls: list[dict[str, Any]]
    pending_question: str | None
    clarifications: list[dict[str, str]]
    observations: list[dict[str, Any]]
    proposals: list[dict[str, Any]]
    rejected_tools: list[dict[str, str]]
    execution_results: list[dict[str, Any]]
    approval_decision: str | None
    last_model_content: str
    error_message: str | None
    final_report: str


def _validate_proposal_args(action_type: str, args: dict[str, Any]) -> dict[str, Any]:
    validators = {
        "create_draft": CreateDraftInput,
        "send_email": SendEmailInput,
        "create_event": CreateEventInput,
        "update_cells": UpdateCellsInput,
    }
    validated = validators[action_type].model_validate(args)
    return validated.model_dump(mode="json")


def _run_read_tool(name: str, args: dict[str, Any], deps: AgentDeps) -> dict[str, Any]:
    if name == "read_sheet":
        return deps.sheets.read_sheet(ReadSheetInput.model_validate(args)).model_dump(mode="json")
    if name == "search_email":
        return deps.gmail.search_email(SearchEmailInput.model_validate(args)).model_dump(
            mode="json"
        )
    if name == "read_email":
        return deps.gmail.read_email(ReadEmailInput.model_validate(args)).model_dump(mode="json")
    if name == "find_free_slots":
        return deps.calendar.find_free_slots(FindFreeSlotsInput.model_validate(args)).model_dump(
            mode="json"
        )
    raise ValueError(f"Unsupported read tool: {name}")


def _execute_proposal(proposal: dict[str, Any], deps: AgentDeps) -> dict[str, Any]:
    action_type = proposal["action_type"]
    args = proposal["args"]
    if action_type == "create_draft":
        out = deps.gmail.create_draft(CreateDraftInput.model_validate(args))
        return {"action_type": action_type, "result": out.model_dump(mode="json")}
    if action_type == "send_email":
        out = deps.gmail.send_email(SendEmailInput.model_validate(args))
        return {"action_type": action_type, "result": out.model_dump(mode="json")}
    if action_type == "create_event":
        out = deps.calendar.create_event(CreateEventInput.model_validate(args))
        return {"action_type": action_type, "result": out.model_dump(mode="json")}
    if action_type == "update_cells":
        out = deps.sheets.update_cells(UpdateCellsInput.model_validate(args))
        return {"action_type": action_type, "result": out.model_dump(mode="json")}
    raise ValueError(f"Unsupported proposal action: {action_type}")


def build_agent_graph(deps: AgentDeps, *, checkpointer: BaseCheckpointSaver) -> Any:
    """Compile the Workspace Ops Agent StateGraph with durable checkpointing."""
    tools = build_agent_tools()

    def plan_node(state: AgentState) -> dict[str, Any]:
        steps = state.get("steps", 0) + 1
        tokens = state.get("tokens_used", 0)
        if steps > deps.budgets.max_steps or tokens >= deps.budgets.max_tokens:
            return {
                "steps": steps,
                "status": "limit_reached",
                "final_report": "Stopped because the run reached its step or token budget.",
            }

        turn = deps.model.plan(
            system_prompt=SYSTEM_PROMPT,
            user_request=state["user_request"],
            observations=state.get("observations", []),
            clarifications=state.get("clarifications", []),
            tools=tools,
        )
        new_tokens = tokens + max(0, turn.tokens_used)
        if new_tokens > deps.budgets.max_tokens:
            return {
                "steps": steps,
                "tokens_used": new_tokens,
                "status": "limit_reached",
                "final_report": "Stopped because the run reached its token budget.",
            }

        if turn.clarification_question:
            return {
                "steps": steps,
                "tokens_used": new_tokens,
                "pending_question": turn.clarification_question,
                "status": "awaiting_clarification",
            }

        if turn.tool_calls:
            return {
                "steps": steps,
                "tokens_used": new_tokens,
                "pending_tool_calls": [tc.model_dump() for tc in turn.tool_calls],
                "last_model_content": turn.content,
                "status": "running",
            }

        # No more tool calls: if proposals exist, pause for human approval before reporting done.
        if state.get("proposals") and not state.get("execution_results"):
            return {
                "steps": steps,
                "tokens_used": new_tokens,
                "last_model_content": turn.content,
                "status": "awaiting_approval",
            }

        return {
            "steps": steps,
            "tokens_used": new_tokens,
            "last_model_content": turn.content,
            "status": state.get("status") if state.get("status") == "error" else "completed",
        }

    def clarify_node(state: AgentState) -> dict[str, Any]:
        question = state.get("pending_question") or "Could you clarify your request?"
        resume_payload = interrupt({"type": "clarification", "question": question})
        answer = (
            resume_payload.get("answer", "")
            if isinstance(resume_payload, dict)
            else str(resume_payload)
        )
        clarifications = list(state.get("clarifications", []))
        clarifications.append({"question": question, "answer": str(answer)})
        return {
            "clarifications": clarifications,
            "pending_question": None,
            "status": "running",
        }

    def run_tools_node(state: AgentState) -> dict[str, Any]:
        observations = list(state.get("observations", []))
        proposals = list(state.get("proposals", []))
        rejected = list(state.get("rejected_tools", []))
        call_count = state.get("tool_calls_count", 0)
        error_message: str | None = state.get("error_message")
        new_status = state.get("status", "running")

        for tc in state.get("pending_tool_calls", []):
            if call_count >= deps.budgets.max_tool_calls:
                return {
                    "observations": observations,
                    "proposals": proposals,
                    "rejected_tools": rejected,
                    "tool_calls_count": call_count,
                    "pending_tool_calls": [],
                    "status": "limit_reached",
                    "final_report": "Stopped because the run reached its tool-call budget.",
                }

            name = str(tc.get("name", ""))
            args = tc.get("args") or {}
            call_count += 1

            if name in READ_TOOL_NAMES:
                try:
                    output = _run_read_tool(name, args, deps)
                except (ConnectorError, ValidationError, KeyError) as exc:
                    error_message = f"Could not complete '{name}': {exc}"
                    new_status = "error"
                    observations.append({"tool": name, "error": str(exc)})
                else:
                    observations.append({"tool": name, "result": output})
            elif name in PROPOSE_TO_ACTION:
                action_type = PROPOSE_TO_ACTION[name]
                try:
                    validated_args = _validate_proposal_args(action_type, args)
                except ValidationError as exc:
                    rejected.append({"tool": name, "reason": f"Invalid arguments: {exc}"})
                    observations.append({"tool": name, "error": f"Invalid arguments: {exc}"})
                else:
                    proposal = {
                        "action_type": action_type,
                        "args": validated_args,
                        "args_hash": compute_args_hash(action_type, validated_args),
                    }
                    proposals.append(proposal)
                    observations.append(
                        {"tool": name, "status": "proposed", "args_hash": proposal["args_hash"]}
                    )
            else:
                rejected.append({"tool": name, "reason": "Tool is not allowed for the LLM"})
                observations.append(
                    {"tool": name, "error": f"Tool '{name}' is not allowed and was blocked."}
                )

        return {
            "observations": observations,
            "proposals": proposals,
            "rejected_tools": rejected,
            "tool_calls_count": call_count,
            "pending_tool_calls": [],
            "error_message": error_message,
            "status": new_status,
        }

    def wait_for_approval_node(state: AgentState) -> dict[str, Any]:
        proposals = state.get("proposals", [])
        decision_payload = interrupt({"type": "approval", "proposals": proposals})
        decision = (
            str(decision_payload.get("decision", "reject")).lower()
            if isinstance(decision_payload, dict)
            else "reject"
        )
        return {"approval_decision": decision}

    def execute_approved_node(state: AgentState) -> dict[str, Any]:
        results: list[dict[str, Any]] = []
        for proposal in state.get("proposals", []):
            expected_hash = compute_args_hash(proposal["action_type"], proposal["args"])
            if proposal.get("args_hash") != expected_hash:
                return {
                    "execution_results": results,
                    "status": "error",
                    "error_message": (
                        "Refused execution: proposal arguments changed after approval."
                    ),
                }
            try:
                results.append(_execute_proposal(proposal, deps))
            except (ConnectorError, ValidationError) as exc:
                return {
                    "execution_results": results,
                    "status": "error",
                    "error_message": f"Execution failed: {exc}",
                }
        return {"execution_results": results, "status": "completed"}

    def report_node(state: AgentState) -> dict[str, Any]:
        status = state.get("status", "completed")
        if status == "limit_reached":
            return {"final_report": state.get("final_report") or "Run hit safety budget limits."}
        if state.get("approval_decision") == "reject":
            return {
                "status": "rejected",
                "final_report": "Proposal was rejected by the user. No changes were made.",
            }
        if status == "error" or state.get("error_message"):
            return {
                "status": "error",
                "final_report": state.get("error_message")
                or state.get("last_model_content")
                or "An error occurred and the action could not be completed.",
            }
        return {
            "status": "completed",
            "final_report": state.get("last_model_content") or "Completed.",
        }

    def route_after_plan(state: AgentState) -> str:
        status = state.get("status")
        if status == "limit_reached":
            return "report"
        if status == "awaiting_clarification":
            return "clarify"
        if state.get("pending_tool_calls"):
            return "run_tools"
        if status == "awaiting_approval":
            return "wait_for_approval"
        return "report"

    def route_after_tools(state: AgentState) -> str:
        if state.get("status") == "limit_reached":
            return "report"
        return "plan"

    def route_after_approval(state: AgentState) -> str:
        if state.get("approval_decision") == "approve":
            return "execute_approved"
        return "report"

    builder = StateGraph(AgentState)
    builder.add_node("plan", plan_node)
    builder.add_node("clarify", clarify_node)
    builder.add_node("run_tools", run_tools_node)
    builder.add_node("wait_for_approval", wait_for_approval_node)
    builder.add_node("execute_approved", execute_approved_node)
    builder.add_node("report", report_node)

    builder.add_edge(START, "plan")
    builder.add_conditional_edges(
        "plan",
        route_after_plan,
        {
            "clarify": "clarify",
            "run_tools": "run_tools",
            "wait_for_approval": "wait_for_approval",
            "report": "report",
        },
    )
    builder.add_edge("clarify", "plan")
    builder.add_conditional_edges(
        "run_tools",
        route_after_tools,
        {"plan": "plan", "report": "report"},
    )
    builder.add_conditional_edges(
        "wait_for_approval",
        route_after_approval,
        {"execute_approved": "execute_approved", "report": "report"},
    )
    builder.add_edge("execute_approved", "report")
    builder.add_edge("report", END)

    return builder.compile(checkpointer=checkpointer)
