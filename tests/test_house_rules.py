"""会社の決まり（全案件共通の社長の方針）."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.db.models import Task
from ai_company.services import house_rules as hr
from ai_company.services.prompt_builder import build_task_prompt
from ai_company.services.secretary import start_goal


def test_add_remove_and_numbers(db_session: Session, tmp_env: Path) -> None:
    a = hr.add_rule(db_session, "コードは Python で書く")
    b = hr.add_rule(db_session, "社外向けの資料は敬体（です・ます）で書く")
    assert (a.number, b.number) == (1, 2)
    with pytest.raises(ValueError, match="同じ決まり"):
        hr.add_rule(db_session, "コードは Python で書く")
    with pytest.raises(ValueError, match="文字まで"):
        hr.add_rule(db_session, "あ" * (hr.MAX_CHARS + 1))
    hr.remove_rule(db_session, 1)
    c = hr.add_rule(db_session, "README を必ず付ける")
    assert c.number == 3  # 通し番号は振り直さない
    assert [r.number for r in hr.house_rules(db_session)] == [2, 3]
    with pytest.raises(ValueError, match="#1"):
        hr.remove_rule(db_session, 1)


def test_rules_reach_every_worker_prompt(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, "社内向けの勤怠集計CLIツールを作る").project.id
    task = db_session.scalars(select(Task).where(Task.project_id == pid)).first()
    assert task is not None
    assert "Company Rules" not in build_task_prompt(task, session=db_session)
    hr.add_rule(db_session, "コードは Python で書く")
    prompt = build_task_prompt(task, session=db_session)
    assert "Company Rules (会社の決まり" in prompt
    assert "[rule:1] コードは Python で書く" in prompt
    assert "does not grant permissions" in prompt


def test_rules_command(tmp_env: Path) -> None:
    out = CliRunner().invoke(app, ["決まり"])
    assert "会社の決まりはまだありません" in out.output
    out = CliRunner().invoke(app, ["rules", "--add", "テストを必ず書く"])
    assert out.exit_code == 0, out.output
    assert "#1 テストを必ず書く" in out.output
    out = CliRunner().invoke(app, ["rules", "--remove", "1"])
    assert "決まり #1 を外しました" in out.output
    out = CliRunner().invoke(app, ["rules", "--remove", "1"])
    assert out.exit_code == 2


def test_console_rules(tmp_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    answers = iter(["決まり", "1", "図は SVG で", "決まり", "2", "1", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    out = capsys.readouterr().out
    assert "会社の決まりを見る・決める" in out
    assert "決まり #1 を追加しました" in out
    assert "#1 図は SVG で" in out
    assert "決まり #1 を外しました" in out
