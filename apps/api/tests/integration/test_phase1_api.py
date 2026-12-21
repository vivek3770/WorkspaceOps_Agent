"""Phase 1 integration tests using a fake OAuth client and temporary SQLite DB."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from apps.api.app.auth.oauth import (
    APPROVED_OAUTH_SCOPES,
    GoogleOAuthClient,
    OAuthTokenResult,
    VerifiedGoogleUser,
)
from apps.api.app.config import Settings
from apps.api.app.db.models import AuditEvent, Conversation, OAuthToken
from apps.api.app.db.session import create_db_engine, create_session_factory, init_db
from apps.api.app.main import create_app


class FakeGoogleOAuthClient(GoogleOAuthClient):
    """Deterministic fake OAuth provider so tests never hit real Google APIs."""

    def __init__(self) -> None:
        self.next_user = VerifiedGoogleUser(
            sub="google-sub-alice",
            email="alice@example.com",
            display_name="Alice Test",
            avatar_url="https://example.com/alice.png",
        )
        self.next_access_token = "".join(["ya29", ".", "fake-alice-access-token"])
        self.next_refresh_token = "".join(["1//04", "fake-alice-refresh-token"])
        self.last_code_verifier: str | None = None

    def exchange_code(
        self,
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> OAuthTokenResult:
        assert code.startswith("valid-code-")
        assert redirect_uri
        self.last_code_verifier = code_verifier
        return OAuthTokenResult(
            access_token=self.next_access_token,
            refresh_token=self.next_refresh_token,
            expires_in=3600,
            scope=" ".join(APPROVED_OAUTH_SCOPES),
            id_token="fake-id-token",  # noqa: S106
        )

    def verify_id_token(self, id_token: str) -> VerifiedGoogleUser:
        assert id_token == "fake-id-token"  # noqa: S105
        return self.next_user


@pytest.fixture()
def test_env(tmp_path: Path) -> Iterator[tuple[TestClient, FakeGoogleOAuthClient, Settings, Path]]:
    db_path = tmp_path / "test_phase1.db"
    settings = Settings(
        app_env="development",
        database_url=f"sqlite:///{db_path}",
        google_client_id="fake-client-id.apps.googleusercontent.com",
        google_client_secret="".join(["fake", "-client-secret-value"]),
        google_redirect_uri="http://testserver/auth/google/callback",
        frontend_url="http://localhost:3000",
        session_secret="".join(["test", "-session-secret-key-1234567890"]),
        token_encryption_key=Fernet.generate_key().decode("ascii"),
    )
    fake_oauth = FakeGoogleOAuthClient()
    app = create_app(settings=settings, oauth_client=fake_oauth)
    init_db(app.state.db_engine)
    with TestClient(app) as client:
        yield client, fake_oauth, settings, db_path


def _login_user(
    client: TestClient,
    fake_oauth: FakeGoogleOAuthClient,
    *,
    sub: str,
    email: str,
    name: str,
) -> tuple[str, str]:
    """Perform login+callback and return (session_cookie, csrf_token)."""
    fake_oauth.next_user = VerifiedGoogleUser(
        sub=sub,
        email=email,
        display_name=name,
        avatar_url=None,
    )
    fake_oauth.next_access_token = "".join(["ya29", ".", f"access-{sub}-secret"])
    fake_oauth.next_refresh_token = "".join(["1//04", f"refresh-{sub}-secret"])

    login_resp = client.get("/auth/google/login", follow_redirects=False)
    assert login_resp.status_code == 302
    state = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]

    cb_resp = client.get(
        f"/auth/google/callback?code=valid-code-{sub}&state={state}",
        follow_redirects=False,
    )
    assert cb_resp.status_code == 302
    assert cb_resp.headers["location"].startswith("http://localhost:3000")

    set_cookie = cb_resp.headers.get("set-cookie", "").lower()
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie

    session_cookie = client.cookies.get("session_id")
    assert session_cookie
    me_resp = client.get("/me")
    assert me_resp.status_code == 200
    csrf_token = me_resp.json()["csrf_token"]
    assert csrf_token
    return session_cookie, csrf_token


def test_all_required_tables_exist(
    test_env: tuple[TestClient, FakeGoogleOAuthClient, Settings, Path],
) -> None:
    client, _, _, _ = test_env
    inspector = inspect(client.app.state.db_engine)
    table_names = set(inspector.get_table_names())
    expected = {
        "users",
        "oauth_tokens",
        "user_sessions",
        "oauth_flows",
        "conversations",
        "proposals",
        "approvals",
        "audit_events",
    }
    assert expected.issubset(table_names)


def test_health(
    test_env: tuple[TestClient, FakeGoogleOAuthClient, Settings, Path],
) -> None:
    client, _, _, _ = test_env
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "database": "reachable"}


def test_health_returns_503_when_db_unreachable(
    test_env: tuple[TestClient, FakeGoogleOAuthClient, Settings, Path],
) -> None:
    client, _, _, _ = test_env
    original_factory = client.app.state.session_factory

    def broken_factory() -> object:
        raise RuntimeError("database offline")

    client.app.state.session_factory = broken_factory
    try:
        resp = client.get("/health")
        assert resp.status_code == 503
        assert resp.json()["database"] == "unreachable"
    finally:
        client.app.state.session_factory = original_factory


def test_requires_auth(
    test_env: tuple[TestClient, FakeGoogleOAuthClient, Settings, Path],
) -> None:
    client, _, _, _ = test_env
    for path in ["/me", "/auth/status", "/conversations", "/audit"]:
        resp = client.get(path)
        assert resp.status_code == 401, f"{path} should require auth"
    assert client.post("/auth/logout").status_code == 401


def test_oauth_callback_rejects_bad_or_replayed_state(
    test_env: tuple[TestClient, FakeGoogleOAuthClient, Settings, Path],
) -> None:
    client, _, _, _ = test_env
    bad = client.get("/auth/google/callback?code=valid-code-x&state=unknown-state")
    assert bad.status_code == 400

    login_resp = client.get("/auth/google/login", follow_redirects=False)
    state = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]
    first = client.get(
        f"/auth/google/callback?code=valid-code-alice&state={state}",
        follow_redirects=False,
    )
    assert first.status_code == 302

    replay = client.get(
        f"/auth/google/callback?code=valid-code-alice&state={state}",
        follow_redirects=False,
    )
    assert replay.status_code == 400


def test_tokens_encrypted(
    test_env: tuple[TestClient, FakeGoogleOAuthClient, Settings, Path],
) -> None:
    client, fake_oauth, settings, _ = test_env
    _login_user(
        client,
        fake_oauth,
        sub="alice-1",
        email="alice@example.com",
        name="Alice",
    )
    raw_access = fake_oauth.next_access_token
    raw_refresh = fake_oauth.next_refresh_token

    engine = create_db_engine(settings.database_url)
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT encrypted_access_token, encrypted_refresh_token FROM oauth_tokens")
        ).fetchall()
    assert len(rows) == 1
    stored_access, stored_refresh = rows[0]
    assert raw_access not in stored_access
    assert raw_refresh not in stored_refresh

    # API responses must never return OAuth token values.
    me_text = client.get("/me").text
    status_text = client.get("/auth/status").text
    assert raw_access not in me_text
    assert raw_refresh not in me_text
    assert raw_access not in status_text
    assert raw_refresh not in status_text


def test_logout_requires_csrf_and_invalidates_session(
    test_env: tuple[TestClient, FakeGoogleOAuthClient, Settings, Path],
) -> None:
    client, fake_oauth, _, _ = test_env
    _, csrf_token = _login_user(
        client,
        fake_oauth,
        sub="alice-logout",
        email="alice@example.com",
        name="Alice",
    )

    assert client.post("/auth/logout").status_code == 403
    assert client.post("/auth/logout", headers={"X-CSRF-Token": "wrong-token"}).status_code == 403

    ok = client.post("/auth/logout", headers={"X-CSRF-Token": csrf_token})
    assert ok.status_code == 200
    assert client.get("/me").status_code == 401


def test_user_isolation(
    test_env: tuple[TestClient, FakeGoogleOAuthClient, Settings, Path],
) -> None:
    client, fake_oauth, settings, _ = test_env
    _login_user(client, fake_oauth, sub="user-a", email="a@example.com", name="User A")
    user_a_id = client.get("/me").json()["id"]

    # Create a fresh cookie jar for User B via a second TestClient pointing to the same app.
    with TestClient(client.app) as client_b:
        _login_user(client_b, fake_oauth, sub="user-b", email="b@example.com", name="User B")
        user_b_id = client_b.get("/me").json()["id"]

        session_factory = create_session_factory(create_db_engine(settings.database_url))
        with session_factory() as db:
            conv_a = Conversation(user_id=user_a_id, title="Alice secret plan")
            conv_b = Conversation(user_id=user_b_id, title="Bob secret plan")
            db.add_all([conv_a, conv_b])
            db.add_all(
                [
                    AuditEvent(user_id=user_a_id, event_type="login", summary="Alice login"),
                    AuditEvent(user_id=user_b_id, event_type="login", summary="Bob login"),
                ]
            )
            db.commit()
            conv_a_id = conv_a.id
            conv_b_id = conv_b.id

        list_a = client.get("/conversations").json()
        assert [c["title"] for c in list_a] == ["Alice secret plan"]
        assert client.get(f"/conversations/{conv_b_id}").status_code == 404
        assert client.get(f"/conversations/{conv_a_id}").status_code == 200

        list_b = client_b.get("/conversations").json()
        assert [c["title"] for c in list_b] == ["Bob secret plan"]
        assert client_b.get(f"/conversations/{conv_a_id}").status_code == 404

        audit_a = client.get("/audit").json()
        assert all(ev["summary"] != "Bob login" for ev in audit_a)
        audit_b = client_b.get("/audit").json()
        assert all(ev["summary"] != "Alice login" for ev in audit_b)


def test_needs_reconnect_status_exposed_without_tokens(
    test_env: tuple[TestClient, FakeGoogleOAuthClient, Settings, Path],
) -> None:
    client, fake_oauth, settings, _ = test_env
    _login_user(client, fake_oauth, sub="alice-exp", email="alice@example.com", name="Alice")
    user_id = client.get("/me").json()["id"]

    session_factory = create_session_factory(create_db_engine(settings.database_url))
    with session_factory() as db:
        row = db.query(OAuthToken).filter_by(user_id=user_id).one()
        row.needs_reconnect = True
        row.expires_at = datetime.now(UTC) - timedelta(days=8)
        db.commit()

    status_data = client.get("/auth/status").json()
    assert status_data["needs_reconnect"] is True
    assert status_data["connected"] is True
    assert "access_token" not in status_data
    assert "refresh_token" not in status_data


def test_no_secrets_in_request_logs(
    test_env: tuple[TestClient, FakeGoogleOAuthClient, Settings, Path],
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, fake_oauth, _, _ = test_env
    with caplog.at_level(logging.INFO):
        session_cookie, csrf_token = _login_user(
            client,
            fake_oauth,
            sub="alice-log",
            email="alice@example.com",
            name="Alice",
        )
        client.get("/me")
        client.get("/auth/status")
        client.post("/auth/logout", headers={"X-CSRF-Token": csrf_token})

    combined = "\n".join(rec.getMessage() for rec in caplog.records)
    assert fake_oauth.next_access_token not in combined
    assert fake_oauth.next_refresh_token not in combined
    assert session_cookie not in combined
