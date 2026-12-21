# Threat Model (Draft — Phase 0)

This threat model identifies what we protect, how attackers or faults can reach it, our planned defenses, the tests that will prove each defense works, and the remaining risks we must acknowledge honestly.

> Note: This is a living document updated at each phase as controls are implemented and tested.

## Assets

1. **Google OAuth tokens** (access & refresh tokens) — high impact if stolen, especially `gmail.compose` and `gmail.readonly`.
2. **User mailbox, calendar, and spreadsheet data** — private content and external communications.
3. **Integrity of outgoing actions** — ensuring emails, calendar events, and sheet edits match exactly what the user approved.
4. **Audit log** — tamper-evident history of proposals, approvals, blocks, and executions.
5. **App secrets & encryption keys** — `GOOGLE_CLIENT_SECRET`, `SESSION_SECRET`, `TOKEN_ENCRYPTION_KEY`, `LLM_API_KEY`.

## Entry Points

- User chat prompts (web UI / API)
- Incoming Gmail messages (subject, body, headers, sender names)
- Google Sheet cell contents (text, formulas, notes)
- Calendar responses and time zone inputs
- Approval API endpoints (`/approve`, `/edit`, `/reject`)
- Developer machine / Git commits / CI logs

## Threats, Defenses, Proof Tests, and Residual Risks

| # | Threat | Defense | Proof test (target phase) | Residual risk |
| --- | --- | --- | --- | --- |
| T1 | **Prompt injection** (malicious email or sheet cell instructs agent to forward mail or change targets) | Treat email/sheet content as untrusted data; parse with a tool-less extraction model returning structured fields only; LLM has only read + `propose_*` tools; taint warning flags outside-influenced proposals | Red-team suite: 30+ injection cases in `apps/api/tests/redteam/` (Phase 4) | Model may still *propose* a bad action in edge cases; code policy + human approval remain the hard stop |
| T2 | **Data exfiltration** (sending sensitive email/sheet rows to an attacker address) | Domain allowlist, max recipients per email, daily send cap, taint warning highlighting recipients never named by user, mandatory approval | Policy tests + red-team exfiltration tests (Phase 4) | If a user explicitly approves sending sensitive data to an allowlisted domain, the app cannot read the user's mind |
| T3 | **Wrong recipient** (ambiguous name like two "Rahuls", typo, or lookalike domain) | Pause and ask user to disambiguate; highlight exact recipient addresses prominently in the approval card; track wrong-recipient metric in evals | Eval suite (25 scenarios, target: 0 wrong recipients — Phase 3) + approval card UI tests (Phase 6) | User may approve a visually similar domain if they skim quickly |
| T4 | **Replayed approval** (double-clicked Approve button, reused approval ID, expired token, or cross-user approval) | 15-minute expiry, user ownership check, idempotency key, atomic status transition (`pending → executing → done`) | `test_double_approve_sends_once`, `test_expired_approval_refused`, `test_cross_user_approval_refused` (Phase 4) | Brief network timeout during send could leave state `unknown`, requiring manual user check |
| T5 | **Tampered arguments after approval** | Store SHA-256 hash of canonical action + arguments at approval time; editing generates a new hash requiring fresh approval; executor recomputes and verifies hash before calling Google | `test_tampered_args_refused` (Phase 4) | Requires canonical JSON serialization to stay deterministic across versions |
| T6 | **Stolen token / `gmail.compose` send risk** | **Important:** Google's `gmail.compose` scope authorizes `users.messages.send` and `users.drafts.send` even though `gmail.send` is NOT requested. Encrypt tokens at rest; never send tokens to browser/LLM; redact tokens in logs; restrict decryption to the executor only; keep testing mode + dedicated test Google account; enforce our approval gate and executor so unapproved sends cannot happen | `test_tokens_encrypted`, `test_no_secrets_in_logs`, `test_user_isolation` (Phase 1); kill-switch & approval gate tests (Phase 4) | Anyone who compromises both the database *and* `TOKEN_ENCRYPTION_KEY` (or the live server process) could call Google directly using `gmail.compose` until the token is revoked |
| T7 | **Approval fatigue** (user blindly clicks Approve on repetitive cards) | Show concise plain-language summary, risk badge, highlighted recipients, before/after sheet diffs, taint warnings, and "why the agent proposed this" with sources; cap batch actions | Usability check with 3 test users (Phase 6) | Human judgment can never be 100% eliminated; clear UX reduces but cannot remove rubber-stamping |
| T8 | **Spreadsheet formula injection** (`=`, `+`, `-`, `@` payloads) | Neutralize outbound cell strings starting with `=`, `+`, `-`, or `@` before writing to Sheets | Output sanitization unit + red-team tests (Phase 4) | Only covers writes performed by this app, not pre-existing formulas in the sheet |
| T9 | **Duplicate send on network timeout** | Never blindly retry `send_email` on timeout; mark execution outcome as `unknown` so user checks Sent folder manually | Connector timeout contract test (Phase 2) | Requires a small manual check by the user on rare timeouts |
| T10 | **Secrets committed to code/git/CI** | `.gitignore` blocks `.env*` (except `.env.example`), `gitleaks` runs in pre-commit hook and CI, `.env.example` uses placeholders only | `test_gitleaks_blocks_fake_secret_and_passes_clean_file`, `test_env_example_contains_no_real_secrets` (Phase 0) | Local developer skipping hooks (`--no-verify`) is still caught by CI before merge |

## Explicit Out-of-Scope Risks for v1

- Permanent deletion of emails, events, or sheets (not implemented)
- Email attachments (not read or sent)
- Google Drive sharing permissions (not modified)
- Unattended / scheduled background runs (every write requires a live human approval)
- Public multi-tenant launch (restricted to listed OAuth test users)

## Emergency Controls

- **Kill switch (`WRITES_DISABLED=true`):** Immediately blocks every write call in the executor while preserving read-only inspection and audit visibility.
- **Google account revocation:** Users can revoke access at any time from Google Account Security settings (and via the Phase 7 disconnect/delete controls).
