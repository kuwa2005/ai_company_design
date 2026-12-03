"""Cursor の認証切れ（2026-12-04 社長報告）の回帰テスト.

1. ``doctor`` は CURSOR_API_KEY が無効でも ``agent whoami`` が exit 0 で
   「Login successful … unable to fetch user details」と返すため PASS にしていた。
2. 自動実行は認証エラーで全タスクが即失敗しても、最大 40 サイクルまで回り続けた。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ai_company.db.models import Execution, Task
from ai_company.services import worker_cursor as worker_cursor_mod
from ai_company.services.autonomous import continue_until_gate, run_autonomous
from ai_company.services.cursor_runner import (
    CURSOR_AUTH_ERROR,
    RunnerCapture,
    is_cursor_auth_error,
)
from ai_company.services.doctor import classify_cursor_auth
from ai_company.services.next_actions import human_next_actions
from ai_company.services.secretary import start_goal

# Output of agent 2026.11.22 (captured 2026-12-04).
INVALID_KEY_RUN = (
    "\x1b[33m⚠ Warning: The provided API key is invalid.\x1b[0m\n"
    "The API key was loaded from the CURSOR_API_KEY environment variable.\n"
    "Please check you have the right key, create a new one, or authenticate without it.\n"
)
NO_LOGIN_RUN = (
    "Error: Authentication required. Please run 'agent login' first, "
    "or set CURSOR_API_KEY environment variable.\n"
)
STALE_LOGIN_RUN = (
    "Your stored authentication is invalid. Please log in again.\n\n"
    "Please run 'agent login' to authenticate.\n"
)
WHOAMI_INVALID_KEY = "✓ Login successful!\nLogged in (unable to fetch user details)\n"


# --- detection ----------------------------------------------------------------


@pytest.mark.parametrize("text", [INVALID_KEY_RUN, NO_LOGIN_RUN, STALE_LOGIN_RUN])
def test_auth_failures_are_detected(text: str) -> None:
    assert is_cursor_auth_error(text)


@pytest.mark.parametrize("text", ["", "tests failed: 3", '{"type":"result"}'])
def test_other_failures_are_not_auth(text: str) -> None:
    assert not is_cursor_auth_error(text)


# --- 1. doctor ----------------------------------------------------------------


def test_doctor_fails_on_whoami_success_with_rejected_key() -> None:
    status, detail, hint = classify_cursor_auth(0, WHOAMI_INVALID_KEY, api_key_set=True)
    assert status == "FAIL", detail
    assert "CURSOR_API_KEY" in hint


def test_doctor_fails_when_key_set_but_not_logged_in() -> None:
    status, _, hint = classify_cursor_auth(0, "Not logged in\n", api_key_set=True)
    assert status == "FAIL"
    assert "CURSOR_API_KEY" in hint


def test_doctor_warns_when_simply_not_logged_in() -> None:
    # mock still works without a login, so this is a warning, not a failure
    status, _, hint = classify_cursor_auth(0, "Not logged in\n", api_key_set=False)
    assert status == "WARN"
    assert "agent login" in hint


def test_doctor_passes_a_real_login() -> None:
    status, _, _ = classify_cursor_auth(0, "✓ Logged in as someone\n", api_key_set=False)
    assert status == "PASS"


# --- 2. autonomous loops stop at once -------------------------------------------


def _fake_auth_failure(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    def fake_cli(task: Task, *, stdout_path: Path, stderr_path: Path, **_: Any) -> RunnerCapture:
        calls.append(task.id)
        Path(stdout_path).write_text("", encoding="utf-8")
        Path(stderr_path).write_text(INVALID_KEY_RUN, encoding="utf-8")
        return RunnerCapture(
            exit_code=1, stdout="", stderr=INVALID_KEY_RUN, timed_out=False, command=["agent"]
        )

    monkeypatch.setattr(worker_cursor_mod, "run_cursor_cli", fake_cli)
    return calls


def test_autonomous_stops_on_first_auth_failure(
    db_session: Session, tmp_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _fake_auth_failure(monkeypatch)
    started = start_goal(db_session, "小さなCLIツールを作る")

    auto = run_autonomous(
        db_session, project_id=started.project.id, max_cycles=40, runner="cursor"
    )

    assert auto.stopped_reason == "cursor_auth"
    assert auto.cycles == 1
    assert len(calls) == 1  # one Cursor call, not 40 cycles of them
    marked = db_session.scalar(select(func.count()).select_from(Execution))
    assert marked == 1
    execution = db_session.scalars(select(Execution)).one()
    assert (execution.result_json or {}).get("error_kind") == CURSOR_AUTH_ERROR

    text = human_next_actions(
        db_session,
        runner="cursor",
        project_id=started.project.id,
        stopped_reason=auto.stopped_reason,
    )
    assert "agent login" in text and "ai-company doctor" in text


def test_scheduler_continue_stops_on_auth_failure(
    db_session: Session, tmp_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _fake_auth_failure(monkeypatch)
    started = start_goal(db_session, "小さなCLIツールを作る")

    auto = continue_until_gate(
        db_session, project_id=started.project.id, max_cycles=40, runner="cursor"
    )

    assert auto.stopped_reason == "cursor_auth"
    assert len(calls) == 1
