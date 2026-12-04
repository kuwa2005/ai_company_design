"""案件の優先度（至急・通常・後回し）."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.services import briefing as br
from ai_company.services import priorities as pr
from ai_company.services.secretary import start_goal
from tests.conftest import stagger_created

GOALS = (
    "社内向けの勤怠集計CLIツールを作る",
    "社内向けの備品管理CLIツールを作る",
    "社内向けの会議室予約CLIツールを作る",
)


def _three(session: Session) -> list[str]:
    pids = [start_goal(session, g).project.id for g in GOALS]
    session.commit()
    stagger_created(session, pids)
    return pids


def test_parse_and_set(db_session: Session, tmp_env: Path) -> None:
    assert pr.parse_level("至急") == pr.URGENT
    assert pr.parse_level("3") == pr.LATER
    assert pr.parse_level("あとで考える") is None
    pid = start_goal(db_session, GOALS[0]).project.id
    assert pr.priority_of(db_session, pid) == pr.NORMAL
    pr.set_priority(db_session, pid, "後回し")
    pr.set_priority(db_session, pid, "urgent")
    assert pr.priority_of(db_session, pid) == pr.URGENT
    with pytest.raises(ValueError):
        pr.set_priority(db_session, pid, "そこそこ")


def test_priority_orders_resume_batch_and_briefing(
    db_session: Session, tmp_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b, c = _three(db_session)
    assert sc.latest_active_project() == c  # 同じ優先度なら新しい案件
    pr.set_priority(db_session, a, "至急")
    pr.set_priority(db_session, c, "後回し")
    db_session.commit()
    assert sc.latest_active_project() == a

    order: list[str] = []
    monkeypatch.setattr(
        sc, "run_resume", lambda pid, **_kw: order.append(pid) or "awaiting_decision"
    )
    sc.run_all_active(lambda _l: None)
    assert order == [a, b, c]

    active = br.build_briefing(db_session).active
    assert active[0].startswith("【至急】社内向けの勤怠集計")
    assert active[2].startswith("【後回し】社内向けの会議室予約")


def test_priority_command(tmp_env: Path, db_session: Session) -> None:
    a, _b, _c = _three(db_session)
    out = CliRunner().invoke(app, ["優先", "至急", "--project", a])
    assert out.exit_code == 0, out.output
    assert "至急にしました" in out.output
    out = CliRunner().invoke(app, ["priority", "maybe", "--project", a])
    assert out.exit_code == 2
    db_session.expire_all()
    assert pr.priority_of(db_session, a) == pr.URGENT


def test_console_priority(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    a, _b, _c = _three(db_session)
    # 一覧は新しい順: 1) 会議室予約 2) 備品管理 3) 勤怠集計
    answers = iter(["優先", "3", "1", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    out = capsys.readouterr().out
    assert "その他（" in out
    assert "「社内向けの勤怠集計CLIツールを作る」を至急にしました" in out
    # 至急にした案件が既定の案件になる
    assert "案件「社内向けの勤怠集計CLIツールを作る」は進行中です（作業中、至急" in out
    db_session.expire_all()
    assert pr.priority_of(db_session, a) == pr.URGENT
