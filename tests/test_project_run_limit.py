"""暴走止め: 案件ごとの Worker 起動回数の上限（第三者評価 2026-12-05 の (3)）.

上限に達したら作業を止め、社長に引き上げを聞く。承認で上限が上がり、止めていた作業が戻る。
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.config import load_config
from ai_company.db.models import Approval, Task
from ai_company.enums import TaskStatus
from ai_company.services import cost_governor as cg
from ai_company.services.approval_flow import (
    ApprovalChoice,
    describe_approval_prompt,
    resolve_approval_choice,
)
from ai_company.services.autonomous import run_autonomous
from ai_company.services.secretary import start_goal
from tests.conftest import answer_meeting_questions, write_budget_override

GOAL = "小さなCLIツールを作る"


def _limit(tmp_env: Path, runs: int, step: int = 0) -> None:
    write_budget_override(
        tmp_env,
        budget={**load_config().budget.budget.model_dump(), "project": {
            "max_worker_runs": runs, "raise_step": step}},
    )


def _pending(session: Session) -> list[Approval]:
    return list(
        session.scalars(
            select(Approval).where(
                Approval.action == cg.RAISE_LIMIT_ACTION, Approval.status == "PENDING"
            )
        ).all()
    )


def test_default_limit_is_well_above_a_normal_project(tmp_env: Path) -> None:
    lim = load_config().budget.budget.project
    assert lim.max_worker_runs >= 100  # mock web app ≈ 41 runs


def test_project_stops_at_the_limit_and_asks_the_president(
    db_session: Session, tmp_env: Path
) -> None:
    _limit(tmp_env, 5, step=4)
    pid = start_goal(db_session, GOAL).project.id
    answer_meeting_questions(db_session, pid)
    auto = run_autonomous(db_session, project_id=pid, max_cycles=60, runner="mock")
    assert auto.stopped_reason == "run_limit", (
        auto.stopped_reason, cg.project_run_count(db_session, pid), _pending(db_session),
        [(t.title, t.status) for t in db_session.scalars(select(Task)).all()])
    assert cg.project_run_count(db_session, pid) == 5
    deferred = db_session.scalars(
        select(Task).where(Task.project_id == pid, Task.status == TaskStatus.DEFERRED_BUDGET)
    ).all()
    assert deferred
    pending = _pending(db_session)
    assert len(pending) == 1, "one question per project, not one per task"
    text = describe_approval_prompt(pending[0])
    assert "暴走止め" in text and "上限を 4 回引き上げて" in text

    # いいえ: stays stopped, nothing cancelled
    resolve_approval_choice(db_session, approval_id=pending[0].id, choice=ApprovalChoice.NO)
    assert all(t.status != TaskStatus.CANCELLED for t in deferred)
    auto = run_autonomous(db_session, project_id=pid, max_cycles=10, runner="mock")
    assert cg.project_run_count(db_session, pid) == 5
    again = _pending(db_session)
    assert len(again) == 1  # asked again on the next try

    # はい: limit + 4, work resumes and stops again at 9
    resolve_approval_choice(db_session, approval_id=again[0].id, choice=ApprovalChoice.YES)
    assert cg.project_run_limit(db_session, pid, load_config()) == 9
    assert not db_session.scalars(
        select(Task).where(Task.project_id == pid, Task.status == TaskStatus.DEFERRED_BUDGET)
    ).all()
    run_autonomous(db_session, project_id=pid, max_cycles=60, runner="mock")
    assert cg.project_run_count(db_session, pid) == 9


def test_limit_is_per_project(db_session: Session, tmp_env: Path) -> None:
    _limit(tmp_env, 3)
    first = start_goal(db_session, GOAL).project.id
    answer_meeting_questions(db_session, first)
    run_autonomous(db_session, project_id=first, max_cycles=30, runner="mock")
    assert cg.project_run_count(db_session, first) == 3
    second = start_goal(db_session, "別の小さなツールを作る").project.id
    task = db_session.scalars(
        select(Task).where(Task.project_id == second, Task.status == TaskStatus.READY)
    ).first()
    assert task is not None
    verdict = cg.evaluate(db_session, task=task)
    assert not verdict.reason.startswith(cg.PROJECT_RUN_LIMIT_REASON)


def test_zero_disables_the_limit(db_session: Session, tmp_env: Path) -> None:
    _limit(tmp_env, 0)
    pid = start_goal(db_session, GOAL).project.id
    assert cg.project_run_limit(db_session, pid, load_config()) == 0


# --- 0.3.27: 案件ごとの予算（社長が決める上限） -------------------------------------


def test_president_budget_overrides_the_setting(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, GOAL).project.id
    answer_meeting_questions(db_session, pid)
    assert cg.project_budget(db_session, pid) is None
    cg.set_project_budget(db_session, pid, 4)
    assert cg.project_run_limit(db_session, pid, load_config()) == 4
    auto = run_autonomous(db_session, project_id=pid, max_cycles=60, runner="mock")
    assert auto.stopped_reason == "run_limit"
    assert cg.project_run_count(db_session, pid) == 4
    assert len(_pending(db_session)) == 1

    # 予算を決め直すと、引き上げの問いは済んだことになり、続きが進む
    cg.set_project_budget(db_session, pid, 8)
    assert _pending(db_session) == []
    assert cg.project_run_limit(db_session, pid, load_config()) == 8
    run_autonomous(db_session, project_id=pid, max_cycles=60, runner="mock")
    assert cg.project_run_count(db_session, pid) == 8


def test_budget_validation(db_session: Session, tmp_env: Path) -> None:
    import pytest

    pid = start_goal(db_session, GOAL).project.id
    for bad in (0, cg.MAX_PROJECT_BUDGET + 1):
        with pytest.raises(ValueError):
            cg.set_project_budget(db_session, pid, bad)
    with pytest.raises(ValueError):
        cg.set_project_budget(db_session, "NOPE", 10)


def test_budget_command_and_console(
    tmp_env: Path, db_session: Session, capsys: object
) -> None:
    from typer.testing import CliRunner

    from ai_company import secretary_console as sc
    from ai_company.cli import app

    pid = start_goal(db_session, GOAL).project.id
    db_session.commit()
    out = CliRunner().invoke(app, ["予算", "60"])
    assert out.exit_code == 0, out.output
    flat = "".join(out.output.split())
    assert "予算をWorker起動60回にしました（これまで0回）" in flat
    out = CliRunner().invoke(app, ["cap", "0"])
    assert out.exit_code == 2
    answers = iter(["予算", "abc", "予算", "30", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    text = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "Worker 起動は 0 回です（上限 60 回）" in text
    assert "数字で教えてください" in text
    assert "上限を 30 回にしました" in text
    db_session.expire_all()
    assert cg.project_budget(db_session, pid) == 30
