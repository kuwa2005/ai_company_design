"""案件の経緯（これまで）."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.db.models import Project, Task
from ai_company.services.acceptance import accept_project
from ai_company.services.deadlines import set_deadline
from ai_company.services.directives import add_directive
from ai_company.services.secretary import start_goal
from ai_company.services.secretary_answers import answer
from ai_company.services.stocktake import _now
from ai_company.services.timeline import timeline_lines
from tests.conftest import run_until_released

GOAL = "社内向けの勤怠集計CLIツールを作る"


def test_timeline_tells_the_story(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, GOAL).project.id
    set_deadline(db_session, pid, "3日後")
    run_until_released(db_session, pid, max_cycles=300, runner="mock")
    accept_project(db_session, pid, rating=4)
    add_directive(db_session, pid, "CSV 出力も")
    text = "\n".join(timeline_lines(db_session, pid, limit=50))
    order = [
        "依頼を受け付けました",
        "納期を ",
        "リリース候補になりました",
        "社長が検収しました（評価 4/5）",
        "社長の追加指示 #1: CSV 出力も",
        "進行中に戻しました",
    ]
    positions = [text.index(x) for x in order]
    assert positions == sorted(positions), text
    assert "確認事項に回答" in text  # run_until_released が回答する
    assert "仕上げの点検「" in text


def test_limit_hides_older_lines(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, GOAL).project.id
    for i in range(5):
        set_deadline(db_session, pid, f"{i + 1}日後")
    lines = timeline_lines(db_session, pid, limit=3)
    assert lines[0].startswith("（それより前の ") and len(lines) == 4


def test_command_answer_and_console(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    pid = start_goal(db_session, GOAL).project.id
    db_session.commit()
    out = CliRunner().invoke(app, ["経緯"])
    assert out.exit_code == 0, out.output
    assert "依頼を受け付けました" in out.output
    assert "これまでの経緯です" in answer(db_session, "これまで何があった？")

    answers = iter(["経緯", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    assert "の経緯です。" in capsys.readouterr().out

    # しばらく間が空いた案件に戻ると、続きの前に直近の経緯を添える
    past = _now() - timedelta(days=2)
    db_session.execute(update(Task).where(Task.project_id == pid).values(updated_at=past))
    db_session.execute(update(Project).where(Project.id == pid).values(created_at=past))
    db_session.commit()
    ran: list[str] = []
    import ai_company.secretary_console as mod

    original = mod.run_resume
    mod.run_resume = lambda p, **_kw: ran.append(p) or ""  # type: ignore[assignment]
    try:
        answers = iter(["続き", "終了"])
        sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    finally:
        mod.run_resume = original
    out = capsys.readouterr().out
    assert "しばらく間が空いたので、直近の経緯です。" in out
    assert ran == [pid]
