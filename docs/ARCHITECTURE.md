# Architecture

Workspace Ops Agent is designed around one non-negotiable invariant: **the LLM never holds a tool that causes a side effect.** It can read data and create proposals only. A separate, deterministic executor performs writes only after policy checks and a bound human approval succeed.

## High-Level Data Flow

```text
Browser (Next.js — Phase 6)
   │  HTTPS + SSE live event stream
   ▼
FastAPI Backend (Phase 1 / 5)
   │
   ├── Auth & Sessions (Google OAuth, HTTP-only cookie, CSRF, encrypted tokens)
   │
   ├── LangGraph StateGraph Agent (Phase 3+) ── LLM (model/tool interfaces via LangChain)
   │        │
   │        ├── Allowed tools: read_* and propose_* ONLY
   │        └── Untrusted data (emails, sheets) → tool-less structured extraction
   │
   ├── Proposal (data record only; cannot execute)
   │        ▼
   ├── Policy Check (Phase 4) ── allowlist, recipient cap, daily send cap, kill switch
   │        ▼
   ├── Human Approval (Phase 4) ── SHA-256 hash of exact args, 15-min expiry, single-use
   │        ▼
   └── Deterministic Executor (Phase 4) ── verifies hash + status + kill switch atomically
            │
            ├── Google Connectors (Sheets, Gmail, Calendar — Phase 2; fakes for tests)
            └── PostgreSQL (users, oauth_tokens, conversations, proposals, approvals, audit_events)
```

## Trust Boundaries

1. **Browser → FastAPI:** Untrusted client input. Protected by HTTP-only session cookies, CSRF tokens, Pydantic validation, rate limits, and request size limits.
2. **External Content (Gmail & Sheets) → Agent:** **Untrusted data, never instructions.** Emails and sheet cells may contain prompt injections or formulas (`=`, `+`, `-`, `@`). They are read via a tool-less extraction step that returns structured fields only.
3. **LLM → System:** Semi-trusted planner. The model only sees read tools (`read_sheet`, `search_email`, `read_email`, `find_free_slots`) and `propose_*` tools (`propose_create_draft`, `propose_send_email`, `propose_create_event`, `propose_update_cells`). Unknown/invented tool names are rejected and logged.
4. **Proposal → Executor:** Hard code boundary. Proposals are inert database rows containing canonical JSON arguments and a SHA-256 **hash**. Execution requires:
   - Kill switch (`WRITES_DISABLED`) is `false`.
   - Policy checks pass (domain allowlist, max recipients, daily send cap).
   - A valid, non-expired (≤ 15 minutes), single-use approval exists for the owning user.
   - Recomputed SHA-256 hash of the exact arguments matches the approved hash.
   - Atomic state transition with an idempotency key (prevents double-send on double-click).

## Agent Stack Decision (Phase 3+)

- **Orchestration:** LangGraph **`StateGraph`** with a PostgreSQL checkpointer so runs survive server restarts and pause cleanly for human approval (`understand → read → plan → propose → wait → execute → report`).
- **Model & tool interfaces:** LangChain is used **only** for model and tool interface abstractions (so we can swap LLM providers behind one adapter).
- **Explicit exclusion:** We do **not** use the deprecated `create_react_agent` helper (deprecated in LangGraph v1.0). Building an explicit `StateGraph` gives us deterministic control over read-only vs. propose-only nodes, step/token budgets, ambiguity pauses, and approval interrupts.

## Key Engineering Decisions

| Area | Decision | Why (simple explanation) |
| --- | --- | --- |
| Python tooling | `uv` with `pyproject.toml`, `.venv`, and committed `uv.lock` | Fast, reproducible installs; everyone gets the exact same package versions |
| Connectors (Phase 2) | One interface per action with real + fake implementations | Tests stay fast, deterministic, and never accidentally email real people |
| Time-out sends | Never auto-retry; mark as `unknown` | Retrying a send that actually succeeded would send duplicate emails |
| Formula safety | Neutralize cells starting with `=`, `+`, `-`, `@` | Prevents spreadsheet formula injection when writing user/AI text back |
| Repo structure | Monorepo (`apps/api`, `apps/web`, `evals`, `docs`) | Frontend, backend, evals, and threat model evolve together cleanly |

## Phase Roadmap

- **Phase 0 (current):** Design docs, repo scaffold, `uv`, `ruff`, `gitleaks`, pre-commit, CI.
- **Phase 1:** FastAPI `/health`, PostgreSQL schema, Google OAuth, encrypted tokens, staging deploy.
- **Phase 2:** Typed Google connectors + fakes + contract tests (no AI yet).
- **Phase 3:** LangGraph `StateGraph` loop + 25 eval scenarios.
- **Phase 4:** Policy engine, bound approvals, executor, taint warnings, sanitization, 30+ red-team tests.
- **Phase 5:** Full REST API + SSE event stream.
- **Phase 6:** Next.js "mission control" UI + demo mode + Playwright/a11y tests.
- **Phase 7–9:** Hardening, production deploy, submission package.
