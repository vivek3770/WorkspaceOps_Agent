"""Tests for GeminiAgentModel adapter, API-key redaction, and per-user connectors."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography.fernet import Fernet

from apps.api.app.agent.gemini_model import GeminiAgentModel
from apps.api.app.agent.tools import ALLOWED_TOOL_NAMES, build_agent_tools
from apps.api.app.auth.connector_factory import build_user_connectors
from apps.api.app.auth.crypto import TokenCipher
from apps.api.app.auth.oauth import (
    APPROVED_OAUTH_SCOPES,
    GoogleOAuthClient,
    OAuthExchangeError,
    OAuthTokenResult,
    VerifiedGoogleUser,
)
from apps.api.app.db.models import OAuthToken, User
from apps.api.app.db.session import create_db_engine, create_session_factory, init_db
from apps.api.app.logging_config import redact_text


class _FakeBoundChatModel:
    def __init__(self, response: Any) -> None:
        self._response = response
        self.last_messages: list[Any] = []

    def invoke(self, messages: list[Any]) -> Any:
        self.last_messages = messages
        return self._response


class _FakeChatModel:
    def __init__(self, response: Any) -> None:
        self._response = response
        self.bound_tools: list[Any] = []
        self.bound_client = _FakeBoundChatModel(response)

    def bind_tools(self, tools: list[Any]) -> _FakeBoundChatModel:
        self.bound_tools = list(tools)
        return self.bound_client


class _FakeRefreshOAuth(GoogleOAuthClient):
    def __init__(self, *, should_fail_invalid_grant: bool = False) -> None:
        self.should_fail = should_fail_invalid_grant
        self.refresh_calls = 0

    def exchange_code(
        self, *, code: str, code_verifier: str, redirect_uri: str
    ) -> OAuthTokenResult:
        raise NotImplementedError

    def verify_id_token(self, id_token: str) -> VerifiedGoogleUser:
        raise NotImplementedError

    def refresh_access_token(self, refresh_token: str) -> OAuthTokenResult:
        self.refresh_calls += 1
        if self.should_fail:
            raise OAuthExchangeError("Refresh token expired or revoked; please reconnect Google")
        return OAuthTokenResult(
            access_token="ya29.refreshed-token",
            refresh_token=refresh_token,
            expires_in=3600,
            scope=" ".join(APPROVED_OAUTH_SCOPES),
            id_token="",
        )


def test_gemini_adapter_binds_only_read_and_propose_tools_and_maps_tool_calls() -> None:
    fake_response = SimpleNamespace(
        content="Let me check your leads sheet.",
        tool_calls=[
            {
                "id": "tc-1",
                "name": "read_sheet",
                "args": {"spreadsheet_id": "sheet-1", "cell_range": "Leads!A1:D10"},
            }
        ],
        usage_metadata={"total_tokens": 312},
    )
    fake_llm = _FakeChatModel(fake_response)
    model = GeminiAgentModel(
        api_key="dummy-key",
        model_name="gemini-2.5-flash-lite",
        chat_model=fake_llm,
    )

    tools = build_agent_tools()
    turn = model.plan(
        system_prompt="Rules",
        user_request="Read leads",
        observations=[],
        clarifications=[],
        tools=tools,
    )

    bound_names = {t.name for t in fake_llm.bound_tools}
    assert bound_names == set(ALLOWED_TOOL_NAMES)
    for forbidden in ["send_email", "create_draft", "create_event", "update_cells"]:
        assert forbidden not in bound_names

    assert turn.content == "Let me check your leads sheet."
    assert len(turn.tool_calls) == 1
    assert turn.tool_calls[0].name == "read_sheet"
    assert turn.tokens_used == 312


def test_gemini_adapter_handles_list_content_blocks_and_empty_tokens() -> None:
    fake_response = SimpleNamespace(
        content=[{"type": "text", "text": "Here is your summary."}, "Extra line."],
        tool_calls=[],
        usage_metadata=None,
    )
    model = GeminiAgentModel(
        api_key="dummy-key",
        model_name="gemini-2.5-flash-lite",
        chat_model=_FakeChatModel(fake_response),
    )
    turn = model.plan(
        system_prompt="Rules",
        user_request="Summarize",
        observations=[{"tool": "read_email", "result": {"subject": "Hi"}}],
        clarifications=[],
        tools=build_agent_tools(),
    )
    assert "Here is your summary." in turn.content
    assert "Extra line." in turn.content
    assert turn.tool_calls == []
    assert turn.tokens_used == 0


def test_gemini_api_key_pattern_is_redacted_in_logs() -> None:
    fake_gemini_key = "".join(["AIza", "SyFakeKeyForRedactionTest1234567890"])
    redacted = redact_text(f"error calling Gemini with key={fake_gemini_key}")
    assert fake_gemini_key not in redacted
    assert "[REDACTED]" in redacted


def test_connector_factory_refreshes_expired_token_and_saves_encrypted(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'conn.db'}")
    init_db(engine)
    factory = create_session_factory(engine)
    key = Fernet.generate_key().decode("ascii")
    cipher = TokenCipher(key)
    oauth = _FakeRefreshOAuth()

    with factory() as db:
        user = User(google_sub="sub-g", email="test@example.com", display_name="Test")
        db.add(user)
        db.flush()
        db.add(
            OAuthToken(
                user_id=user.id,
                encrypted_access_token=cipher.encrypt("ya29.expired"),
                encrypted_refresh_token=cipher.encrypt("1//04refresh"),
                scopes=" ".join(APPROVED_OAUTH_SCOPES),
                expires_at=datetime.now(UTC) - timedelta(minutes=10),
                needs_reconnect=False,
            )
        )
        db.commit()

        sheets, gmail, calendar = build_user_connectors(
            db,
            user_id=user.id,
            cipher=cipher,
            oauth_client=oauth,
        )
        assert oauth.refresh_calls == 1
        assert sheets is not None and gmail is not None and calendar is not None

        row = db.query(OAuthToken).filter_by(user_id=user.id).one()
        assert "ya29.refreshed-token" not in row.encrypted_access_token
        assert cipher.decrypt(row.encrypted_access_token) == "ya29.refreshed-token"
        assert row.needs_reconnect is False


def test_connector_factory_marks_needs_reconnect_on_invalid_grant(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'conn_exp.db'}")
    init_db(engine)
    factory = create_session_factory(engine)
    key = Fernet.generate_key().decode("ascii")
    cipher = TokenCipher(key)
    oauth = _FakeRefreshOAuth(should_fail_invalid_grant=True)

    with factory() as db:
        user = User(google_sub="sub-exp", email="exp@example.com", display_name="Exp")
        db.add(user)
        db.flush()
        db.add(
            OAuthToken(
                user_id=user.id,
                encrypted_access_token=cipher.encrypt("ya29.expired"),
                encrypted_refresh_token=cipher.encrypt("1//04revoked"),
                scopes=" ".join(APPROVED_OAUTH_SCOPES),
                expires_at=datetime.now(UTC) - timedelta(minutes=10),
                needs_reconnect=False,
            )
        )
        db.commit()

        with pytest.raises(OAuthExchangeError, match="reconnect"):
            build_user_connectors(db, user_id=user.id, cipher=cipher, oauth_client=oauth)

        row = db.query(OAuthToken).filter_by(user_id=user.id).one()
        assert row.needs_reconnect is True


def test_gemini_adapter_redacts_api_key_in_error_message() -> None:
    fake_key = "".join(["AIza", "SySecretKeyThatMustNotLeak12345678"])

    class _FailingBound:
        def invoke(self, _messages: list[Any]) -> Any:
            raise RuntimeError(f"403 invalid key={fake_key}")

    class _FailingChat:
        def bind_tools(self, _tools: list[Any]) -> _FailingBound:
            return _FailingBound()

    model = GeminiAgentModel(
        api_key=fake_key,
        model_name="gemini-2.5-flash-lite",
        chat_model=_FailingChat(),
    )
    with pytest.raises(RuntimeError) as exc_info:
        model.plan(
            system_prompt="Rules",
            user_request="Hi",
            observations=[],
            clarifications=[],
            tools=build_agent_tools(),
        )
    assert fake_key not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)
