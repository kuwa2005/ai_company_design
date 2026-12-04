"""依頼の見積り（始める前に規模と上限との関係を伝える。何も起動しない）."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.db.models import Execution, OrgHistory, Task, Worker
from ai_company.services import estimate as es
from ai_company.services.secretary import start_goal


def test_baseline_by_kind(db_session: Session, tmp_env: Path) -> None:
    assert es.estimate_request(db_session, "社内向けの勤怠Webアプリ").runs == 45
    doc = es.estimate_request(db_session, "全5回の研修資料")
    assert doc.runs == 20 and doc.basis == "資料の目安"
    lines = "\n".join(doc.lines())
    assert "約 20 回" in lines and "所要時間" in lines


def test_similar_history_wins(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, "x").project.id
    for i, runs in enumerate((30, 34)):
        db_session.add(
            OrgHistory(
                id=f"ORGH-{i}", project_id=pid, goal="全5回の研修資料を作る",
                deliverable_type="document", structure={}, outcome={"runs": runs},
            )
        )
    db_session.flush()
    est = es.estimate_request(db_session, "全3回の研修資料を作る")
    assert est.runs == 32 and est.basis == "似た過去の案件 2 件の実績"


def test_minutes_per_run_from_real_runs(db_session: Session, tmp_env: Path) -> None:
    task = start_goal(db_session, "x").tasks[0]
    worker = Worker(id="W-1", role="coding_worker", project_id=task.project_id, task_id=task.id)
    db_session.add(worker)
    db_session.flush()  # no ORM relationship orders the insert before executions
    base = datetime(2026, 12, 1, 9, 0)
    for i in range(6):
        db_session.add(
            Execution(
                id=f"EX-{i}", task_id=task.id, worker_id="W-1", runner_kind="cursor",
                started_at=base, finished_at=base + timedelta(minutes=8),
            )
        )
    db_session.flush()
    assert es._minutes_per_run(db_session) == 8.0


def test_warns_about_caps(tmp_env: Path) -> None:
    est = es.Estimate(runs=90, basis="x", minutes_per_run=5, parallel=3,
                      project_cap=150, hourly_cap=60)
    text = "\n".join(est.lines())
    assert "案件の上限（150 回）" in text and "1 時間の上限（60 回）" in text


def test_command_and_console_start_nothing(
    tmp_env: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = CliRunner().invoke(app, ["見積り", "全5回の研修資料を作る"])
    assert out.exit_code == 0, out.output
    assert "見積り: Worker の起動 約 20 回" in out.output
    assert db_session.scalar(select(func.count()).select_from(Task)) == 0

    answers = iter(["全5回の研修資料を作る。社内の新人向けに、毎回の演習つきで", "", "n", "終了"])
    console = sc.SecretaryConsole(input_fn=lambda _p: next(answers), runner="cursor")
    console.run()
    text = capsys.readouterr().out
    assert "秘書: 見積り: Worker の起動 約 20 回" in text
    assert "取りやめました" in text
