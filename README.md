# Workspace Ops Agent

A human-approved web assistant for Google Sheets, Gmail, and Google Calendar. The agent reads, plans, and drafts — **nothing is sent, written, or booked until the user approves the exact arguments**.

> Status: **Phase 0 (Design and setup)** — repository scaffold, design & threat-model docs, linting, secret scanning, and CI.

## Core Security Rule

The LLM only receives **read** tools and **`propose_*`** tools. It can never execute a write directly. A separate, deterministic executor runs approved proposals only after verifying a hash-bound, single-use, non-expired human approval.

## Repository Layout

```text
apps/web/              Next.js UI (Phase 6)
apps/api/app/
  auth/                Google OAuth, sessions, token encryption (Phase 1)
  connectors/          Sheets, Gmail, Calendar + fakes (Phase 2)
  agent/               LangGraph StateGraph, prompts, tools (Phase 3)
  safety/              Policy, approvals, executor, sanitize (Phase 4)
  api/                 FastAPI routes and SSE stream (Phase 1 / 5)
  db/                  Database models and migrations (Phase 1)
apps/api/tests/        unit/, integration/, redteam/
evals/                 Task scenarios and runner (Phase 3)
docs/                  USER_STORIES, OAUTH_SCOPES, ARCHITECTURE, THREAT_MODEL
```

## Local Setup (Phase 0)

Prerequisites: `git`, `uv`, and `gitleaks`.

```powershell
uv sync --dev
uv run pre-commit install
uv run pytest
uv run ruff check .
uv run ruff format --check .
gitleaks dir . --no-banner --redact
```

## Documentation

- [docs/USER_STORIES.md](docs/USER_STORIES.md) — 10 user stories and 5 abuse stories
- [docs/OAUTH_SCOPES.md](docs/OAUTH_SCOPES.md) — exact OAuth permissions and least-privilege rationale
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — system boundaries, trust zones, and Phase 3+ agent design
- [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) — threats, defenses, verification tests, and residual risks
