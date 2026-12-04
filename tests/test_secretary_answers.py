"""秘書に聞く: 質問は記録から答え、依頼と取り違えて Worker を起動しない."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.db.models import Project
from ai_company.services.secretary import start_goal
from ai_company.services.secretary_answers import answer, looks_like_question
from tests.conftest import run_until_released


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("いま何が止まってる？", True),
        ("あとどれくらいかかる?", True),
        ("誰がやってるの", True),
        ("進捗はどうですか", True),
        ("社内向けの勤怠集計CLIツールを作る", False),
        ("どうにかして勤怠を楽にするツールを作って", False),
        ("研修資料をお願い", False),
        ("全5回の研修資料を作ってください", False),
    ],
)
def test_question_or_request(text: str, question: bool) -> None:
    assert looks_like_question(text) is question


def test_answers_from_records(db_session: Session, tmp_env: Path) -> None:
    assert "まだ案件がありません" in answer(db_session, "何が止まってる？")
    pid = start_goal(db_session, "社内向けの勤怠集計CLIツールを作る").project.id
    stuck = answer(db_session, "何が止まってる？")
    assert "社長への確認事項 #1" in stuck  # kickoff questions hold the release
    assert "残りの作業は" in answer(db_session, "あとどれくらい？")
    assert "組織: 固定の型" in answer(db_session, "誰がやってる？")
    assert "この案件の Worker 起動は 0 回" in answer(db_session, "回数は？")
    run_until_released(db_session, pid, max_cycles=300, runner="mock")
    assert "完了しています" in answer(db_session, "あとどれくらい？")
    made = answer(db_session, "何ができた？", project_id=pid)
    assert "完了報告書" in made
    assert "差し戻しは" in answer(db_session, "差し戻しは？", project_id=pid)
    fallback = answer(db_session, "調子は？", project_id=pid)
    assert "【秘書レポート】" in fallback and "要点だけお答えします" in fallback


def test_bare_question_on_the_command_line_starts_nothing(
    tmp_env: Path, db_session: Session
) -> None:
    out = CliRunner().invoke(app, ["いま何が止まってる？"])
    assert out.exit_code == 0, out.output
    assert "まだ案件がありません" in out.output
    assert db_session.scalar(select(func.count()).select_from(Project)) == 0
    out = CliRunner().invoke(app, ["聞く", "誰がやってる？"])
    assert out.exit_code == 0


def test_console_answers_questions_and_takes_explicit_requests(
    tmp_env: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    started: list[str] = []
    monkeypatch.setattr(sc, "run_request", lambda goal, runner: started.append(goal))
    answers = iter(
        ["いま何が止まってる？", "依頼 勤怠を集計するツールを作る？", "", "", "", "終了"]
    )
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    out = capsys.readouterr().out
    assert "秘書: まだ案件がありません" in out
    assert "「依頼 ○○を作って」" in out
    assert started == ["勤怠を集計するツールを作る？"]


# --- 0.3.21: 納期・検収・追加指示・会社全体の質問 -------------------------------------

GOAL = "社内向けの勤怠集計CLIツールを作る"


def test_deadline_acceptance_and_directive_questions(
    db_session: Session, tmp_env: Path
) -> None:
    from ai_company.services.acceptance import accept_project
    from ai_company.services.deadlines import set_deadline
    from ai_company.services.directives import add_directive

    pid = start_goal(db_session, GOAL).project.id
    assert "納期は決まっていません" in answer(db_session, "納期は？")
    set_deadline(db_session, pid, "3日後")
    assert "あと 3 日" in answer(db_session, "納期に間に合う？")
    assert "まだリリース候補になっていません" in answer(db_session, "検収は？")
    assert "追加指示はまだありません" in answer(db_session, "追加指示は？")
    add_directive(db_session, pid, "CSV 出力も")
    text = answer(db_session, "追加指示は？")
    assert "追加指示は 1 件" in text and "CSV 出力も（対応中）" in text

    run_until_released(db_session, pid, max_cycles=300, runner="mock")
    assert "検収待ち" in answer(db_session, "検収は？", project_id=pid)
    accept_project(db_session, pid)
    assert "検収済み" in answer(db_session, "検収は？", project_id=pid)


def test_company_questions_need_no_project(db_session: Session, tmp_env: Path) -> None:
    from ai_company.services.house_rules import add_rule
    from ai_company.services.priorities import set_priority

    assert "会社の決まりはまだありません" in answer(db_session, "決まりは？")
    assert "進行中の案件はありません" in answer(db_session, "どれから進める？")
    assert "会社の業績" in answer(db_session, "業績は？")
    add_rule(db_session, "コードは Python で書く")
    assert "#1 コードは Python で書く" in answer(db_session, "会社のルールは？")
    a = start_goal(db_session, GOAL).project.id
    start_goal(db_session, "社内向けの備品管理CLIツールを作る")
    set_priority(db_session, a, "後回し")
    text = answer(db_session, "どれから進める？")
    assert text.index("備品管理") < text.index("勤怠集計")
    assert "（後回し）" in text


def test_console_question_mark_is_a_question(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    start_goal(db_session, GOAL)
    db_session.commit()
    answers = iter(["指示は？", "納期は？", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    out = capsys.readouterr().out
    assert "追加指示はまだありません" in out
    assert "納期は決まっていません" in out
    assert "指示をどうぞ" not in out
