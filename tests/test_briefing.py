"""秘書の報告（全案件の日報）: 前回からの動き・社長にお願いしたいこと・進行中の案件."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.services import briefing as br
from ai_company.services.secretary import start_goal
from tests.conftest import answer_meeting_questions, run_until_released

GOAL = "社内向けの勤怠集計CLIツールを作る"


def test_first_report_lists_everything(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, GOAL).project.id
    b = br.build_briefing(db_session, since=None)
    text = "\n".join(b.lines())
    assert "これまでの動き:" in text
    assert "新しい依頼「社内向けの勤怠集計CLIツールを作る」を受け付けました" in text
    assert "進行中の案件（1 件）:" in text
    questions = [a for a in b.asks if "確認事項 #1" in a]
    assert questions, b.asks  # the kickoff meeting asks the president
    answer_meeting_questions(db_session, pid)
    assert not [a for a in br.build_briefing(db_session).asks if "確認事項" in a]


def test_news_since_last_report_only(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, GOAL).project.id
    br.record_briefed(db_session)
    since = br.last_briefed_at(db_session)
    assert since is not None
    assert br.build_briefing(db_session, since=since).news == []

    auto = run_until_released(db_session, pid, max_cycles=300, runner="mock")
    assert auto.release_candidate_id is not None
    news = br.build_briefing(db_session, since=since).news
    assert any("リリース候補になりました" in n for n in news)
    assert not any("新しい依頼" in n for n in news)


def test_report_command_prints_and_saves(tmp_env: Path) -> None:
    out = CliRunner().invoke(app, ["start", GOAL])
    assert out.exit_code == 0, out.output
    out = CliRunner().invoke(app, ["報告"])
    assert out.exit_code == 0, out.output
    assert "社長にお願いしたいこと:" in out.output
    reports = list((tmp_env / "data" / "reports").glob("*.md"))
    assert len(reports) == 1 and "秘書の報告" in reports[0].read_text(encoding="utf-8")
    # second report: nothing new since the first
    out = CliRunner().invoke(app, ["report"])
    assert "特にありません" in out.output


def test_console_reports_once_then_only_on_news(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    start_goal(db_session, GOAL)
    db_session.commit()
    sc.run_console(runner="mock", input_fn=lambda _p: "終了")
    first = capsys.readouterr().out
    assert "秘書: ご報告です。" in first and "新しい依頼" in first
    sc.run_console(runner="mock", input_fn=lambda _p: "終了")
    second = capsys.readouterr().out
    assert "ご報告です" not in second  # nothing happened in between
    answers = iter(["報告", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    third = capsys.readouterr().out
    assert "報告" in third.split("その他（", 1)[1].split("）", 1)[0] and "ご報告です" in third


def test_no_projects_no_report(tmp_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sc.run_console(runner="mock", input_fn=lambda _p: "終了")
    assert "ご報告です" not in capsys.readouterr().out


def test_events_in_the_same_second_are_not_lost(db_session: Session, tmp_env: Path) -> None:
    br.record_briefed(db_session)
    since = br.last_briefed_at(db_session)
    start_goal(db_session, "直後に受け付けた依頼")  # same second as the report
    news = br.build_briefing(db_session, since=since).news
    assert any("直後に受け付けた依頼" in n for n in news)
