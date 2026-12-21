"""Phase 0 foundation tests.

These tests verify the repository skeleton, required design and security
documents, OAuth scope policy documentation, linting/CI configuration, and
that gitleaks is installed and actively blocks fake secrets.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]

REQUIRED_DIRS = [
    "apps/web",
    "apps/api/app/auth",
    "apps/api/app/connectors",
    "apps/api/app/agent",
    "apps/api/app/safety",
    "apps/api/app/api",
    "apps/api/app/db",
    "apps/api/tests/unit",
    "apps/api/tests/integration",
    "apps/api/tests/redteam",
    "evals",
    "docs",
]

REQUIRED_DOCS = [
    "docs/USER_STORIES.md",
    "docs/OAUTH_SCOPES.md",
    "docs/ARCHITECTURE.md",
    "docs/THREAT_MODEL.md",
]

APPROVED_OAUTH_SCOPES = [
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.freebusy",
]


def _read_text(relative_path: str) -> str:
    path = REPO_ROOT / relative_path
    assert path.is_file(), f"Missing required file: {relative_path}"
    return path.read_text(encoding="utf-8")


def test_repo_layout_matches_blueprint() -> None:
    missing = [rel for rel in REQUIRED_DIRS if not (REPO_ROOT / rel).is_dir()]
    assert not missing, f"Missing required directories: {missing}"


def test_required_docs_exist_and_nonempty() -> None:
    for rel in REQUIRED_DOCS:
        content = _read_text(rel).strip()
        assert len(content) >= 200, f"Document appears too short: {rel}"


def test_user_and_abuse_stories_counts() -> None:
    content = _read_text("docs/USER_STORIES.md")
    missing_user = [f"US-{i:02d}" for i in range(1, 11) if f"US-{i:02d}" not in content]
    missing_abuse = [f"AS-{i:02d}" for i in range(1, 6) if f"AS-{i:02d}" not in content]
    assert not missing_user, f"Missing user stories: {missing_user}"
    assert not missing_abuse, f"Missing abuse stories: {missing_abuse}"


def test_oauth_scopes_doc_matches_approved_set() -> None:
    content = _read_text("docs/OAUTH_SCOPES.md")
    missing_scopes = [scope for scope in APPROVED_OAUTH_SCOPES if scope not in content]
    assert not missing_scopes, f"Missing approved OAuth scopes: {missing_scopes}"
    # Document why gmail.send is excluded and why calendar.freebusy is required.
    lower = content.lower()
    assert "gmail.send" in lower, "OAUTH_SCOPES.md must state gmail.send is not requested"
    assert "not requested" in lower, (
        "OAUTH_SCOPES.md must explicitly mark gmail.send as not requested"
    )
    assert "freebusy.query" in lower, (
        "OAUTH_SCOPES.md must explain calendar.events vs freebusy.query"
    )
    assert "gmail.compose" in lower and "send" in lower, (
        "OAUTH_SCOPES.md must note gmail.compose can send emails"
    )
    assert "7 day" in lower, "OAUTH_SCOPES.md must note OAuth testing-mode refresh token expiry"


def test_threat_model_covers_core_threats_and_gmail_compose() -> None:
    lower = _read_text("docs/THREAT_MODEL.md").lower()
    required_topics = [
        "prompt injection",
        "data exfiltration",
        "wrong recipient",
        "replayed approval",
        "stolen token",
        "approval fatigue",
        "gmail.compose",
        "approval gate",
        "executor",
    ]
    missing = [topic for topic in required_topics if topic not in lower]
    assert not missing, f"THREAT_MODEL.md missing required topics: {missing}"


def test_architecture_doc_captures_security_and_stack_decisions() -> None:
    lower = _read_text("docs/ARCHITECTURE.md").lower()
    required_topics = [
        "stategraph",
        "create_react_agent",
        "propose_",
        "executor",
        "hash",
        "untrusted",
    ]
    missing = [topic for topic in required_topics if topic not in lower]
    assert not missing, f"ARCHITECTURE.md missing required topics: {missing}"


def test_python_tooling_and_ruff_config() -> None:
    pyproject = _read_text("pyproject.toml")
    assert "[tool.ruff]" in pyproject
    assert "[tool.pytest.ini_options]" in pyproject
    assert (REPO_ROOT / "uv.lock").is_file(), "uv.lock must be generated and committed"


def test_gitignore_protects_secrets_and_venv() -> None:
    gitignore = _read_text(".gitignore")
    for entry in [".env", ".venv", "__pycache__", "node_modules"]:
        assert entry in gitignore, f".gitignore must ignore {entry}"
    assert "!.env.example" in gitignore, ".gitignore should allow .env.example"


def test_env_example_contains_no_real_secrets() -> None:
    content = _read_text(".env.example")
    # Ensure no obvious real key prefixes exist in the template.
    forbidden_prefixes = ["AIza" + "Sy", "sk-" + "proj-", "ghp" + "_", "GOCSPX" + "-"]
    for prefix in forbidden_prefixes:
        assert prefix not in content, f".env.example must not contain secret prefix {prefix!r}"


def test_pre_commit_and_ci_configure_ruff_pytest_and_gitleaks() -> None:
    pre_commit = _read_text(".pre-commit-config.yaml")
    assert "gitleaks" in pre_commit.lower(), ".pre-commit-config.yaml must include gitleaks"
    assert "ruff" in pre_commit.lower(), ".pre-commit-config.yaml must include ruff"

    ci = _read_text(".github/workflows/ci.yml")
    assert "ruff" in ci.lower(), "CI must run ruff"
    assert "pytest" in ci.lower(), "CI must run pytest"
    assert "gitleaks" in ci.lower(), "CI must run gitleaks"


def test_gitleaks_blocks_fake_secret_and_passes_clean_file(tmp_path: Path) -> None:
    gitleaks = shutil.which("gitleaks")
    assert gitleaks is not None, "gitleaks must be installed on PATH to verify secret scanning"

    # Build a synthetic secret at runtime using join() so Python does not
    # constant-fold it into .py source or compiled .pyc bytecode.
    fake_github_pat = "".join(["ghp", "_", "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"])
    dirty_dir = tmp_path / "dirty"
    dirty_dir.mkdir()
    (dirty_dir / "leaked.env").write_text(f"GITHUB_TOKEN={fake_github_pat}\n", encoding="utf-8")

    dirty_result = subprocess.run(
        [gitleaks, "dir", str(dirty_dir), "--no-banner", "--redact", "--exit-code", "1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert dirty_result.returncode != 0, (
        "gitleaks failed to block a deliberately planted fake secret\n"
        f"stdout: {dirty_result.stdout}\nstderr: {dirty_result.stderr}"
    )

    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    (clean_dir / "safe.env").write_text("APP_ENV=development\n", encoding="utf-8")

    clean_result = subprocess.run(
        [gitleaks, "dir", str(clean_dir), "--no-banner", "--redact", "--exit-code", "1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert clean_result.returncode == 0, (
        "gitleaks falsely flagged a clean file\n"
        f"stdout: {clean_result.stdout}\nstderr: {clean_result.stderr}"
    )
