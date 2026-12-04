"""案件の棚卸し（長く動いていない案件を続けるか閉じるか）."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.db.models import AuditEvent, Project, Task
from ai_company.enums import ProjectStatus, TaskStatus
from ai_company.services import briefing as br
from ai_company.services import stocktake as stk
from ai_company.services.completion_report import report_path
from ai_company.services.secretary import start_goal

GOAL = "社内向けの勤怠集計CLIツールを作る"


def _age(session: Session, pid: str, days: int) -> None:
    past = stk._now() - timedelta(days=days)
    session.execute(update(Task).where(Task.project_id == pid).values(updated_at=past))
    session.execute(update(Project).where(Project.id == pid).values(created_at=past))
    session.commit()
    session.expire_all()


def test_fresh_project_is_not_stale(db_session: Session, tmp_env: Path) -> None:
    start_goal(db_session, GOAL)
    assert stk.stale_projects(db_session) == []


def test_idle_project_is_listed_and_asked(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, GOAL).project.id
    _age(db_session, pid, 10)
    stale = stk.stale_projects(db_session)
    assert [(p.id, d) for p, d in stale] == [(pid, 10)]
    asks = br.build_briefing(db_session).asks
    assert any("10 日動いていません" in a and "閉じる" in a for a in asks), asks


def test_close_project_keeps_records(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, GOAL).project.id
    stk.close_project(db_session, pid, reason="優先度が下がった")
    db_session.commit()
    project = db_session.get(Project, pid)
    assert project is not None and project.status == ProjectStatus.CANCELLED
    open_tasks = db_session.scalars(
        select(Task).where(Task.project_id == pid, Task.status.in_(stk._OPEN))
    ).all()
    assert open_tasks == []
    assert db_session.scalars(select(Task).where(Task.project_id == pid)).first() is not None
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "project_closed")
    ).one()
    assert audit.target_id == pid
    report = report_path(pid)
    assert report is not None and report.exists()
    assert "中止" in report.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        stk.close_project(db_session, pid)
    assert stk.stale_projects(db_session) == []


def test_stale_days_zero_disables(db_session: Session, tmp_env: Path) -> None:
    from ai_company.config import load_config

    pid = start_goal(db_session, GOAL).project.id
    _age(db_session, pid, 30)
    cfg = load_config()
    cfg.settings.projects.stale_days = 0
    assert stk.stale_projects(db_session, config=cfg) == []


def test_close_command(tmp_env: Path, db_session: Session) -> None:
    pid = start_goal(db_session, GOAL).project.id
    db_session.commit()
    out = CliRunner().invoke(app, ["閉じる", "--project", pid], input="n\n")
    assert "取りやめました" in out.output
    out = CliRunner().invoke(app, ["close", "--project", pid, "--yes"])
    assert out.exit_code == 0, out.output
    assert "閉じました" in out.output
    db_session.expire_all()
    project = db_session.get(Project, pid)
    assert project is not None and project.status == ProjectStatus.CANCELLED


def test_console_stocktake(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    pid = start_goal(db_session, GOAL).project.id
    db_session.commit()
    _age(db_session, pid, 9)
    answers = iter(["閉じる", "1", "閉じる", "2", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    out = capsys.readouterr().out
    assert "長く動いていない案件を整理する（1 件）" in out
    assert "そのままにします" in out
    assert "を閉じました" in out
    db_session.expire_all()
    project = db_session.get(Project, pid)
    assert project is not None and project.status == ProjectStatus.CANCELLED
    assert TaskStatus.CANCELLED  # enum exists
