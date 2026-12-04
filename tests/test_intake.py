"""依頼の受付: 依頼文から分からないことだけを秘書が聞き、答えを補足として依頼に足す."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company import secretary_console as sc
from ai_company.db.models import Project
from ai_company.org import is_external_goal
from ai_company.services import intake


def test_only_unknowns_are_asked() -> None:
    keys = [q.key for q in intake.intake_questions("何か作りたい")]
    assert keys == ["audience", "deliverable", "done_when"]
    long_internal_tool = (
        "社内向けの勤怠集計CLIツールを作る。部署ごとの残業時間を月次で集計し、CSV で出力できること"
    )
    assert intake.intake_questions(long_internal_tool) == []
    keys = [q.key for q in intake.intake_questions("お客様向けの提案資料を作る")]
    assert keys == ["done_when"]


def test_answers_by_number_or_text_and_skip() -> None:
    q = intake.intake_questions("何か作りたい")[0]
    assert intake.resolve_answer(q, "2") == "社外向け（お客様・取引先が使う）"
    assert intake.resolve_answer(q, "  取引先だけ ") == "取引先だけ"
    assert intake.resolve_answer(q, "") is None
    assert intake.resolve_answer(q, "おまかせ") is None
    goal = intake.with_answers("何か作りたい", [(q, "社外向け（お客様・取引先が使う）")])
    assert goal.startswith("何か作りたい\n\n補足（社長の回答）:\n- 利用者: 社外向け")
    # the answer feeds the existing rules (external → 営業・法務 などを招集)
    assert is_external_goal(goal)


def _inputs(*answers: str) -> object:
    it: Iterator[str] = iter(answers)

    def fn(_prompt: str) -> str:
        try:
            return next(it)
        except StopIteration:
            raise EOFError from None

    return fn


def test_console_asks_then_starts_with_the_notes(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    sc.run_console(
        runner="mock",
        input_fn=_inputs(  # type: ignore[arg-type]
            "業務を楽にするものがほしい", "1", "2", "総務が毎月の手順を迷わない", "", "q"
        ),
    )
    out = capsys.readouterr().out
    assert "誰が使うものですか？" in out and "何を作りますか？" in out
    assert "- 利用者: 社内向け（社員が使う）" in out
    project = db_session.scalars(select(Project)).one()
    assert project.name == "業務を楽にするものがほしい"  # notes are not in the name
    assert "補足（社長の回答）" in project.goal and "資料・文書" in project.goal
    folder = next((tmp_env / "projects").iterdir())
    assert "補足" not in folder.name


def test_omakase_skips_the_rest(tmp_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    answers = _inputs("何か作りたい", "おまかせ", "n", "終了")
    sc.run_console(runner="mock", input_fn=answers)  # type: ignore[arg-type]
    out = capsys.readouterr().out
    assert "何を作りますか？" not in out
    assert "取りやめました" in out
