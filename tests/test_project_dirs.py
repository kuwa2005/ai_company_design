"""案件ごとのフォルダ（2026-12-05 社長依頼: エクスポートはフォルダのコピーで済むように）."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company.cli import app
from ai_company.db.models import Task
from ai_company.services import project_dirs as pd
from ai_company.services import runlog
from ai_company.services import worker_cursor as worker_cursor_mod
from ai_company.services.cursor_runner import RunnerCapture
from ai_company.services.scheduler import run_once
from ai_company.services.secretary import start_goal
from tests.conftest import run_until_released, write_settings_override

GOAL = "社内向けの勤怠集計CLIツールを作る"


def test_new_project_gets_its_own_folder(db_session: Session, tmp_env: Path) -> None:
    result = start_goal(db_session, GOAL)
    folder = pd.project_dir(result.project.id)
    assert folder is not None and folder.parent == tmp_env / "projects"
    assert folder.name.endswith("_" + result.project.id.rsplit("-", 1)[-1][:8])
    assert "勤怠集計CLIツール" in folder.name
    for sub in pd.SUBDIRS:
        assert (folder / sub).is_dir()
    assert "エクスポート" in (folder / "README.md").read_text(encoding="utf-8")
    # 議事録は案件フォルダの minutes/
    assert (folder / "minutes" / f"{result.project.id}_kickoff.md").exists()
    assert not (tmp_env / "data" / "meetings").exists()


def test_folder_is_found_after_restart(db_session: Session, tmp_env: Path) -> None:
    result = start_goal(db_session, GOAL)
    folder = pd.project_dir(result.project.id)
    pd.clear_cache()
    assert pd.project_dir(result.project.id) == folder


def test_full_run_keeps_everything_in_the_folder(db_session: Session, tmp_env: Path) -> None:
    result = start_goal(db_session, GOAL)
    pid = result.project.id
    auto = run_until_released(db_session, pid, max_cycles=300, runner="mock")
    assert auto.release_candidate_id is not None, auto.stopped_reason
    folder = pd.project_dir(pid)
    assert folder is not None
    assert (folder / "release" / f"{pid}.md").exists()
    assert any((folder / "executions").iterdir())
    assert list((folder / "work" / "docs").rglob("*.md")), "deliverables live in work/"
    data = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    assert data["project"]["id"] == pid and data["project"]["status"] == "DONE"
    assert data["tasks"] and all("status" in t for t in data["tasks"])
    # nothing project-specific left at the top of the data dir
    assert not (tmp_env / "data" / "executions" / "release_candidates").exists()

    # the folder alone is the export: copy it and it still has the whole record
    copied = tmp_env / "exported"
    shutil.copytree(folder, copied)
    assert json.loads((copied / "project.json").read_text(encoding="utf-8"))["tasks"]


def test_cursor_worker_works_in_the_project_folder(
    db_session: Session, tmp_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def fake_cli(task: Task, *, stdout_path: Path, stderr_path: Path, **kw: Any) -> RunnerCapture:
        seen["cwd"] = kw.get("cwd")
        Path(stdout_path).write_text("", encoding="utf-8")
        Path(stderr_path).write_text("", encoding="utf-8")
        return RunnerCapture(
            exit_code=1, stdout="", stderr="x", timed_out=False, command=["agent"]
        )

    monkeypatch.setattr(worker_cursor_mod, "run_cursor_cli", fake_cli)
    started = start_goal(db_session, GOAL)
    run_once(db_session, runner="cursor", max_to_start=1, project_id=started.project.id)
    assert seen["cwd"] == str(pd.work_dir(started.project.id))

    write_settings_override(tmp_env, projects={"per_project_workspace": False})
    other = start_goal(db_session, "別の社内ツールを作る")
    run_once(db_session, runner="cursor", max_to_start=1, project_id=other.project.id)
    assert seen["cwd"] == str(tmp_env)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_work_folder_is_a_git_repo(db_session: Session, tmp_env: Path) -> None:
    write_settings_override(tmp_env, projects={"git_init": True})
    result = start_goal(db_session, GOAL)
    work = pd.work_dir(result.project.id)
    assert work is not None and (work / ".git").is_dir()
    from ai_company.services.evidence import snapshot_head

    assert snapshot_head(work)  # a baseline exists for the evidence check


def test_run_log_is_copied_into_the_project(tmp_env: Path, tmp_path: Path) -> None:
    log = tmp_path / "run.log"
    out = CliRunner().invoke(
        app,
        ["start", GOAL, "--autonomous", "--runner", "mock", "--quiet", "--log-file", str(log)],
    )
    assert out.exit_code == 0, out.output
    assert not runlog.is_active()
    folders = list((tmp_env / "projects").iterdir())
    assert len(folders) == 1
    assert (folders[0] / "logs" / "run.log").exists()
    assert "案件フォルダ:" in out.output


def test_export_command_refreshes_project_json(tmp_env: Path) -> None:
    out = CliRunner().invoke(app, ["start", GOAL])
    assert out.exit_code == 0, out.output
    out = CliRunner().invoke(app, ["export"])
    assert out.exit_code == 0, out.output
    folder = next((tmp_env / "projects").iterdir())
    data = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    assert data["format"] == "ai-company/project-export@1"
    assert "書き出しました" in out.output.replace("\n", "")
