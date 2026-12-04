"""`--log` / `--log-file`: デバッグ用の実行ログ（2026-12-04 社長依頼）.

実 Cursor の実行が「すぐ終わる」原因を、利用者の PC から 1 ファイルで持ち帰れるようにする。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from ai_company.cli import app
from ai_company.db.models import Task
from ai_company.services import runlog
from ai_company.services import worker_cursor as worker_cursor_mod
from ai_company.services.cursor_runner import RunnerCapture
from ai_company.services.scheduler import run_once
from ai_company.services.secretary import start_goal


@pytest.fixture(autouse=True)
def _close_log() -> Any:
    yield
    runlog.close_log()


def test_start_log_file_has_header_progress_screen_and_trace(
    tmp_env: Path, tmp_path: Path
) -> None:
    log = tmp_path / "run.log"
    out = CliRunner().invoke(
        app,
        [
            "start", "小さなCLIツールを作る", "--autonomous", "--runner", "mock",
            "--quiet", "--log-file", str(log),
        ],
    )
    assert out.exit_code == 0, out.output
    text = log.read_text(encoding="utf-8")
    assert "ai-company run log" in text and "command=start" in text
    assert "ai-company: " in text and "agent: " in text
    assert "Cursor APIキー環境変数: " in text
    assert "サイクル 1" in text  # progress kept even with --quiet
    assert "----- 画面出力 -----" in text and "【重役会議】" in text
    assert "----- status --debug -----" in text
    assert "実行ログを保存しました" in out.output
    assert not runlog.is_active()


def test_log_flag_writes_under_data_dir(tmp_env: Path) -> None:
    out = CliRunner().invoke(
        app, ["start", "小さなCLIツールを作る", "--autonomous", "--runner", "mock", "--log"]
    )
    assert out.exit_code == 0, out.output
    logs = list((tmp_env / "data" / "logs").glob("*-start.log"))
    assert len(logs) == 1


def test_no_log_option_writes_nothing(tmp_env: Path) -> None:
    out = CliRunner().invoke(app, ["start", "小さなCLIツールを作る"])
    assert out.exit_code == 0, out.output
    assert not (tmp_env / "data" / "logs").exists()


SECRET_STDERR = "Error: unknown option '--mode'\nconfig: password=hunter2\n"


def test_cursor_run_is_logged_in_full_and_redacted(
    db_session: Any, tmp_env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_cli(task: Task, *, stdout_path: Path, stderr_path: Path, **_: Any) -> RunnerCapture:
        Path(stdout_path).write_text("", encoding="utf-8")
        Path(stderr_path).write_text(SECRET_STDERR, encoding="utf-8")
        return RunnerCapture(
            exit_code=1,
            stdout="",
            stderr=SECRET_STDERR,
            timed_out=False,
            command=["agent", "-p", "--mode", "plan", "長いプロンプト本文" * 50],
        )

    monkeypatch.setattr(worker_cursor_mod, "run_cursor_cli", fake_cli)
    log = runlog.open_log(tmp_path / "c.log", command="test")
    started = start_goal(db_session, "小さなCLIツールを作る")
    run_once(db_session, runner="cursor", max_to_start=1, project_id=started.project.id)
    runlog.close_log()

    text = log.read_text(encoding="utf-8")
    assert "Cursor実行" in text and "終了コード=1" in text
    assert "agent -p --mode plan <prompt " in text
    assert "長いプロンプト本文" not in text  # the prompt is logged by size only
    assert "unknown option '--mode'" in text
    assert "hunter2" not in text


def test_crash_traceback_is_logged(
    tmp_env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ai_company.cli as cli_mod

    def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("boom for the log")

    monkeypatch.setattr(cli_mod, "start_goal", boom)
    log = tmp_path / "crash.log"
    out = CliRunner().invoke(app, ["start", "x", "--log-file", str(log)])
    assert out.exit_code != 0
    text = log.read_text(encoding="utf-8")
    assert "----- 例外 -----" in text and "boom for the log" in text
