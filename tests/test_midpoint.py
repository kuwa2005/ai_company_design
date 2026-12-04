"""中間報告（作業の半分で社長に途中の成果物を見てもらう）."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.db.models import Project, Task
from ai_company.enums import ProjectStatus, TaskKind, TaskStatus
from ai_company.services import midpoint as mp
from ai_company.services.autonomous import run_autonomous
from ai_company.services.decisions import president_decisions
from ai_company.services.meeting_questions import (
    numbered_meeting_questions,
    resolve_meeting_question,
)
from ai_company.services.secretary import start_goal
from tests.conftest import answer_meeting_questions

GOAL = "社内向けの勤怠集計CLIツールを作る"


def _work(session: Session, pid: str) -> list[Task]:
    return list(
        session.scalars(
            select(Task).where(Task.project_id == pid, Task.kind == TaskKind.IMPLEMENTATION)
        ).all()
    )


def test_off_by_default(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, GOAL).project.id
    assert not mp.midpoint_enabled(db_session, pid)
    answer_meeting_questions(db_session, pid)
    auto = run_autonomous(db_session, project_id=pid, max_cycles=300, runner="mock")
    assert auto.release_candidate_id is not None
    assert mp.midpoint_questions(db_session, pid) == []


def test_pauses_at_half_and_resumes_after_the_answer(
    db_session: Session, tmp_env: Path
) -> None:
    pid = start_goal(db_session, GOAL).project.id
    mp.set_midpoint(db_session, pid, True)
    answer_meeting_questions(db_session, pid)
    auto = run_autonomous(db_session, project_id=pid, max_cycles=300, runner="mock")
    assert auto.stopped_reason == "awaiting_decision"
    work = _work(db_session, pid)
    done = sum(1 for t in work if t.status == TaskStatus.DONE)
    assert len(work) >= mp.MIN_WORK and done * 2 >= len(work) and done < len(work)
    questions = numbered_meeting_questions(db_session, pid)
    assert len(questions) == 1 and questions[0][1].startswith("中間報告（社長）: 作業 ")

    # 回答があるまでは何度進めても新しい作業を始めない
    again = run_autonomous(db_session, project_id=pid, max_cycles=20, runner="mock")
    assert again.stopped_reason == "awaiting_decision" and again.started_total == 0

    resolve_meeting_question(
        db_session, project_id=pid, number=questions[0][0], answer="見出しを大きく"
    )
    assert any(d.answer == "見出しを大きく" for d in president_decisions(db_session, pid))
    final = run_autonomous(db_session, project_id=pid, max_cycles=300, runner="mock")
    assert final.release_candidate_id is not None
    project = db_session.get(Project, pid)
    assert project is not None and project.status == ProjectStatus.DONE
    assert len(mp.midpoint_questions(db_session, pid)) == 1  # 1 回だけ


def test_command_and_console(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    pid = start_goal(db_session, GOAL).project.id
    db_session.commit()
    out = CliRunner().invoke(app, ["中間報告", "あり"])
    assert out.exit_code == 0, out.output
    db_session.expire_all()
    assert mp.midpoint_enabled(db_session, pid)
    out = CliRunner().invoke(app, ["midpoint", "maybe"])
    assert out.exit_code == 2
    answers = iter(["中間報告", "", "終了"])  # あり → なし に切り替え
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    text = capsys.readouterr().out
    assert "中間報告はいま「あり」です" in text and "中間報告を「なし」にしました" in text
    db_session.expire_all()
    assert not mp.midpoint_enabled(db_session, pid)
