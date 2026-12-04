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
    answers = iter(["検収", "3", "検収", "1", "2", "画面がわかりにくい", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    out = capsys.readouterr().out
    assert "社長の検収待ち" in out
    assert "成果物を検収する" in out
    assert "あとでお聞きします" in out
    assert "検収を記録しました" in out
    assert "次に似た依頼を受けるときの組織設計に生かします" in out
    db_session.expire_all()
    assert acc.accepted_at(db_session, pid) is not None
    assert acc.accepted_rating(db_session, pid) == 2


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


def test_rating_feeds_history_report_and_performance(
    db_session: Session, tmp_env: Path
) -> None:
    from sqlalchemy import select

    from ai_company.db.models import OrgHistory
    from ai_company.services.org_learning import history_hint_lines
    from ai_company.services.performance import build_performance

    pid = _released(db_session)
    with pytest.raises(ValueError, match="1〜5"):
        acc.accept_project(db_session, pid, rating=6)
    # 解散した組織の実績（動的組織で進めた案件が持つ。ここでは直接作る）
    db_session.add(
        OrgHistory(
            id="OH-test", project_id=pid, goal=GOAL, outcome={"released": True, "lessons": []}
        )
    )
    db_session.flush()
    acc.accept_project(db_session, pid, rating=2, note="集計の単位が違った")
    history = db_session.scalars(select(OrgHistory).where(OrgHistory.project_id == pid)).one()
    outcome = history.outcome or {}
    assert outcome["president_rating"] == 2
    assert outcome["president_comment"] == "集計の単位が違った"
    assert any("社長の評価が低い（2/5）（集計の単位が違った）" in x for x in outcome["lessons"])
    hints = "\n".join(history_hint_lines(db_session, GOAL, 3))
    assert "社長評価 2/5" in hints and "社長の評価が低い" in hints
    assert "（評価 2/5・集計の単位が違った）" in _report(pid)
    text = "\n".join(build_performance(db_session).lines())
    assert "社長の評価: 平均 2.0 / 5（1 件・低評価 1 件）" in text


def test_accept_command_with_rating(tmp_env: Path, db_session: Session) -> None:
    pid = _released(db_session)
    out = CliRunner().invoke(app, ["accept", "--rating", "9"])
    assert out.exit_code == 2 and "1〜5" in out.output
    out = CliRunner().invoke(app, ["accept", "--rating", "5", "--note", "完璧"])
    assert out.exit_code == 0, out.output
    db_session.expire_all()
    assert acc.accepted_rating(db_session, pid) == 5
