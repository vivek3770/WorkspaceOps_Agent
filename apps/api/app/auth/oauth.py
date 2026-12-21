"""Google OAuth 2.0 Authorization Code + PKCE helpers and client."""

from __future__ import annotations

import base64
import hashlib
import secrets
from abc import ABC, abstractmethod
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token

GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"  # noqa: S105

# Exact approved scope set (see docs/OAUTH_SCOPES.md).
# Explicitly excludes gmail.send; includes calendar.freebusy because
# calendar.events does NOT authorize freebusy.query.
APPROVED_OAUTH_SCOPES: tuple[str, ...] = (
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.freebusy",
)


def generate_pkce_verifier(length: int = 64) -> str:
    """Generate an RFC 7636 PKCE code verifier between 43 and 128 chars."""
    if not (43 <= length <= 128):
        raise ValueError("PKCE verifier length must be between 43 and 128")
    return secrets.token_urlsafe(length)[:length]


def build_pkce_challenge(verifier: str) -> str:
    """Compute the RFC 7636 S256 code challenge from a code verifier."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def build_authorization_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
) -> str:
    """Build Google's OAuth 2.0 authorization URL with PKCE, state, and offline access."""
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(APPROVED_OAUTH_SCOPES),
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "access_type": "offline",
        "prompt": "consent",
    }
    return f"{GOOGLE_AUTH_ENDPOINT}?{urlencode(params)}"


@dataclass(frozen=True)
class OAuthTokenResult:
    """Token payload returned by Google's token endpoint."""

    access_token: str
    refresh_token: str | None
    expires_in: int
    scope: str
    id_token: str


@dataclass(frozen=True)
class VerifiedGoogleUser:
    """Verified identity claims extracted from Google's ID token."""

    sub: str
    email: str
    display_name: str
    avatar_url: str | None = None


class OAuthExchangeError(RuntimeError):
    """Raised when exchanging an authorization code or verifying an ID token fails."""


class GoogleOAuthClient(ABC):
    """Interface for Google OAuth code exchange and ID token verification."""

    @abstractmethod
    def exchange_code(
        self,
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> OAuthTokenResult:
        """Exchange an authorization code and PKCE verifier for tokens."""

    @abstractmethod
    def verify_id_token(self, id_token: str) -> VerifiedGoogleUser:
        """Verify Google's signed ID token and return user identity claims."""


class RealGoogleOAuthClient(GoogleOAuthClient):
    """Production Google OAuth client using httpx and google-auth verification."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        timeout_seconds: float = 15.0,
        http_client: httpx.Client | None = None,
    ):
        self._client_id = client_id
        self._client_secret = client_secret
        self._timeout = timeout_seconds
        self._client = http_client

    def _post_token(self, payload: dict[str, str]) -> httpx.Response:
        if self._client is not None:
            return self._client.post(
                GOOGLE_TOKEN_ENDPOINT,
                data=payload,
                headers={"Accept": "application/json"},
                timeout=self._timeout,
            )
        return httpx.post(
            GOOGLE_TOKEN_ENDPOINT,
            data=payload,
            headers={"Accept": "application/json"},
            timeout=self._timeout,
        )

    def exchange_code(
        self,
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> OAuthTokenResult:
        payload = {
            "code": code,
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": code_verifier,
        }
        try:
            response = self._post_token(payload)
        except httpx.HTTPError as exc:
            raise OAuthExchangeError("Could not reach Google token endpoint") from exc

        if response.status_code != 200:
            raise OAuthExchangeError(f"Google token exchange failed with {response.status_code}")

        body = response.json()
        access_token = body.get("access_token")
        id_token = body.get("id_token")
        if not access_token or not id_token:
            raise OAuthExchangeError("Google token response missed required tokens")

        return OAuthTokenResult(
            access_token=str(access_token),
            refresh_token=str(body["refresh_token"]) if body.get("refresh_token") else None,
            expires_in=int(body.get("expires_in", 3600)),
            scope=str(body.get("scope", "")),
            id_token=str(id_token),
        )

    def refresh_access_token(self, refresh_token: str) -> OAuthTokenResult:
        """Refresh an expired access token; raises a reconnect error on invalid_grant."""
        payload = {
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
        try:
            response = self._post_token(payload)
        except httpx.HTTPError as exc:
            raise OAuthExchangeError("Could not reach Google token endpoint") from exc

        if response.status_code != 200:
            try:
                err_code = response.json().get("error", "")
            except ValueError:
                err_code = ""
            if err_code == "invalid_grant":
                raise OAuthExchangeError(
                    "Refresh token expired or revoked; please reconnect Google"
                )
            raise OAuthExchangeError(f"Google token refresh failed with {response.status_code}")

        body = response.json()
        access_token = body.get("access_token")
        if not access_token:
            raise OAuthExchangeError("Google refresh response missed access_token")

        return OAuthTokenResult(
            access_token=str(access_token),
            refresh_token=refresh_token,
            expires_in=int(body.get("expires_in", 3600)),
            scope=str(body.get("scope", "")),
            id_token=str(body.get("id_token", "")),
        )

    def verify_id_token(self, id_token: str) -> VerifiedGoogleUser:
        try:
            claims = google_id_token.verify_oauth2_token(
                id_token,
                google_requests.Request(),
                self._client_id,
            )
        except ValueError as exc:
            raise OAuthExchangeError("Invalid Google ID token") from exc

        sub = claims.get("sub")
        email = claims.get("email")
        if not sub or not email or not claims.get("email_verified"):
            raise OAuthExchangeError("Google ID token missing verified identity claims")

        return VerifiedGoogleUser(
            sub=str(sub),
            email=str(email),
            display_name=str(claims.get("name") or email),
            avatar_url=str(claims["picture"]) if claims.get("picture") else None,
        )
