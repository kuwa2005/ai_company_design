"""組織設計が決めた「完了の定義」（closure_checks）が自問ループを動かす.

第三者評価（2026-12-05）「自問ループが動的組織に非連動。固定全部門監査のまま」への対応。
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company import dynamic_registry
from ai_company.db.models import Task
from ai_company.enums import TaskKind, TaskStatus
from ai_company.services import closure_loops as cl
from ai_company.services import org_design as od
from ai_company.services.result_parser import parse_org_design_result
from tests.test_org_design import _plan, _start, _work, org_on  # noqa: F401


def _finish_work(session: Session, pid: str) -> None:
    for t in _work(session, pid):
        t.status = TaskStatus.DONE
    for t in session.scalars(
        select(Task).where(Task.project_id == pid, Task.kind == TaskKind.ORG_DESIGN)
    ).all():
        t.status = TaskStatus.DONE
    session.flush()


def _closure_tasks(session: Session, pid: str) -> list[Task]:
    return [
        t
        for t in session.scalars(
            select(Task).where(Task.project_id == pid).order_by(Task.created_at.asc())
        ).all()
        if cl.is_closure_task(t)
    ]


def _run_closures(session: Session, pid: str) -> list[str]:
    phases: list[str] = []
    for _ in range(40):
        task = cl.maybe_spawn_closure_loop(session, project_id=pid)
        if task is None:
            break
        phases.append(json.loads(task.constraints)["closure_phase"])
        cl.apply_closure_result(session, task=task, payload={"closure_verdict": "CLEAR"})
    return phases


def test_parser_keeps_closure_checks_and_ignores_a_bad_shape() -> None:
    ok = parse_org_design_result(json.dumps(_plan(closure_checks=["usability", "quality"])))
    assert ok.ok and ok.result is not None
    assert ok.result["closure_checks"] == ["usability", "quality"]
    bad = parse_org_design_result(json.dumps(_plan(closure_checks="usability")))
    assert bad.ok and bad.result is not None
    assert bad.result["closure_checks"] is None
    assert "closure_checks_ignored" in bad.result["notes"]


def test_checks_are_validated_and_the_mandatory_ones_kept(
    db_session: Session, org_on: Path  # noqa: F811
) -> None:
    task = _start(db_session)
    plan = _plan(closure_checks=["completeness", "usability", "launch_party", "usability"])
    decision = od.apply_org_design(db_session, task=task, payload=plan)
    assert decision.fatal is None
    assert decision.closure_checks == ["still_needed", "usability", "quality"]
    assert any("launch_party" in r for r in decision.rejected)
    assert od.project_closure_checks(db_session, task.project_id) == decision.closure_checks
    minutes = od.minutes_path(task.project_id).read_text(encoding="utf-8")
    assert "完了の定義" in minutes and "使い勝手（読みやすさ）" in minutes


def test_only_the_chosen_checks_run_before_release(
    db_session: Session, org_on: Path  # noqa: F811
) -> None:
    task = _start(db_session)
    pid = task.project_id
    od.apply_org_design(
        db_session, task=task, payload=_plan(closure_checks=["usability", "product_fit"])
    )
    _finish_work(db_session, pid)
    phases = _run_closures(db_session, pid)
    # order follows the company's fixed order, not the plan's
    assert list(dict.fromkeys(phases)) == ["still_needed", "product_fit", "usability", "quality"]
    assert cl.closure_loops_finished(db_session, pid)


def test_no_choice_keeps_every_check(db_session: Session, org_on: Path) -> None:  # noqa: F811
    task = _start(db_session)
    od.apply_org_design(db_session, task=task, payload=_plan())
    assert od.project_closure_checks(db_session, task.project_id) is None
    assert len(cl._active_phases(db_session, task.project_id, cl.load_config())) == len(
        cl._PHASE_ORDER
    )


def test_document_project_audits_the_planned_deliverables(
    db_session: Session, org_on: Path  # noqa: F811
) -> None:
    task = _start(db_session)
    pid = task.project_id
    od.apply_org_design(db_session, task=task, payload=_plan(closure_checks=["usability"]))
    _finish_work(db_session, pid)
    first = cl.maybe_spawn_closure_loop(db_session, project_id=pid)
    assert first is not None
    assert "資料・調査の案件" in first.objective
    assert "docs/training/outline.md" in first.objective
    assert "研修企画部" in first.objective


def test_gaps_go_to_the_projects_own_staff_with_document_review(
    db_session: Session, org_on: Path  # noqa: F811
) -> None:
    task = _start(db_session)
    pid = task.project_id
    od.apply_org_design(db_session, task=task, payload=_plan(closure_checks=["usability"]))
    _finish_work(db_session, pid)
    audit = cl.maybe_spawn_closure_loop(db_session, project_id=pid)
    assert audit is not None
    tag = dynamic_registry.project_tag(pid)
    writer = f"material_writer__{tag}"
    director = f"training_director__{tag}"
    created = cl.apply_closure_result(
        db_session,
        task=audit,
        payload={
            "closure_verdict": "GAPS",
            "proposed_tasks": [
                {"title": "第2回に演習の解答例を足す", "role_required": writer},
                {"title": "用語集を作る", "role_required": director},  # 部長は作業しない
                {"title": "目次を直す", "role_required": "secretary"},
            ],
        },
    )
    children = [db_session.get(Task, tid) for tid in created]
    roles = [c.role_required for c in children if c is not None]
    assert roles[0] == writer
    # not the dev department's coding_worker: the project's own staff
    assert all(r.endswith(f"__{tag}") and r != director for r in roles)
    for child in children:
        assert child is not None and child.kind == TaskKind.IMPLEMENTATION
        assert od.task_deliverable_type(child) == "document"


def test_template_projects_keep_the_dev_fallback(db_session: Session, tmp_env: Path) -> None:
    from ai_company.services.secretary import start_goal

    pid = start_goal(db_session, "小さなCLIツールを作る").project.id
    probe = Task(project_id=pid, title="x", kind=TaskKind.STILL_NEEDED)
    role, extra = cl._gap_role(db_session, probe, "secretary")
    assert (role, extra) == ("coding_worker", {})
