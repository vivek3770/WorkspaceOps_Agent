"""Manual Phase 2 verification script for real Google connectors on the test account.

Never run by automated tests. Reads your encrypted token from DATABASE_URL using
TOKEN_ENCRYPTION_KEY (loaded from environment / `.env.local`) and asks for
explicit confirmation before performing any write action.
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from apps.api.app.auth.crypto import TokenCipher
from apps.api.app.config import get_settings
from apps.api.app.connectors.calendar import GoogleCalendarConnector
from apps.api.app.connectors.gmail import GoogleGmailConnector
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
from apps.api.app.connectors.sheets import GoogleSheetsConnector
from apps.api.app.db.models import OAuthToken, User
from apps.api.app.db.session import create_db_engine, create_session_factory


def _load_access_token(email: str) -> str:
    settings = get_settings()
    cipher = TokenCipher(settings.token_encryption_key)
    session_factory = create_session_factory(create_db_engine(settings.database_url))
    with session_factory() as db:
        user = db.query(User).filter_by(email=email).first()
        if user is None:
            raise SystemExit(f"User not found in database: {email}")
        token_row = db.query(OAuthToken).filter_by(user_id=user.id).first()
        if token_row is None:
            raise SystemExit("No OAuth token stored for this user; sign in first.")
        return cipher.decrypt(token_row.encrypted_access_token)


def _confirm(prompt: str) -> bool:
    return input(f"{prompt} [y/N]: ").strip().lower() == "y"


def main() -> None:
    parser = argparse.ArgumentParser(description="Check Phase 2 connectors on a test account.")
    parser.add_argument("--email", required=True, help="Signed-in test Google email")
    parser.add_argument("--spreadsheet-id", required=True, help="Test Leads spreadsheet ID")
    parser.add_argument("--range", dest="cell_range", default="Sheet1!A1:D10")
    parser.add_argument("--include-writes", action="store_true", help="Prompt to test writes too")
    args = parser.parse_args()

    access_token = _load_access_token(args.email)
    sheets = GoogleSheetsConnector(access_token=access_token)
    gmail = GoogleGmailConnector(access_token=access_token)
    calendar = GoogleCalendarConnector(access_token=access_token)

    print("1. Reading sheet...")
    sheet_out = sheets.read_sheet(
        ReadSheetInput(spreadsheet_id=args.spreadsheet_id, cell_range=args.cell_range)
    )
    print(f"   Rows read: {len(sheet_out.rows)} (truncated={sheet_out.truncated})")

    print("2. Searching Gmail...")
    search_out = gmail.search_email(SearchEmailInput(query="demo OR follow-up", max_results=5))
    print(f"   Messages matched: {len(search_out.messages)}")
    if search_out.messages:
        first_id = search_out.messages[0].message_id
        msg_out = gmail.read_email(ReadEmailInput(message_id=first_id))
        print(f"3. Read first message: {msg_out.subject!r} ({len(msg_out.body)} chars)")

    print("4. Finding free calendar slots (next 24h, Asia/Kolkata)...")
    now = datetime.now(UTC)
    free_out = calendar.find_free_slots(
        FindFreeSlotsInput(
            time_min=now,
            time_max=now + timedelta(hours=24),
            duration_minutes=30,
            time_zone="Asia/Kolkata",
        )
    )
    print(f"   Free slots found: {len(free_out.slots)}")

    if not args.include_writes:
        print("Read checks complete. Re-run with --include-writes to test write actions.")
        return

    if _confirm("Create a test draft email to yourself?"):
        draft = gmail.create_draft(
            CreateDraftInput(
                to=[args.email],
                subject="Phase 2 test draft",
                body="Created by check_connectors.py",
            )
        )
        print(f"   Draft created: {draft.draft_id}")

    if _confirm("Send a test email to yourself?"):
        sent = gmail.send_email(
            SendEmailInput(
                to=[args.email],
                subject="Phase 2 test send",
                body="Sent by check_connectors.py",
            )
        )
        print(f"   Send result: status={sent.status} id={sent.message_id}")

    if _confirm("Create a 30-min IST test calendar event tomorrow at 11:30 PM IST?"):
        ist = ZoneInfo("Asia/Kolkata")
        tomorrow = (datetime.now(ist) + timedelta(days=1)).date()
        start = datetime(tomorrow.year, tomorrow.month, tomorrow.day, 23, 30, tzinfo=ist)
        evt = calendar.create_event(
            CreateEventInput(
                title="Phase 2 IST Test Event",
                start=start,
                end=start + timedelta(minutes=30),
                time_zone="Asia/Kolkata",
            )
        )
        print(f"   Event created: {evt.event_id} ({evt.start.isoformat()})")

    if _confirm("Write a test marker into cell A1 of the specified sheet?"):
        left = args.cell_range.split(":")[0]
        cell_only = left.split("!")[-1]
        updated = sheets.update_cells(
            UpdateCellsInput(
                spreadsheet_id=args.spreadsheet_id,
                cell_range=f"{left}:{cell_only}",
                values=[["Name"]],
            )
        )
        print(f"   Updated cells: {updated.updated_cells}")


if __name__ == "__main__":
    main()
