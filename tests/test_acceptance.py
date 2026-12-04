"""検収（社長がリリース候補を受け取る／手直しを指示する）."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.services import acceptance as acc
from ai_company.services import briefing as br
from ai_company.services.completion_report import report_path
from ai_company.services.directives import add_directive
from ai_company.services.secretary import start_goal
from tests.conftest import run_until_released

GOAL = "社内向けの勤怠集計CLIツールを作る"


def _released(session: Session) -> str:
    pid = start_goal(session, GOAL).project.id
    auto = run_until_released(session, pid, max_cycles=300, runner="mock")
    assert auto.release_candidate_id is not None
    session.commit()
    return pid


def _report(pid: str) -> str:
    path = report_path(pid)
    assert path is not None
    return path.read_text(encoding="utf-8")


def test_accept_records_and_updates_report(db_session: Session, tmp_env: Path) -> None:
    pid = _released(db_session)
    assert [p.id for p in acc.awaiting_acceptance(db_session)] == [pid]
    assert "検収**をお待ちしています" in _report(pid)
    assert any("リリース候補です" in a for a in br.build_briefing(db_session).asks)

    acc.accept_project(db_session, pid, note="よくできました")
    assert acc.accepted_at(db_session, pid) is not None
    assert acc.awaiting_acceptance(db_session) == []
    text = _report(pid)
    assert "**検収**しました（よくできました）" in text
    assert not any("リリース候補です" in a for a in br.build_briefing(db_session).asks)
    with pytest.raises(ValueError, match="検収済み"):
        acc.accept_project(db_session, pid)


def test_directive_after_acceptance_needs_new_acceptance(
    db_session: Session, tmp_env: Path
) -> None:
    pid = _released(db_session)
    acc.accept_project(db_session, pid)
    add_directive(db_session, pid, "部署別の小計も出して")
    assert acc.accepted_at(db_session, pid) is None
    with pytest.raises(ValueError, match="リリース候補"):
        acc.accept_project(db_session, pid)
    db_session.commit()
    run_until_released(db_session, pid, max_cycles=300, runner="mock")
    assert [p.id for p in acc.awaiting_acceptance(db_session)] == [pid]


def test_accept_command(tmp_env: Path, db_session: Session) -> None:
    out = CliRunner().invoke(app, ["検収"])
    assert "検収を待っている案件はありません" in out.output
    pid = _released(db_session)
    out = CliRunner().invoke(app, ["accept", "--note", "受け取ります"])
    assert out.exit_code == 0, out.output
    assert "検収しました" in out.output
    db_session.expire_all()
    assert acc.accepted_at(db_session, pid) is not None


def test_console_accept(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    pid = _released(db_session)
    answers = iter(["検収", "3", "検収", "1", "", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    out = capsys.readouterr().out
    assert "社長の検収待ち" in out
    assert "成果物を検収する" in out
    assert "あとでお聞きします" in out
    assert "検収を記録しました" in out
    db_session.expire_all()
    assert acc.accepted_at(db_session, pid) is not None


def test_console_accept_can_send_back(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    pid = _released(db_session)
    answers = iter(["検収", "2", "見出しを太字に", "n", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    out = capsys.readouterr().out
    assert "追加指示 #1 を承りました" in out
    db_session.expire_all()
    assert acc.accepted_at(db_session, pid) is None
    assert acc.awaiting_acceptance(db_session) == []  # back in progress
