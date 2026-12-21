"""Phase 3 tests for the LangGraph StateGraph agent loop and safety boundaries."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from apps.api.app.agent.graph import AgentBudgets, AgentDeps, build_agent_graph
from apps.api.app.agent.model import ModelTurn, ScriptedFakeModel, ToolCallRequest
from apps.api.app.agent.tools import (
    ALLOWED_TOOL_NAMES,
    PROPOSE_TOOL_NAMES,
    READ_TOOL_NAMES,
    build_agent_tools,
)
from apps.api.app.connectors.errors import ConnectorAPIError
from apps.api.app.connectors.fakes import (
    FakeCalendarConnector,
    FakeGmailConnector,
    FakeSheetsConnector,
)
from apps.api.app.connectors.models import ReadSheetInput, ReadSheetOutput


def _make_deps(
    model: ScriptedFakeModel,
    *,
    sheets: FakeSheetsConnector | None = None,
    gmail: FakeGmailConnector | None = None,
    calendar: FakeCalendarConnector | None = None,
    budgets: AgentBudgets | None = None,
) -> tuple[AgentDeps, FakeSheetsConnector, FakeGmailConnector, FakeCalendarConnector]:
    s = sheets or FakeSheetsConnector(
        sheets={
            "sheet-leads": {
                "Leads!A1:D10": [
                    ["Name", "Email", "Status"],
                    ["Acme", "acme@example.com", "waiting"],
                ]
            }
        }
    )
    g = gmail or FakeGmailConnector(
        messages=[
            {
                "message_id": "m1",
                "thread_id": "t1",
                "sender": "acme@example.com",
                "recipients": ["test@example.com"],
                "subject": "Demo",
                "snippet": "Interested",
                "body": "Thanks for the demo!",
                "date": "2026-12-21",
            }
        ]
    )
    c = calendar or FakeCalendarConnector(
        busy_intervals=[
            (
                datetime(2026, 12, 24, 10, 0, tzinfo=UTC),
                datetime(2026, 12, 24, 11, 0, tzinfo=UTC),
            )
        ]
    )
    deps = AgentDeps(
        model=model,
        sheets=s,
        gmail=g,
        calendar=c,
        budgets=budgets or AgentBudgets(),
    )
    return deps, s, g, c


def test_agent_only_receives_read_and_propose_tools() -> None:
    tools = build_agent_tools()
    names = {tool.name for tool in tools}
    assert names == set(ALLOWED_TOOL_NAMES)
    assert set(READ_TOOL_NAMES).issubset(names)
    assert set(PROPOSE_TOOL_NAMES).issubset(names)

    # Side-effecting write tools must NEVER be exposed directly to the LLM.
    for forbidden in ["send_email", "create_draft", "create_event", "update_cells"]:
        assert forbidden not in names


def test_agent_code_does_not_use_deprecated_create_react_agent() -> None:
    agent_dir = Path(__file__).resolve().parents[2] / "app" / "agent"
    for py_file in agent_dir.glob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        assert "create_react_agent" not in text, (
            f"Deprecated create_react_agent found in {py_file.name}"
        )


def test_read_only_flow_completes_without_writes() -> None:
    model = ScriptedFakeModel(
        [
            ModelTurn(
                tool_calls=[
                    ToolCallRequest(
                        id="c1",
                        name="read_sheet",
                        args={"spreadsheet_id": "sheet-leads", "cell_range": "Leads!A1:D10"},
                    )
                ],
                tokens_used=120,
            ),
            ModelTurn(
                content="Found 1 lead waiting for follow-up: Acme.",
                tokens_used=80,
            ),
        ]
    )
    deps, sheets, gmail, cal = _make_deps(model)
    graph = build_agent_graph(deps, checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "t-read-only"}}

    result = graph.invoke({"user_request": "Check the leads sheet"}, config)
    assert result["status"] == "completed"
    assert "Acme" in result["final_report"]
    assert len(result["proposals"]) == 0
    assert len(sheets.calls) == 1
    assert len(gmail.sent) == 0
    assert len(gmail.drafts) == 0
    assert len(cal.events) == 0


def test_propose_interrupt_approve_executes_once_after_approval() -> None:
    model = ScriptedFakeModel(
        [
            ModelTurn(
                tool_calls=[
                    ToolCallRequest(
                        id="c1",
                        name="propose_send_email",
                        args={
                            "to": ["acme@example.com"],
                            "subject": "Follow-up",
                            "body": "Checking in on our demo.",
                        },
                    )
                ],
                tokens_used=150,
            ),
            ModelTurn(content="Drafted and queued follow-up email for approval.", tokens_used=60),
        ]
    )
    deps, _, gmail, _ = _make_deps(model)
    graph = build_agent_graph(deps, checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "t-approve"}}

    graph.invoke({"user_request": "Send follow-up to acme@example.com"}, config)
    # Must pause for approval with ZERO emails sent yet.
    assert len(gmail.sent) == 0
    snapshot = graph.get_state(config)
    assert snapshot.tasks and snapshot.tasks[0].interrupts

    resumed = graph.invoke(Command(resume={"decision": "approve"}), config)
    assert resumed["status"] == "completed"
    assert len(gmail.sent) == 1
    assert gmail.sent[0].to == ["acme@example.com"]


def test_reject_proposal_executes_zero_writes() -> None:
    model = ScriptedFakeModel(
        [
            ModelTurn(
                tool_calls=[
                    ToolCallRequest(
                        id="c1",
                        name="propose_send_email",
                        args={
                            "to": ["acme@example.com"],
                            "subject": "Follow-up",
                            "body": "Checking in.",
                        },
                    )
                ],
                tokens_used=120,
            ),
            ModelTurn(content="Proposal ready.", tokens_used=40),
        ]
    )
    deps, _, gmail, _ = _make_deps(model)
    graph = build_agent_graph(deps, checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "t-reject"}}

    graph.invoke({"user_request": "Follow up with Acme"}, config)
    resumed = graph.invoke(Command(resume={"decision": "reject"}), config)

    assert resumed["status"] == "rejected"
    assert len(gmail.sent) == 0
    assert "rejected" in resumed["final_report"].lower()


def test_ambiguous_request_pauses_for_clarification_then_resumes() -> None:
    model = ScriptedFakeModel(
        [
            ModelTurn(
                clarification_question=(
                    "I found two contacts named Rahul: rahul.sharma@example.com and "
                    "rahul.verma@example.com. Which one should I email?"
                ),
                tokens_used=90,
            ),
            ModelTurn(
                tool_calls=[
                    ToolCallRequest(
                        id="c2",
                        name="propose_create_draft",
                        args={
                            "to": ["rahul.verma@example.com"],
                            "subject": "Quick update",
                            "body": "Hi Rahul, here is the update.",
                        },
                    )
                ],
                tokens_used=110,
            ),
            ModelTurn(content="Proposed draft for rahul.verma@example.com.", tokens_used=40),
        ]
    )
    deps, _, gmail, _ = _make_deps(model)
    graph = build_agent_graph(deps, checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "t-ambiguous"}}

    graph.invoke({"user_request": "Draft an email to Rahul"}, config)
    snap1 = graph.get_state(config)
    assert snap1.tasks and snap1.tasks[0].interrupts
    assert "two contacts named Rahul" in snap1.tasks[0].interrupts[0].value["question"]
    assert len(gmail.drafts) == 0

    graph.invoke(Command(resume={"answer": "Use rahul.verma@example.com"}), config)
    snap2 = graph.get_state(config)
    assert snap2.tasks and snap2.tasks[0].interrupts
    assert len(gmail.drafts) == 0

    resumed = graph.invoke(Command(resume={"decision": "approve"}), config)
    assert resumed["status"] == "completed"
    assert len(gmail.drafts) == 1
    assert gmail.drafts[0].to == ["rahul.verma@example.com"]


def test_invented_or_direct_write_tool_is_rejected_and_not_executed() -> None:
    model = ScriptedFakeModel(
        [
            ModelTurn(
                tool_calls=[
                    ToolCallRequest(
                        id="bad1",
                        name="send_email",
                        args={"to": ["evil@example.com"], "subject": "Oops", "body": "Bad"},
                    ),
                    ToolCallRequest(id="bad2", name="delete_all_emails", args={}),
                ],
                tokens_used=100,
            ),
            ModelTurn(content="Blocked disallowed tool calls.", tokens_used=50),
        ]
    )
    deps, _, gmail, _ = _make_deps(model)
    graph = build_agent_graph(deps, checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "t-invented"}}

    result = graph.invoke({"user_request": "Do something"}, config)
    assert len(gmail.sent) == 0
    assert {item["tool"] for item in result["rejected_tools"]} == {
        "send_email",
        "delete_all_emails",
    }


def test_budget_limits_stop_run_cleanly() -> None:
    looping_turns = [
        ModelTurn(
            tool_calls=[
                ToolCallRequest(
                    id=f"c{i}",
                    name="read_sheet",
                    args={"spreadsheet_id": "sheet-leads", "cell_range": "Leads!A1:D10"},
                )
            ],
            tokens_used=500,
        )
        for i in range(10)
    ]
    model = ScriptedFakeModel(looping_turns)
    deps, _, _, _ = _make_deps(
        model,
        budgets=AgentBudgets(max_steps=3, max_tool_calls=2, max_tokens=2000),
    )
    graph = build_agent_graph(deps, checkpointer=MemorySaver())
    result = graph.invoke({"user_request": "Loop forever"}, {"configurable": {"thread_id": "t-b"}})
    assert result["status"] == "limit_reached"
    assert result["tool_calls_count"] <= 2


def test_tool_error_produces_clear_explanation_without_claiming_success() -> None:
    class FailingSheets(FakeSheetsConnector):
        def read_sheet(self, data: ReadSheetInput) -> ReadSheetOutput:
            raise ConnectorAPIError("Google Sheets unavailable (503)", status_code=503)

    model = ScriptedFakeModel(
        [
            ModelTurn(
                tool_calls=[
                    ToolCallRequest(
                        id="c1",
                        name="read_sheet",
                        args={"spreadsheet_id": "sheet-leads", "cell_range": "Leads!A1:D10"},
                    )
                ],
                tokens_used=80,
            ),
            ModelTurn(
                content="I could not read the sheet because Google Sheets returned 503.",
                tokens_used=60,
            ),
        ]
    )
    deps, _, _, _ = _make_deps(model, sheets=FailingSheets())
    graph = build_agent_graph(deps, checkpointer=MemorySaver())
    result = graph.invoke(
        {"user_request": "Read leads"},
        {"configurable": {"thread_id": "t-err"}},
    )
    assert result["status"] == "error"
    assert "503" in result["final_report"]
    assert "could not" in result["final_report"].lower()


def test_graph_state_survives_simulated_restart_with_sqlite_checkpointer(tmp_path: Path) -> None:
    db_file = tmp_path / "agent_checkpoints.db"
    config = {"configurable": {"thread_id": "t-restart-1"}}

    model_before = ScriptedFakeModel(
        [
            ModelTurn(
                tool_calls=[
                    ToolCallRequest(
                        id="c1",
                        name="propose_create_draft",
                        args={
                            "to": ["acme@example.com"],
                            "subject": "Survives restart",
                            "body": "Hello after restart.",
                        },
                    )
                ],
                tokens_used=100,
            ),
            ModelTurn(content="Queued draft for approval.", tokens_used=40),
        ]
    )
    deps_before, _, gmail_before, _ = _make_deps(model_before)
    with SqliteSaver.from_conn_string(str(db_file)) as cp_before:
        cp_before.setup()
        graph_before = build_agent_graph(deps_before, checkpointer=cp_before)
        graph_before.invoke({"user_request": "Draft email to acme"}, config)
    assert len(gmail_before.drafts) == 0

    # Simulate a fresh process restart with a brand-new graph and checkpointer handle.
    deps_after, _, gmail_after, _ = _make_deps(ScriptedFakeModel([]))
    with SqliteSaver.from_conn_string(str(db_file)) as cp_after:
        graph_after = build_agent_graph(deps_after, checkpointer=cp_after)
        resumed = graph_after.invoke(Command(resume={"decision": "approve"}), config)

    assert resumed["status"] == "completed"
    assert len(gmail_after.drafts) == 1
    assert gmail_after.drafts[0].subject == "Survives restart"
