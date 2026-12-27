"""Per-user Google connector loader with automatic encrypted token refresh."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from apps.api.app.auth.crypto import TokenCipher
from apps.api.app.auth.dependencies import ensure_utc
from apps.api.app.auth.oauth import GoogleOAuthClient, OAuthExchangeError
from apps.api.app.connectors.calendar import GoogleCalendarConnector
from apps.api.app.connectors.gmail import GoogleGmailConnector
from apps.api.app.connectors.sheets import GoogleSheetsConnector
from apps.api.app.db.models import OAuthToken

_REFRESH_MARGIN = timedelta(minutes=2)


def build_user_connectors(
    db: Session,
    *,
    user_id: str,
    cipher: TokenCipher,
    oauth_client: GoogleOAuthClient,
) -> tuple[GoogleSheetsConnector, GoogleGmailConnector, GoogleCalendarConnector]:
    """Build real Google connectors strictly scoped to one authenticated user.

    Automatically refreshes the encrypted access token when expired (or within
    2 minutes of expiry) and sets `needs_reconnect=True` if Google returns an
    invalid_grant error (~7-day testing token expiry).
    """
    token_row = db.query(OAuthToken).filter_by(user_id=user_id).first()
    if token_row is None:
        raise OAuthExchangeError("No Google account connected; please connect Google first.")

    expires_at = ensure_utc(token_row.expires_at)
    if expires_at <= datetime.now(UTC) + _REFRESH_MARGIN:
        if not token_row.encrypted_refresh_token:
            token_row.needs_reconnect = True
            db.commit()
            raise OAuthExchangeError("Access token expired; please reconnect Google.")

        refresh_token = cipher.decrypt(token_row.encrypted_refresh_token)
        try:
            refreshed = oauth_client.refresh_access_token(refresh_token)
        except OAuthExchangeError:
            token_row.needs_reconnect = True
            db.commit()
            raise

        token_row.encrypted_access_token = cipher.encrypt(refreshed.access_token)
        token_row.expires_at = datetime.now(UTC) + timedelta(seconds=refreshed.expires_in)
        token_row.needs_reconnect = False
        db.commit()
        access_token = refreshed.access_token
    else:
        access_token = cipher.decrypt(token_row.encrypted_access_token)

    return (
        GoogleSheetsConnector(access_token=access_token),
        GoogleGmailConnector(access_token=access_token),
        GoogleCalendarConnector(access_token=access_token),
    )
