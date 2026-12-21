"""Phase 5 integration tests for runs, SSE replay, proposal lifecycle, and API limits."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from apps.api.app.agent.model import ModelTurn, ScriptedFakeModel, ToolCallRequest
from apps.api.app.auth.oauth import (
    APPROVED_OAUTH_SCOPES,
    GoogleOAuthClient,
    OAuthTokenResult,
    VerifiedGoogleUser,
)
from apps.api.app.config import Settings
from apps.api.app.connectors.fakes import (
    FakeCalendarConnector,
    FakeGmailConnector,
    FakeSheetsConnector,
)
from apps.api.app.db.session import init_db
from apps.api.app.main import create_app
from apps.api.app.safety.policy import PolicyConfig


class _FakeOAuth(GoogleOAuthClient):
    def __init__(self) -> None:
        self.user = VerifiedGoogleUser(
            sub="sub-a",
            email="alice@example.com",
            display_name="Alice",
        )

    def exchange_code(
        self, *, code: str, code_verifier: str, redirect_uri: str
    ) -> OAuthTokenResult:
        del code, code_verifier, redirect_uri
        return OAuthTokenResult(
            access_token="ya29.fake",
            refresh_token="1//04fake",
            expires_in=3600,
            scope=" ".join(APPROVED_OAUTH_SCOPES),
            id_token="fake-id",
        )

    def verify_id_token(self, id_token: str) -> VerifiedGoogleUser:
        del id_token
        return self.user


def _build_env(
    db_path: Path,
    *,
    model: ScriptedFakeModel | None = None,
    gmail: FakeGmailConnector | None = None,
    writes_disabled: bool = False,
    rate_limit_per_minute: int = 60,
    max_request_bytes: int = 64 * 1024,
) -> tuple[Any, _FakeOAuth, FakeGmailConnector, Settings]:
    settings = Settings(
        app_env="development",
        database_url=f"sqlite:///{db_path}",
        google_client_id="fake-client.apps.googleusercontent.com",
        google_client_secret="fake-secret",
        google_redirect_uri="http://testserver/auth/google/callback",
        frontend_url="http://localhost:3000",
        session_secret="test-session-secret-0123456789",
        token_encryption_key=Fernet.generate_key().decode("ascii"),
        writes_disabled=writes_disabled,
        rate_limit_per_minute=rate_limit_per_minute,
        max_request_bytes=max_request_bytes,
    )
    oauth = _FakeOAuth()
    fake_gmail = gmail or FakeGmailConnector()
    app = create_app(
        settings=settings,
        oauth_client=oauth,
        agent_model=model
        or ScriptedFakeModel(
            [
                ModelTurn(
                    tool_calls=[
                        ToolCallRequest(
                            id="c1",
                            name="propose_send_email",
                            args={
                                "to": ["alice@example.com"],
                                "subject": "Follow-up",
                                "body": "Checking in on the demo.",
                            },
                        )
                    ],
                    tokens_used=120,
                ),
                ModelTurn(content="Queued follow-up for approval.", tokens_used=50),
            ]
        ),
        sheets_connector=FakeSheetsConnector(),
        gmail_connector=fake_gmail,
        calendar_connector=FakeCalendarConnector(),
        policy_config=PolicyConfig(
            allowed_domains=("example.com",),
            max_recipients=5,
            daily_send_cap=10,
        ),
    )
    init_db(app.state.db_engine)
    return app, oauth, fake_gmail, settings


def _login(client: TestClient, oauth: _FakeOAuth, *, sub: str, email: str) -> str:
    oauth.user = VerifiedGoogleUser(sub=sub, email=email, display_name=email.split("@")[0])
    login_resp = client.get("/auth/google/login", follow_redirects=False)
    state = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]
    cb = client.get(f"/auth/google/callback?code=ok-{sub}&state={state}", follow_redirects=False)
    assert cb.status_code == 302
    me = client.get("/me")
    assert me.status_code == 200
    return str(me.json()["csrf_token"])


def _parse_sse(text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    current: dict[str, Any] = {}
    for line in text.splitlines():
        if line.startswith("id: "):
            current["id"] = int(line[4:].strip())
        elif line.startswith("event: "):
            current["event"] = line[7:].strip()
        elif line.startswith("data: "):
            current["data"] = json.loads(line[6:].strip())
        elif line == "" and current:
            events.append(current)
            current = {}
    if current:
        events.append(current)
    return events


@pytest.fixture()
def phase5_env(tmp_path: Path) -> Iterator[tuple[TestClient, _FakeOAuth, FakeGmailConnector, Path]]:
    db_path = tmp_path / "phase5.db"
    app, oauth, gmail, _ = _build_env(db_path)
    with TestClient(app) as client:
        yield client, oauth, gmail, db_path


def test_phase5_routes_require_auth_and_csrf(
    phase5_env: tuple[TestClient, _FakeOAuth, FakeGmailConnector, Path],
) -> None:
    client, oauth, _, _ = phase5_env
    assert client.post("/runs", json={"user_request": "hi"}).status_code == 401
    assert client.get("/runs/missing").status_code == 401
    assert client.get("/runs/missing/events").status_code == 401
    assert client.post("/proposals/missing/approve").status_code == 401
    assert client.post("/proposals/missing/reject").status_code == 401
    assert client.post("/proposals/missing/edit", json={"args": {}}).status_code == 401

    _login(client, oauth, sub="u1", email="alice@example.com")
    # Missing CSRF header on mutating endpoints returns 403 with consistent error format.
    resp = client.post("/runs", json={"user_request": "hi"})
    assert resp.status_code == 403
    body = resp.json()
    assert "error" in body and "code" in body["error"] and "message" in body["error"]


def test_full_run_sse_replay_and_approve_flow(
    phase5_env: tuple[TestClient, _FakeOAuth, FakeGmailConnector, Path],
) -> None:
    client, oauth, gmail, _ = phase5_env
    csrf = _login(client, oauth, sub="u1", email="alice@example.com")

    run_resp = client.post(
        "/runs",
        json={"user_request": "Send follow-up to alice@example.com"},
        headers={"X-CSRF-Token": csrf},
    )
    assert run_resp.status_code == 201
    data = run_resp.json()
    assert data["status"] == "awaiting_approval"
    assert len(data["proposals"]) == 1
    assert len(gmail.sent) == 0

    run_id = data["id"]
    proposal_id = data["proposals"][0]["id"]

    # Fetch full SSE stream first.
    sse_full = client.get(f"/runs/{run_id}/events")
    assert sse_full.status_code == 200
    assert "text/event-stream" in sse_full.headers["content-type"]
    all_events = _parse_sse(sse_full.text)
    assert len(all_events) >= 2
    first_id = all_events[0]["id"]

    # Reconnect with Last-Event-ID: must replay only missed events after first_id.
    sse_replay = client.get(
        f"/runs/{run_id}/events",
        headers={"Last-Event-ID": str(first_id)},
    )
    replayed = _parse_sse(sse_replay.text)
    assert replayed
    assert all(ev["id"] > first_id for ev in replayed)

    # Approve executes exactly once; double-click with same idempotency key does NOT send twice.
    appr1 = client.post(
        f"/proposals/{proposal_id}/approve",
        json={"idempotency_key": "btn-click-1"},
        headers={"X-CSRF-Token": csrf},
    )
    assert appr1.status_code == 200
    assert appr1.json()["status"] == "executed"
    assert len(gmail.sent) == 1

    appr2 = client.post(
        f"/proposals/{proposal_id}/approve",
        json={"idempotency_key": "btn-click-1"},
        headers={"X-CSRF-Token": csrf},
    )
    assert appr2.status_code == 409
    assert len(gmail.sent) == 1

    # Audit log includes created, approved, and executed entries.
    audit_resp = client.get("/audit")
    assert audit_resp.status_code == 200
    event_types = {e["event_type"] for e in audit_resp.json()}
    assert "proposal.created" in event_types
    assert "approval.created" in event_types
    assert "execution.succeeded" in event_types


def test_edit_proposal_updates_hash_and_reject_blocks_execution(
    phase5_env: tuple[TestClient, _FakeOAuth, FakeGmailConnector, Path],
) -> None:
    client, oauth, gmail, _ = phase5_env
    csrf = _login(client, oauth, sub="u1", email="alice@example.com")

    run = client.post(
        "/runs",
        json={"user_request": "Follow up"},
        headers={"X-CSRF-Token": csrf},
    ).json()
    proposal = run["proposals"][0]
    old_hash = proposal["args_hash"]

    edited = client.post(
        f"/proposals/{proposal['id']}/edit",
        json={
            "args": {
                "to": ["alice@example.com"],
                "subject": "Updated subject",
                "body": "Updated body",
            }
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert edited.status_code == 200
    assert edited.json()["args_hash"] != old_hash

    rejected = client.post(
        f"/proposals/{proposal['id']}/reject",
        headers={"X-CSRF-Token": csrf},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    after_reject = client.post(
        f"/proposals/{proposal['id']}/approve",
        headers={"X-CSRF-Token": csrf},
    )
    assert after_reject.status_code == 409
    assert len(gmail.sent) == 0


def test_approving_after_server_restart_executes_cleanly(tmp_path: Path) -> None:
    db_path = tmp_path / "restart.db"
    shared_gmail = FakeGmailConnector()

    app1, oauth1, _, _ = _build_env(db_path, gmail=shared_gmail)
    with TestClient(app1) as client1:
        csrf = _login(client1, oauth1, sub="u-restart", email="alice@example.com")
        session_cookie = client1.cookies.get("session_id")
        run_data = client1.post(
            "/runs",
            json={"user_request": "Send follow-up"},
            headers={"X-CSRF-Token": csrf},
        ).json()
        run_id = run_data["id"]
        proposal_id = run_data["proposals"][0]["id"]
    assert len(shared_gmail.sent) == 0

    # Brand-new FastAPI app simulates a full server restart against the same DB.
    app2, _, _, _ = _build_env(db_path, gmail=shared_gmail)
    with TestClient(app2) as client2:
        client2.cookies.set("session_id", session_cookie or "")
        res = client2.post(
            f"/proposals/{proposal_id}/approve",
            headers={"X-CSRF-Token": csrf},
        )
        assert res.status_code == 200
        assert res.json()["status"] == "executed"
        assert len(shared_gmail.sent) == 1

        run_after = client2.get(f"/runs/{run_id}")
        assert run_after.status_code == 200
        assert run_after.json()["status"] == "completed"


def test_user_isolation_on_runs_and_proposals(
    phase5_env: tuple[TestClient, _FakeOAuth, FakeGmailConnector, Path],
) -> None:
    client_a, oauth, gmail, _ = phase5_env
    csrf_a = _login(client_a, oauth, sub="alice", email="alice@example.com")
    run_a = client_a.post(
        "/runs",
        json={"user_request": "Alice run"},
        headers={"X-CSRF-Token": csrf_a},
    ).json()
    run_a_id = run_a["id"]
    prop_a_id = run_a["proposals"][0]["id"]

    with TestClient(client_a.app) as client_b:
        csrf_b = _login(client_b, oauth, sub="bob", email="bob@example.com")
        assert client_b.get(f"/runs/{run_a_id}").status_code == 404
        assert client_b.get(f"/runs/{run_a_id}/events").status_code == 404
        assert (
            client_b.post(
                f"/proposals/{prop_a_id}/approve",
                headers={"X-CSRF-Token": csrf_b},
            ).status_code
            == 404
        )
        assert (
            client_b.post(
                f"/proposals/{prop_a_id}/reject",
                headers={"X-CSRF-Token": csrf_b},
            ).status_code
            == 404
        )
    assert len(gmail.sent) == 0


def test_kill_switch_blocks_approve_via_api(tmp_path: Path) -> None:
    app, oauth, gmail, _ = _build_env(tmp_path / "kill.db", writes_disabled=True)
    with TestClient(app) as client:
        csrf = _login(client, oauth, sub="u-kill", email="alice@example.com")
        run = client.post(
            "/runs",
            json={"user_request": "Send email"},
            headers={"X-CSRF-Token": csrf},
        ).json()
        prop_id = run["proposals"][0]["id"]
        res = client.post(
            f"/proposals/{prop_id}/approve",
            headers={"X-CSRF-Token": csrf},
        )
        assert res.status_code == 403
        assert "kill switch" in res.json()["error"]["message"].lower()
        assert len(gmail.sent) == 0


def test_rate_limit_and_request_size_limit(tmp_path: Path) -> None:
    app, oauth, _, _ = _build_env(
        tmp_path / "limits.db",
        rate_limit_per_minute=2,
        max_request_bytes=200,
    )
    with TestClient(app) as client:
        csrf = _login(client, oauth, sub="u-lim", email="alice@example.com")
        oversized = client.post(
            "/runs",
            json={"user_request": "x" * 500},
            headers={"X-CSRF-Token": csrf},
        )
        assert oversized.status_code == 413
        assert oversized.json()["error"]["code"] == "payload_too_large"

        r1 = client.post("/runs", json={"user_request": "one"}, headers={"X-CSRF-Token": csrf})
        r2 = client.post("/runs", json={"user_request": "two"}, headers={"X-CSRF-Token": csrf})
        r3 = client.post("/runs", json={"user_request": "three"}, headers={"X-CSRF-Token": csrf})
        assert r1.status_code == 201
        assert r2.status_code == 201
        assert r3.status_code == 429
        assert r3.json()["error"]["code"] == "rate_limited"
