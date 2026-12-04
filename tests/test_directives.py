"""社長の追加指示（進行中・完了済みの案件に指示を足す）."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.db.models import Project, Task
from ai_company.enums import ProjectStatus, TaskKind, TaskStatus
from ai_company.services import directives as dv
from ai_company.services.completion_report import report_path
from ai_company.services.decisions import president_decisions
from ai_company.services.secretary import start_goal
from ai_company.services.stocktake import close_project
from tests.conftest import run_until_released

GOAL = "社内向けの勤怠集計CLIツールを作る"


def test_directive_files_work_and_reaches_prompts(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, GOAL).project.id
    res = dv.add_directive(db_session, pid, "CSV 出力にも対応して")
    assert res.number == 1 and not res.reopened
    task = res.task
    assert task.kind == TaskKind.IMPLEMENTATION
    assert task.title.startswith("社長の追加指示 #1: CSV 出力")
    assert "CSV 出力にも対応して" in task.objective
    decisions = president_decisions(db_session, pid)
    assert any(d.question == "社長の追加指示 #1" and "CSV" in d.answer for d in decisions)
    with pytest.raises(ValueError, match="同じ指示"):
        dv.add_directive(db_session, pid, "CSV  出力にも対応して ")
    with pytest.raises(ValueError, match="空"):
        dv.add_directive(db_session, pid, "   ")


def test_directive_reopens_done_project_and_releases_again(
    db_session: Session, tmp_env: Path
) -> None:
    pid = start_goal(db_session, GOAL).project.id
    auto = run_until_released(db_session, pid, max_cycles=300, runner="mock")
    assert auto.release_candidate_id is not None
    project = db_session.get(Project, pid)
    assert project is not None and project.status == ProjectStatus.DONE

    res = dv.add_directive(db_session, pid, "集計結果に部署別の小計を加えて")
    assert res.reopened
    assert project.status == ProjectStatus.ACTIVE
    db_session.commit()
    auto = run_until_released(db_session, pid, max_cycles=300, runner="mock")
    db_session.refresh(project)
    assert project.status == ProjectStatus.DONE
    db_session.refresh(res.task)
    assert res.task.status == TaskStatus.DONE
    report = report_path(pid)
    assert report is not None
    text = report.read_text(encoding="utf-8")
    assert "社長の追加指示 #1: 集計結果に部署別の小計を加えて（反映済み）" in text


def test_directive_refused_for_cancelled_and_over_limit(
    db_session: Session, tmp_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = start_goal(db_session, GOAL).project.id
    monkeypatch.setattr(dv, "MAX_DIRECTIVES_PER_PROJECT", 1)
    dv.add_directive(db_session, pid, "一つ目")
    with pytest.raises(ValueError, match="上限"):
        dv.add_directive(db_session, pid, "二つ目")
    close_project(db_session, pid)
    with pytest.raises(ValueError, match="中止"):
        dv.add_directive(db_session, pid, "三つ目")


def test_instruct_command(tmp_env: Path, db_session: Session) -> None:
    pid = start_goal(db_session, GOAL).project.id
    db_session.commit()
    out = CliRunner().invoke(app, ["指示", "ログ出力を詳しく"])
    assert out.exit_code == 0, out.output
    assert "追加指示 #1" in out.output
    db_session.expire_all()
    titles = [t.title for t in db_session.query(Task).filter(Task.project_id == pid)]
    assert any(t.startswith("社長の追加指示 #1") for t in titles)
    out = CliRunner().invoke(app, ["instruct", "ログ出力を詳しく"])
    assert out.exit_code == 2 and "同じ指示" in out.output


def test_console_directive(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    pid = start_goal(db_session, GOAL).project.id
    db_session.commit()
    answers = iter(["指示 画面の文言をやさしく", "n", "指示", "", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    out = capsys.readouterr().out
    assert "この案件に指示を追加する" in out
    assert "追加指示 #1 を承りました" in out
    assert "取りやめました" in out
    assert len(dv.directives_of(db_session, pid)) == 1
