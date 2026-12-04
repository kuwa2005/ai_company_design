"""長い実行の途中経過を秘書のことばで（節目だけ）知らせる."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from ai_company.services import progress
from ai_company.services.milestones import MilestoneTracker
from ai_company.services.secretary import start_goal
from tests.conftest import run_until_released
from tests.test_org_design import _plan, org_on  # noqa: F401


@pytest.fixture()
def heard() -> Iterator[list[str]]:
    lines: list[str] = []
    progress.set_progress(False, printer=lines.append)
    progress.set_announce(True)
    yield lines
    progress.set_announce(False)
    progress.set_progress(False, printer=None)


def test_quiet_run_still_reports_milestones(
    db_session: Session, tmp_env: Path, heard: list[str]
) -> None:
    pid = start_goal(db_session, "社内向けの勤怠集計CLIツールを作る").project.id
    auto = run_until_released(db_session, pid, max_cycles=300, runner="mock")
    assert auto.release_candidate_id is not None
    said = [line.split("] ", 1)[1] for line in heard]
    assert all(s.startswith("秘書: ") for s in said), said  # no technical cycle lines
    text = "\n".join(said)
    assert "件が品質保証部の検証を通りました" in text
    assert "仕上げの点検「" in text
    assert said[-3] == "秘書: すべての点検が終わり、リリース候補になりました"
    assert said[-2].startswith("秘書: 完了報告書をまとめました: ")
    assert "検収" in said[-1]
    # only on change: no line repeats back-to-back
    assert all(a != b for a, b in zip(said, said[1:], strict=False))


def test_org_and_rejections_are_reported(
    db_session: Session, org_on: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
    heard: list[str],
) -> None:
    from ai_company.services import org_design as od

    monkeypatch.setattr(od, "build_mock_org_design", lambda task: _plan())
    task = start_goal(db_session, "全5回の研修資料を作る").org_design_task
    assert task is not None
    run_until_released(db_session, task.project_id, max_cycles=200, runner="mock")
    text = "\n".join(heard)
    assert "組織が決まりました: 研修企画部" in text


def test_tracker_first_call_is_silent_then_reports_changes(
    db_session: Session, tmp_env: Path
) -> None:
    from ai_company.db.models import Task
    from ai_company.enums import TaskKind
    from ai_company.services.tasks import create_task

    pid = start_goal(db_session, "社内向けの勤怠集計CLIツールを作る").project.id
    tracker = MilestoneTracker(pid)
    assert tracker.update(db_session) == []
    assert tracker.update(db_session) == []
    parent: Any = db_session.query(Task).filter(Task.project_id == pid).first()
    create_task(db_session, title="Repair: x", project_id=pid, kind=TaskKind.REPAIR,
                parent_task_id=parent.id)
    assert tracker.update(db_session) == ["品質保証部が 1 件を差し戻しました。担当者が直しています"]
