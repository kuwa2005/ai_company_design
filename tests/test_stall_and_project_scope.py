"""実 Cursor 実行（2026-12-04 社長報告）で 15 秒・40 サイクルが空回りした件の回帰テスト.

1. 失敗タスクの後ろで WAITING が残ると、`start --autonomous` は起動ゼロのまま
   最大サイクルまで回り続けた → 数サイクルで "stalled" として止まり、原因を案内する。
2. `start --autonomous` が、以前の失敗案件の残り（上司再計画など）を先に起動していた
   → 対象案件のタスクだけを起動する。
3. Cursor が終了コード 1 で落ちても「unparseable_or_missing_json」としか出なかった
   → Cursor 自身のエラー出力（伏せ字済み）を表示・記録し、原因は終了コードにする。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import Execution, Task
from ai_company.services import worker_cursor as worker_cursor_mod
from ai_company.services.autonomous import run_autonomous
from ai_company.services.cursor_runner import RunnerCapture, cursor_error_excerpt
from ai_company.services.next_actions import human_next_actions
from ai_company.services.progress import set_progress
from ai_company.services.result_parser import failure_cause_of
from ai_company.services.scheduler import run_once
from ai_company.services.secretary import start_goal

# --- 1. stall --------------------------------------------------------------------


def test_autonomous_stops_when_only_work_behind_failures_is_left(
    db_session: Session, tmp_env: Path
) -> None:
    started = start_goal(db_session, "小さなCLIツールを作る")
    pid = started.project.id

    auto = run_autonomous(
        db_session, project_id=pid, max_cycles=40, runner="mock", mock_succeed=False
    )

    assert auto.stopped_reason == "stalled"
    assert auto.cycles < 15, auto.cycles
    text = human_next_actions(
        db_session, runner="mock", project_id=pid, stopped_reason=auto.stopped_reason
    )
    assert "失敗したタスクの原因" in text
    assert "ai-company task handoff-manager" in text
    # the failures tripped the circuit breaker: say so, and when it closes
    assert "安全装置（サーキットブレーカー）が作動中" in text
    assert "頃に自動で解除されます" in text


# --- 2. project scope ------------------------------------------------------------


def test_scoped_cycle_starts_only_that_projects_tasks(
    db_session: Session, tmp_env: Path
) -> None:
    old = start_goal(db_session, "小さなCLIツールを作る")
    new = start_goal(db_session, "別の小さなCLIツールを作る")
    old_ready = db_session.scalars(
        select(Task.id).where(Task.project_id == old.project.id, Task.status == "READY")
    ).all()
    assert old_ready, "前提: 旧案件に実行待ちがある"

    sched = run_once(db_session, runner="mock", project_id=new.project.id)

    assert sched.started > 0
    started_ids = {d["task_id"] for d in sched.details if d.get("result") == "STARTED"}
    projects = {
        db_session.get(Task, tid).project_id  # type: ignore[union-attr]
        for tid in started_ids
    }
    assert projects == {new.project.id}


# --- 3. Cursor error output ------------------------------------------------------

CRASH_STDERR = (
    "\x1b[31mError: Your plan does not include model 'foo'.\x1b[0m\n"
    "debug: token=abcd1234 password=hunter2\n"
)


def test_error_excerpt_is_one_line_without_ansi_and_redacted() -> None:
    text = cursor_error_excerpt(CRASH_STDERR)
    assert "\x1b" not in text and "\n" not in text
    assert "Your plan does not include model" in text
    assert "hunter2" not in text


def test_crash_cause_is_exit_code_not_parser() -> None:
    cause = failure_cause_of(
        {"status": "failed", "parse_error": "unparseable_or_missing_json"}, exit_code=1
    )
    assert cause == "exit_code=1"


def test_cursor_crash_records_and_shows_its_error(
    db_session: Session,
    tmp_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lines: list[str] = []
    set_progress(True, printer=lines.append)
    def fake_cli(task: Task, *, stdout_path: Path, stderr_path: Path, **_: Any) -> RunnerCapture:
        Path(stdout_path).write_text("", encoding="utf-8")
        Path(stderr_path).write_text(CRASH_STDERR, encoding="utf-8")
        return RunnerCapture(
            exit_code=1, stdout="", stderr=CRASH_STDERR, timed_out=False, command=["agent"]
        )

    monkeypatch.setattr(worker_cursor_mod, "run_cursor_cli", fake_cli)
    started = start_goal(db_session, "小さなCLIツールを作る")

    run_once(db_session, runner="cursor", max_to_start=1, project_id=started.project.id)

    execution = db_session.scalars(select(Execution)).one()
    data = execution.result_json or {}
    assert "Your plan does not include model" in data["stderr_excerpt"]
    assert data.get("error_kind") is None  # not an auth failure: keep going
    assert failure_cause_of(data, exit_code=execution.exit_code) == "exit_code=1"
    set_progress(False)
    shown = "\n".join(lines)
    assert "エラー出力=" in shown and "Your plan does not include model" in shown
    assert "hunter2" not in shown
