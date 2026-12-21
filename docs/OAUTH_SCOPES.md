# Google OAuth Scopes

This document lists **every** OAuth 2.0 scope Workspace Ops Agent requests, why each one is needed, its Google verification classification, and the security trade-offs verified against official Google documentation.

## Approved Scope Set (8 Scopes)

| Scope | URI | Why we need it | Google classification |
| --- | --- | --- | --- |
| OpenID | `openid` | Identify the signed-in Google account via ID token | Non-sensitive |
| Email | `email` | Display the connected account address and bind user records | Non-sensitive |
| Profile | `profile` | Display basic account name/avatar in the UI | Non-sensitive |
| Gmail read-only | `https://www.googleapis.com/auth/gmail.readonly` | Search and read email messages and metadata (`search_email`, `read_email`) | **Restricted** |
| Gmail compose | `https://www.googleapis.com/auth/gmail.compose` | Create and manage drafts (`create_draft`) and send approved emails (`send_email`) | **Sensitive** |
| Google Sheets | `https://www.googleapis.com/auth/spreadsheets` | Read and update spreadsheet ranges (`read_sheet`, `update_cells`) | **Sensitive** |
| Calendar events | `https://www.googleapis.com/auth/calendar.events` | Create approved calendar events (`create_event`) | **Sensitive** |
| Calendar free/busy | `https://www.googleapis.com/auth/calendar.freebusy` | Query availability via `freebusy.query` (`find_free_slots`) | Non-sensitive |

## Explicitly Excluded Scope

- **`https://www.googleapis.com/auth/gmail.send` is NOT requested.**
  - Why? `gmail.send` cannot manage drafts (`users.drafts.create` / `users.drafts.send`), so we would need `gmail.compose` anyway. Requesting both `gmail.send` and `gmail.compose` would be redundant.

## Critical Security Nuances (Verified Against Official Docs)

### 1. `gmail.compose` can send emails directly
At the Google API level, `https://www.googleapis.com/auth/gmail.compose` authorizes:
- `users.drafts.*` (create, read, update, delete drafts)
- `users.drafts.send` (send a draft)
- `users.messages.send` (send a message directly)

Even though `gmail.send` is **not** requested, a valid `gmail.compose` token **can** send email. Therefore, Google OAuth scopes alone do **not** enforce human approval. Our application's **approval gate** and **deterministic executor** are the real security boundary preventing unapproved sends (see [THREAT_MODEL.md](THREAT_MODEL.md)).

### 2. `calendar.events` does NOT authorize `freebusy.query`
According to the official Google Calendar API documentation for `freebusy.query` (`POST /calendar/v3/freeBusy`), accepted scopes are:
- `https://www.googleapis.com/auth/calendar.freebusy` (least privilege — **what we use**)
- `https://www.googleapis.com/auth/calendar.events.freebusy`
- `https://www.googleapis.com/auth/calendar.readonly`
- `https://www.googleapis.com/auth/calendar`

`calendar.events` is **not** accepted by `freebusy.query`, which is why we explicitly request `calendar.freebusy`.

### 3. OAuth Testing Mode & Refresh Token Expiry
Because `gmail.readonly` is a **Restricted** scope (and `gmail.compose`, `spreadsheets`, and `calendar.events` are **Sensitive**), public production launch requires Google OAuth verification (and CASA security assessment for restricted Gmail scopes).

For v1:
- Keep the Google Cloud OAuth consent screen in **Testing** mode with listed test users only.
- Use a dedicated **test Google account** with fake data — never a personal or work inbox.
- Refresh tokens in OAuth testing mode expire after about **7 days**, so Phase 1 will include a clean **Reconnect Google** flow rather than failing silently.

## Official References

- Gmail API scopes & methods: https://developers.google.com/gmail/api/auth/scopes
- Calendar `freebusy.query` reference: https://developers.google.com/calendar/api/v3/reference/freebusy/query
- Google Sheets API authorization: https://developers.google.com/sheets/api/guides/authorizing
