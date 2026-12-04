"""Cursor のサンドボックスが起動できない PC（2026-12-04 社長の実行ログ）の回帰テスト.

agent 2026.12.02 / Ubuntu: 全タスクが 1.2 秒で
"Sandbox mode is enabled but not available on this system" により失敗していた。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.config import CURSOR_SANDBOX_ENV, clear_config_cache, load_config
from ai_company.db.models import Execution, Task
from ai_company.services import worker_cursor as worker_cursor_mod
from ai_company.services.autonomous import continue_until_gate, run_autonomous
from ai_company.services.cursor_runner import (
    CURSOR_SANDBOX_ERROR,
    RunnerCapture,
    build_cursor_command,
    cursor_environment_error,
)
from ai_company.services.doctor import classify_cursor_sandbox
from ai_company.services.next_actions import human_next_actions
from ai_company.services.secretary import start_goal

# Verbatim from the owner's run log.
SANDBOX_STDERR = (
    "Error: Sandbox mode is enabled but not available on this system. Sandbox failed "
    "to start, possibly due to AppArmor configuration. Visit https://cursor.com/docs/"
    "agent/terminal for troubleshooting steps.\n"
    "Run 'agent sandbox disable' to switch to allowlist mode.\n"
)
SANDBOX_OK = (
    "Executing command: true\nWorking directory: /tmp/x\n\n=== COMMAND SUCCESS ===\nExit code: 0\n"
)


def test_sandbox_error_is_an_environment_error() -> None:
    assert cursor_environment_error(SANDBOX_STDERR) == CURSOR_SANDBOX_ERROR
    assert cursor_environment_error("Error: tests failed") is None


def test_doctor_sandbox_check() -> None:
    assert classify_cursor_sandbox(0, SANDBOX_OK)[0] == "PASS"
    status, detail, hint = classify_cursor_sandbox(1, SANDBOX_STDERR)
    assert status == "FAIL"
    assert "Sandbox mode is enabled but not available" in detail
    assert "7.14" in hint


def _fake_sandbox_failure(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    def fake_cli(task: Task, *, stdout_path: Path, stderr_path: Path, **_: Any) -> RunnerCapture:
        calls.append(task.id)
        Path(stdout_path).write_text("", encoding="utf-8")
        Path(stderr_path).write_text(SANDBOX_STDERR, encoding="utf-8")
        return RunnerCapture(
            exit_code=1, stdout="", stderr=SANDBOX_STDERR, timed_out=False, command=["agent"]
        )

    monkeypatch.setattr(worker_cursor_mod, "run_cursor_cli", fake_cli)
    return calls


def test_autonomous_stops_on_first_sandbox_failure(
    db_session: Session, tmp_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _fake_sandbox_failure(monkeypatch)
    started = start_goal(db_session, "小さなCLIツールを作る")

    auto = run_autonomous(
        db_session, project_id=started.project.id, max_cycles=40, runner="cursor"
    )

    assert auto.stopped_reason == "cursor_sandbox"
    assert auto.cycles == 1 and len(calls) == 1
    execution = db_session.scalars(select(Execution)).one()
    assert (execution.result_json or {}).get("error_kind") == CURSOR_SANDBOX_ERROR
    text = human_next_actions(
        db_session,
        runner="cursor",
        project_id=started.project.id,
        stopped_reason=auto.stopped_reason,
    )
    assert "agent sandbox run true" in text
    assert "AI_COMPANY_CURSOR_SANDBOX=disabled" in text
    assert "承認" in text


def test_scheduler_continue_stops_on_sandbox_failure(
    db_session: Session, tmp_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _fake_sandbox_failure(monkeypatch)
    started = start_goal(db_session, "小さなCLIツールを作る")
    auto = continue_until_gate(
        db_session, project_id=started.project.id, max_cycles=40, runner="cursor"
    )
    assert auto.stopped_reason == "cursor_sandbox"
    assert len(calls) == 1


def test_sandbox_env_override(tmp_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clear_config_cache()
    assert load_config().cursor_runner.sandbox == "enabled"  # shipped default

    monkeypatch.setenv(CURSOR_SANDBOX_ENV, "disabled")
    clear_config_cache()
    cfg = load_config().cursor_runner
    assert cfg.sandbox == "disabled"
    cmd = build_cursor_command("p", config=cfg)
    assert cmd[cmd.index("--sandbox") + 1] == "disabled"

    monkeypatch.setenv(CURSOR_SANDBOX_ENV, "off")
    clear_config_cache()
    with pytest.raises(ValueError, match=CURSOR_SANDBOX_ENV):
        load_config()
    monkeypatch.delenv(CURSOR_SANDBOX_ENV)
    clear_config_cache()
