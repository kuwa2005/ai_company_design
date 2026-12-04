"""進行中の全案件を順に進める（続き --all / 対話の「全部進めて」）."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.db.models import Project
from ai_company.enums import ProjectStatus
from ai_company.services.secretary import start_goal
from tests.conftest import answer_meeting_questions, stagger_created

GOALS = ("社内向けの勤怠集計CLIツールを作る", "社内向けの備品管理CLIツールを作る")


def _two_projects(session: Session) -> list[str]:
    pids = []
    for goal in GOALS:
        pid = start_goal(session, goal).project.id
        answer_meeting_questions(session, pid)
        pids.append(pid)
    session.commit()
    stagger_created(session, pids)
    return pids


def test_run_all_active_runs_each_oldest_first(
    db_session: Session, tmp_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pids = _two_projects(db_session)
    said: list[str] = []
    results = sc.run_all_active(said.append, runner="mock")
    assert [r[0] for r in results] == pids
    assert said[0].startswith("秘書: 「社内向けの勤怠集計")
    db_session.expire_all()
    for pid in pids:
        project = db_session.get(Project, pid)
        assert project is not None and project.status == ProjectStatus.DONE
    assert all("リリース候補" in text for _p, _n, text in results)
    lines = sc.batch_summary_lines(results)
    assert lines[0] == "秘書: 進行中の 2 件を進めました。"


def test_budget_wait_stops_the_batch(
    db_session: Session, tmp_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pids = _two_projects(db_session)
    calls: list[str] = []

    def fake_resume(pid: str, **_kw: object) -> str:
        calls.append(pid)
        return "budget_wait"

    monkeypatch.setattr(sc, "run_resume", fake_resume)
    results = sc.run_all_active(lambda _l: None)
    assert calls == pids[:1]
    assert "時間枠の上限" in results[0][2]
    assert results[1][2].startswith("今回は進めませんでした")


def test_resume_all_command_and_console(
    tmp_env: Path,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = CliRunner().invoke(app, ["続き", "--all"])
    assert "進行中の案件はありません" in out.output
    pids = _two_projects(db_session)
    monkeypatch.setattr(sc, "run_resume", lambda pid, **_kw: "awaiting_decision")
    out = CliRunner().invoke(app, ["resume", "--all"])
    assert out.exit_code == 0, out.output
    assert "進行中の 2 件を進めました" in out.output
    assert "社長の確認事項を待っています" in out.output

    answers = iter(["全部進めて", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    text = capsys.readouterr().out
    assert "進行中の全案件を順に進める（2 件）" in text
    assert "進行中の 2 件を進めました" in text
    assert len(pids) == 2


def test_resume_defaults_to_cursor_even_after_a_mock_run(
    db_session: Session, tmp_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A project once run with the mock must still continue on Cursor (0.3.30)."""
    from ai_company.services.autonomous import run_autonomous

    pid = start_goal(db_session, GOALS[0]).project.id
    answer_meeting_questions(db_session, pid)
    run_autonomous(db_session, project_id=pid, max_cycles=3, runner="mock")
    db_session.commit()
    seen: list[str] = []

    def fake_continue(**kw: object) -> str:
        seen.append(str(kw["runner"]))
        return "max_cycles"

    import ai_company.cli as cli_mod

    monkeypatch.setattr(cli_mod, "scheduler_continue", fake_continue)
    sc.run_resume(pid)
    sc.run_all_active(lambda _l: None)
    CliRunner().invoke(app, ["続き", "--project", pid])
    answers = iter(["続き", "終了"])
    sc.run_console(input_fn=lambda _p: next(answers))  # console default runner
    assert seen and set(seen) == {"cursor"}, seen
    CliRunner().invoke(app, ["続き", "--project", pid, "--runner", "mock"])
    assert seen[-1] == "mock"
