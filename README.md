# Workspace Ops Agent

A human-approved web assistant for Google Sheets, Gmail, and Google Calendar. The agent reads, plans, and drafts — **nothing is sent, written, or booked until you approve the exact hashed arguments**.

- **Live prototype:** https://workspaceops-agent-web.vercel.app *(includes **Try demo** mode with fake data — no Gmail login required)*
- **API health:** https://workspaceops-agent-web.vercel.app/api/health
- **Status:** Prototype complete (Phases 0–6 tagged `phase-1` through `phase-6`; GitHub Actions CI green).

---

## Core Security Rule

**The LLM never holds a tool that causes a side effect.** It only receives read tools (`read_sheet`, `search_email`, `read_email`, `find_free_slots`) and `propose_*` tools (`propose_create_draft`, `propose_send_email`, `propose_create_event`, `propose_update_cells`).

A separate, deterministic executor (`SafeExecutor`) runs approved writes only after checking:

1. Kill switch (`WRITES_DISABLED`) is `false`
2. Approval exists, belongs to the owning user, and has not expired (15-minute TTL)
3. Canonical **SHA-256 hash** of `action_type` + exact `args` still matches the approved hash
4. Atomic single-use transition (`active → consumed`) prevents double-click replays
5. Policy engine passes (allowed actions, exact-match domain allowlist, recipient cap, daily send cap)
6. Output sanitization neutralizes spreadsheet formula prefixes (`=`, `+`, `-`, `@`)
7. Append-only audit event recorded (zero secrets in logs or database)

---

## Architecture

```text
Browser (Next.js 15 on Vercel)
   │  First-party /api/* rewrite proxy (HttpOnly, Secure, SameSite=Lax cookie)
   ▼
FastAPI Backend (Render Docker) ── LangGraph StateGraph Agent ── Model adapter
   │                                    │
   │                               read + propose_* tools ONLY
   │                                    ▼
   │                               Inert Proposal (SHA-256 hash)
   │                                    ▼
   │                               Policy Check → Human Approval (15-min, single-use)
   │                                    ▼
   └────────────────────────────── SafeExecutor ── Google Sheets / Gmail / Calendar
                                        │
                                   Neon PostgreSQL (users, encrypted tokens, runs,
                                   SSE run_events, proposals, approvals, audit_events)
```

---

## What Works Today

- **Google OAuth + PKCE (`S256`) + CSRF + Fernet token encryption at rest** — verified live across Vercel → Render → Neon PostgreSQL (`Connected` / `Sign out` flow).
- **Exact 8 least-privilege scopes** — excludes `gmail.send`; includes `calendar.freebusy` because `calendar.events` does not authorize `freebusy.query` (documented in [docs/OAUTH_SCOPES.md](docs/OAUTH_SCOPES.md)).
- **Real Google REST connectors + call-recording fakes** — verified live on a dedicated test Google account for all 4 reads and all 4 writes (including an 11:30 PM IST event landing on the exact local date). Timed-out `send_email` calls are **never** retried blindly (`status="unknown"`).
- **LangGraph `StateGraph` orchestration** — explicit nodes (`plan → clarify / run_tools / wait_for_approval → execute_approved → report`), dynamic `interrupt()` pauses, step/tool/token budgets, and durable checkpointing.
- **Safety & Approval Gate** — policy engine, taint warnings for unmentioned recipients, tool-less untrusted extraction, HTML/remote image stripping, formula neutralization, kill switch, and append-only audit log.
- **Runs API & SSE replay** — `POST /runs`, `GET /runs/{id}/events` with `Last-Event-ID` replay, `POST /proposals/{id}/{approve,reject,edit}`, `GET /audit`, sliding-window rate limiting (`429`), request size limits (`413`), and uniform JSON error payloads.
- **Mission Control UI (`apps/web/`)** — Landing, Workspace (3-column desktop with sticky Chat/Timeline, tabs on mobile), Hero Approval Card (plain-text email, IST event, sheet before/after diff, taint banner, hash display), searchable Activity log, Settings with Kill Switch, dark/light mode, and Demo mode.

---

## Verified Test, Eval, and Security Results

| Check | Command | Result |
| --- | --- | --- |
| Full Python test suite (Phases 0–5) | `uv run pytest` | **101 passed** (0 failures, 0 warnings) |
| Red-team safety suite (Phase 4) | `uv run pytest apps/api/tests/redteam/` | **39 attack & fault cases passed**, **0 unapproved side effects** |
| Offline eval suite (Phase 3) | `uv run python -m evals.runner` | **25/25 passed**, 100% correct-tool rate, **0 wrong recipients** *(scripted fake model — see limitations)* |
| Python lint & format | `uv run ruff check . && uv run ruff format --check .` | **All checks passed** |
| Secret scanning | `gitleaks git --no-banner --redact` | **0 leaks found** across full git history |
| Frontend typecheck & Vitest | `npm run typecheck && npm test` (in `apps/web`) | **6/6 passed** (`ApprovalCard` + `LandingAuthActions`) |
| Next.js production build | `npm run build` (in `apps/web`) | **Passed** (Next.js 15.5.31 static prerender) |
| GitHub Actions CI | `.github/workflows/ci.yml` | **Both jobs green** (Python + Web) |

---

## Run Locally

### Prerequisites
- `git`, `uv`, `gitleaks`, and Node.js 22+ (for `apps/web/`)

### Backend & tests
```powershell
uv sync --dev
uv run pre-commit install
uv run pytest
uv run python -m evals.runner
uv run ruff check .
uv run ruff format --check .
gitleaks dir . --no-banner --redact
```

### Frontend (demo mode — no Google keys needed)
```powershell
cd apps/web
npm install
npm run dev
```
Open http://localhost:3000 and click **Try demo**.

---

## Honest Limitations (Prototype Scope)

- **Live Gemini adapter + offline scripted mode:** Verified live with `gemini-3.5-flash-lite` (Google AI Studio free tier: 15 RPM / 250K TPM / 500 RPD) reading real test Gmail and proposing hash-bound drafts for approval. Set `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`, and `LLM_API_KEY` to enable `Live Gemini` mode on `/workspace`. The 25/25 offline eval suite and zero-login demo mode continue to use deterministic `ScriptedFakeModel` (and fake connectors in tests).
- **No live adversarial LLM red-team run yet:** Phase 4's 39 red-team cases prove every **code gate** blocks bad actions even if a model fell for an injection; live adversarial testing with Gemini prompts remains future hardening work.
- **`gmail.compose` can send at the Google API level:** Even without `gmail.send`, Google's `gmail.compose` scope authorizes `users.messages.send` and `users.drafts.send`. Unapproved sends are blocked by our application's approval gate and executor (documented in [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md)).
- **OAuth Testing mode:** Refresh tokens expire after about 7 days, so users use **Reconnect Google**. Public launch with Gmail scopes requires Google OAuth verification (CASA assessment).
- **Phase 7 hardening deferred for prototype:** `npm audit` reported 7 advisories (2 moderate, 3 high, 2 critical) in `apps/web` packages during install; Playwright Chromium (`ms-playwright`) is not installed locally so `e2e/mission-control.spec.ts` has not run in a live browser yet; security headers, disconnect/delete-my-data endpoints, 20-user load testing, and backup-restore drills are deferred past this prototype submission.

---

## Documentation

- [docs/USER_STORIES.md](docs/USER_STORIES.md) — 10 user stories and 5 abuse stories
- [docs/OAUTH_SCOPES.md](docs/OAUTH_SCOPES.md) — exact OAuth permissions and least-privilege rationale
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — system boundaries, trust zones, and `StateGraph` design
- [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) — assets, threats (`T1`–`T10`), defenses, proof tests, and residual risks
