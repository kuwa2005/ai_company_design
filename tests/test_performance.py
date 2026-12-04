"""会社の業績（全案件の横断集計）."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.db.models import Project
from ai_company.services.acceptance import accept_project
from ai_company.services.directives import add_directive
from ai_company.services.performance import build_performance
from ai_company.services.secretary import start_goal
from ai_company.services.stocktake import _now, close_project
from tests.conftest import run_until_released


def _company(session: Session) -> tuple[str, str, str]:
    done = start_goal(session, "社内向けの勤怠集計CLIツールを作る").project.id
    run_until_released(session, done, max_cycles=300, runner="mock")
    accept_project(session, done)
    active = start_goal(session, "社内向けの備品管理CLIツールを作る").project.id
    add_directive(session, active, "棚卸し機能も")
    cancelled = start_goal(session, "社内向けの会議室予約CLIツールを作る").project.id
    close_project(session, cancelled)
    session.commit()
    return done, active, cancelled


def test_performance_counts(db_session: Session, tmp_env: Path) -> None:
    _company(db_session)
    perf = build_performance(db_session)
    assert (perf.received, perf.released, perf.accepted) == (3, 1, 1)
    assert (perf.cancelled, perf.active) == (1, 1)
    assert len(perf.lead_hours) == 1
    assert perf.work_done > 0 and 0 <= perf.first_pass <= perf.work_done
    assert perf.directives == 1
    assert perf.runs > 0
    text = "\n".join(perf.lines())
    assert "会社の業績（直近 30 日に受けた案件）" in text
    assert "受付 3 件（リリース候補 1・検収済み 1・中止 1・進行中 1）" in text
    assert "依頼からリリース候補まで 中央値" in text
    assert "一度で検証を通過" in text
    assert "社長の追加指示 1 件" in text


def test_period_filter(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, "社内向けの勤怠集計CLIツールを作る").project.id
    db_session.execute(
        update(Project).where(Project.id == pid).values(created_at=_now() - timedelta(days=40))
    )
    db_session.commit()
    assert build_performance(db_session, days=30).received == 0
    assert "この期間に受けた案件はありません" in build_performance(db_session).lines()[1]
    assert build_performance(db_session, days=0).received == 1


def test_performance_command_and_console(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    _company(db_session)
    out = CliRunner().invoke(app, ["業績", "--days", "0"])
    assert out.exit_code == 0, out.output
    assert "会社の業績（全期間）" in out.output
    answers = iter(["業績", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    text = capsys.readouterr().out
    assert "業績" in text.split("その他（", 1)[1].split("）", 1)[0]
    assert "秘書: 会社の業績（直近 30 日に受けた案件）です。" in text
