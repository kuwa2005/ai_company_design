"""前例（似た確認事項への過去の回答を参考に出し、「同じ」で使う）."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.services import briefing as br
from ai_company.services.meeting_questions import (
    numbered_meeting_questions,
    resolve_meeting_question,
    resolved_meeting_questions,
)
from ai_company.services.precedents import find_precedent, is_same
from ai_company.services.secretary import start_goal
from tests.conftest import stagger_created

GOAL = "社内向けの勤怠集計CLIツールを作る"
GOAL2 = "社内向けの勤怠集計Webアプリを作る"


def _answered_first(session: Session) -> tuple[str, str]:
    a = start_goal(session, GOAL).project.id
    q = numbered_meeting_questions(session, a)
    assert q, "the kickoff meeting asks the president something"
    resolve_meeting_question(session, project_id=a, number=q[0][0], answer="前例の回答です")
    b = start_goal(session, GOAL2).project.id
    session.commit()
    stagger_created(session, [a, b])
    return a, b


def test_precedent_is_found_for_a_similar_question(db_session: Session, tmp_env: Path) -> None:
    a, b = _answered_first(db_session)
    question = numbered_meeting_questions(db_session, b)[0][1]
    found = find_precedent(db_session, b, question)
    assert found is not None and found.project_id == a and found.answer == "前例の回答です"
    assert "前例:" in found.line() and "「同じ」" in found.line()
    assert find_precedent(db_session, a, question) is None  # 自分の案件は前例にしない
    assert find_precedent(db_session, b, "中間報告（社長）: 作業 2/4 件") is None
    assert is_same("同じ") and is_same(" 前例 ") and not is_same("同じではない")
    asks = br.build_briefing(db_session).asks
    assert any("前例あり" in x for x in asks), asks


def test_answer_same_uses_the_precedent(tmp_env: Path, db_session: Session) -> None:
    _a, b = _answered_first(db_session)
    number = numbered_meeting_questions(db_session, b)[0][0]
    out = CliRunner().invoke(app, ["回答", str(number), "同じ", "--project", b])
    assert out.exit_code == 0, out.output
    assert "前例どおり「前例の回答です」で回答します" in out.output
    db_session.expire_all()
    assert "前例の回答です" in resolved_meeting_questions(db_session, b).values()


def test_console_shows_the_precedent(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    _a, b = _answered_first(db_session)
    n_open = len(numbered_meeting_questions(db_session, b))
    pick = [] if n_open == 1 else [str(numbered_meeting_questions(db_session, b)[0][0])]
    answers = iter(["回答", *pick, "同じ", "n", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    out = capsys.readouterr().out
    flat = "".join(out.split())
    assert "秘書:前例:「社内向けの勤怠集計CLIツールを作る」の案件では「前例の回答です」" in flat
    assert "前例どおり「前例の回答です」で回答します" in flat
    db_session.expire_all()
    assert "前例の回答です" in resolved_meeting_questions(db_session, b).values()
