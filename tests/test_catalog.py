"""成果物の台帳."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.services.acceptance import accept_project
from ai_company.services.catalog import catalog_lines, search_catalog
from ai_company.services.secretary import start_goal
from ai_company.services.secretary_answers import answer
from ai_company.services.stocktake import close_project
from tests.conftest import run_until_released, stagger_created


def _company(session: Session) -> tuple[str, str, str]:
    a = start_goal(session, "社内向けの勤怠集計CLIツールを作る").project.id
    b = start_goal(session, "社内向けの備品管理CLIツールを作る").project.id
    c = start_goal(session, "新人研修の資料を作る").project.id
    session.commit()
    stagger_created(session, [a, b, c])
    run_until_released(session, a, max_cycles=300, runner="mock")
    accept_project(session, a, rating=5)
    close_project(session, c)
    session.commit()
    return a, b, c


def test_catalog_lists_newest_first_with_state(db_session: Session, tmp_env: Path) -> None:
    a, b, c = _company(db_session)
    entries = search_catalog(db_session)
    assert [e.project_id for e in entries] == [c, b, a]
    by_id = {e.project_id: e for e in entries}
    assert by_id[a].state == "検収済み" and by_id[a].rating == 5
    assert by_id[b].state == "進行中"
    assert by_id[c].state == "中止"
    assert by_id[a].folder is not None and by_id[a].folder.exists()
    text = "\n".join(catalog_lines(db_session))
    assert "「社内向けの勤怠集計CLIツールを作る」（検収済み・評価 5/5" in text


def test_keyword_and_fuzzy_search(db_session: Session, tmp_env: Path) -> None:
    a, b, _c = _company(db_session)
    assert [e.project_id for e in search_catalog(db_session, "備品")] == [b]
    assert [e.project_id for e in search_catalog(db_session, "勤怠 CLI")] == [a]
    fuzzy = search_catalog(db_session, "勤怠集計のツール")
    assert fuzzy and fuzzy[0].project_id == a
    assert "見つかりませんでした" in catalog_lines(db_session, "宇宙船")[0]


def test_answer_where_is_it(db_session: Session, tmp_env: Path) -> None:
    a, _b, _c = _company(db_session)
    text = answer(db_session, "前に作った勤怠のツールどこ？")
    assert text.startswith("これに当たりそうです。")
    assert "勤怠集計" in text.splitlines()[1]
    # 「どこで止まってる？」は台帳ではなく止まっている理由
    assert "これに当たりそう" not in answer(db_session, "どこで止まってる？")


def test_command_and_console(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    _company(db_session)
    out = CliRunner().invoke(app, ["台帳", "備品"])
    assert out.exit_code == 0, out.output
    assert "備品管理" in out.output and "勤怠" not in out.output
    answers = iter(["台帳", "勤怠", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    text = capsys.readouterr().out
    assert "秘書: 成果物の台帳です。" in text
    assert "勤怠集計" in text.split("成果物の台帳です。", 1)[1]
