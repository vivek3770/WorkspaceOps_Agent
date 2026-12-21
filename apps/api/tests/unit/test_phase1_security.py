"""Phase 1 unit tests for OAuth scopes, PKCE, token encryption, and log redaction."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.fernet import Fernet, InvalidToken

from apps.api.app.auth.crypto import TokenCipher
from apps.api.app.auth.oauth import (
    APPROVED_OAUTH_SCOPES,
    build_authorization_url,
    build_pkce_challenge,
    generate_pkce_verifier,
)
from apps.api.app.logging_config import JsonFormatter, SecretRedactionFilter


def test_approved_oauth_scopes_exclude_gmail_send_and_include_freebusy() -> None:
    expected = {
        "openid",
        "email",
        "profile",
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.compose",
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/calendar.freebusy",
    }
    assert set(APPROVED_OAUTH_SCOPES) == expected
    assert "https://www.googleapis.com/auth/gmail.send" not in APPROVED_OAUTH_SCOPES


def test_pkce_challenge_matches_rfc7636_s256() -> None:
    verifier = generate_pkce_verifier()
    assert 43 <= len(verifier) <= 128

    expected_digest = hashlib.sha256(verifier.encode("ascii")).digest()
    expected_challenge = base64.urlsafe_b64encode(expected_digest).rstrip(b"=").decode("ascii")
    assert build_pkce_challenge(verifier) == expected_challenge


def test_authorization_url_contains_pkce_state_offline_and_exact_scopes() -> None:
    url = build_authorization_url(
        client_id="client-123.apps.googleusercontent.com",
        redirect_uri="http://localhost:8000/auth/google/callback",
        state="state-xyz",
        code_challenge="challenge-abc",
    )
    parsed = urlparse(url)
    assert parsed.scheme == "https"
    assert parsed.netloc == "accounts.google.com"
    assert parsed.path == "/o/oauth2/v2/auth"

    params = parse_qs(parsed.query)
    assert params["client_id"] == ["client-123.apps.googleusercontent.com"]
    assert params["redirect_uri"] == ["http://localhost:8000/auth/google/callback"]
    assert params["response_type"] == ["code"]
    assert params["state"] == ["state-xyz"]
    assert params["code_challenge"] == ["challenge-abc"]
    assert params["code_challenge_method"] == ["S256"]
    assert params["access_type"] == ["offline"]
    assert params["prompt"] == ["consent"]
    assert set(params["scope"][0].split(" ")) == set(APPROVED_OAUTH_SCOPES)


def test_fernet_encryption_roundtrip_and_no_plaintext() -> None:
    key = Fernet.generate_key().decode("ascii")
    cipher = TokenCipher(key)
    raw_token = "".join(["ya29", ".", "fake_access_token_value_123456"])

    encrypted = cipher.encrypt(raw_token)
    assert raw_token not in encrypted
    assert cipher.decrypt(encrypted) == raw_token


def test_fernet_rejects_wrong_key() -> None:
    cipher_a = TokenCipher(Fernet.generate_key().decode("ascii"))
    cipher_b = TokenCipher(Fernet.generate_key().decode("ascii"))
    encrypted = cipher_a.encrypt("sample-token-value")

    with pytest.raises(InvalidToken):
        cipher_b.decrypt(encrypted)


def test_no_secrets_in_logs() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SecretRedactionFilter())

    logger = logging.getLogger("test_secret_redaction")
    logger.handlers.clear()
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    fake_access = "".join(["ya29", ".", "SUPER_SECRET_ACCESS_TOKEN_999"])
    fake_refresh = "".join(["1//04", "SUPER_SECRET_REFRESH_TOKEN_888"])
    fake_cookie = "".join(["sess_", "SUPER_SECRET_COOKIE_777"])
    fake_client_secret = "".join(["CS_", "SUPER_SECRET_CLIENT_666"])

    logger.info(
        "oauth debug access_token=%s refresh_token=%s "
        "Authorization: Bearer %s Cookie: session_id=%s",
        fake_access,
        fake_refresh,
        fake_access,
        fake_cookie,
        extra={
            "access_token": fake_access,
            "refresh_token": fake_refresh,
            "client_secret": fake_client_secret,
            "session_id": fake_cookie,
        },
    )

    output = stream.getvalue()
    assert fake_access not in output
    assert fake_refresh not in output
    assert fake_cookie not in output
    assert fake_client_secret not in output
    parsed = json.loads(output.strip())
    assert parsed["message"]
    assert "REDACTED" in output
