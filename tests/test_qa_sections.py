"""品質保証部の課の可変化（qa_sections）.

組織設計は常設の品質保証部に、その案件に固有の観点で検証する課を足せる。
権限・合否の基準・報告先は会社が決め、組織設計は観点だけを書ける。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company import dynamic_registry
from ai_company.config import load_config
from ai_company.db.models import OrgUnit, Task
from ai_company.enums import TaskKind, TaskStatus
from ai_company.org import home_of_role, unit_label
from ai_company.roles import escalation_chain, supervisor_of
from ai_company.services import org_design as od
from ai_company.services.dynamic_org import dissolve_project_org, org_chart_lines
from ai_company.services.policy_engine import permissions_for_role
from ai_company.services.prompt_builder import load_role_prompt
from ai_company.services.result_parser import parse_org_design_result
from ai_company.services.validation import project_qa_reviewers, start_validation_gate
from ai_company.ui_ja import role_ja
from tests.test_org_design import _plan, _start, _work, org_on  # noqa: F401

QA = [
    {
        "id": "learner_view",
        "name_ja": "受講者目線検証課",
        "handles": "受講者目線の分かりやすさ",
        "focus": "中級者が独力で演習を終えられるか。\n専門用語に説明があるか。",
    }
]


def _apply(session: Session, **changes: Any) -> Task:
    task = _start(session)
    decision = od.apply_org_design(session, task=task, payload=_plan(**changes))
    assert decision.fatal is None, decision.rejected
    return task


def test_parser_keeps_at_most_two_sections_and_ignores_bad_ones() -> None:
    many = [*QA, {**QA[0], "id": "b"}, {**QA[0], "id": "c"}]
    parsed = parse_org_design_result(json.dumps(_plan(qa_sections=many)))
    assert parsed.ok and parsed.result is not None
    assert [q["id"] for q in parsed.result["qa_sections"]] == ["learner_view", "b"]
    bad = parse_org_design_result(json.dumps(_plan(qa_sections="x")))
    assert bad.ok and bad.result is not None
    assert bad.result["qa_sections"] == [] and "qa_sections_ignored" in bad.result["notes"]


def test_section_is_added_to_the_standing_qa_department(
    db_session: Session, org_on: Path  # noqa: F811
) -> None:
    task = _apply(db_session, qa_sections=QA)
    pid = task.project_id
    tag = dynamic_registry.project_tag(pid)
    checker = f"learner_view_checker__{tag}"
    assert project_qa_reviewers(pid) == [checker]

    unit = db_session.scalars(
        select(OrgUnit).where(OrgUnit.parent_id == "quality_assurance")
    ).one()
    assert unit.project_id == pid and unit.name_ja == "受講者目線検証課"
    dept, section = home_of_role(checker)  # type: ignore[misc]
    assert dept.id == "quality_assurance" and section is not None
    assert unit_label("quality_assurance", section.id) == "品質保証部／受講者目線検証課"
    assert role_ja(checker) == "受講者目線検証課の検証担当"
    # reports to the QA director, never to the project's own department head
    assert supervisor_of(checker) == "qa_director"
    assert "training_director" not in " ".join(escalation_chain(checker))

    # permissions come from the owner-managed reviewer profile, not the plan
    cfg = load_config()
    assert permissions_for_role(cfg, checker) == permissions_for_role(cfg, "document_reviewer")
    assert "code.edit" not in permissions_for_role(cfg, checker)

    prompt = load_role_prompt(checker)
    assert prompt.index("ファイルは変更しません") < prompt.index("中級者が独力で")
    assert "受講者目線検証課" in "\n".join(org_chart_lines(pid))
    minutes = od.minutes_path(pid).read_text(encoding="utf-8")
    assert "品質保証部に立ち上げた課" in minutes


def test_every_work_task_gets_the_sections_review(
    db_session: Session, org_on: Path  # noqa: F811
) -> None:
    task = _apply(db_session, qa_sections=QA)
    pid = task.project_id
    work = _work(db_session, pid)[0]
    work.status = TaskStatus.RUNNING
    plan = start_validation_gate(db_session, parent=work, source_execution_id=None)
    assert plan is not None
    assert plan.required_review_types == ["document", "qa_focus_1"]
    reviews = db_session.scalars(
        select(Task).where(Task.validation_plan_id == plan.id, Task.kind == TaskKind.VALIDATION)
    ).all()
    roles = {t.review_type: t.role_required for t in reviews}
    assert roles["document"] == "document_reviewer"
    assert roles["qa_focus_1"] == project_qa_reviewers(pid)[0]
    assert roles["qa_focus_1"] != work.role_required  # never reviews its own work


def test_plan_cannot_reuse_ids_or_grant_permissions(
    db_session: Session, org_on: Path  # noqa: F811
) -> None:
    task = _start(db_session)
    sneaky = [
        {"id": "training", "name_ja": "なりすまし課", "handles": "x"},  # dept id reused
        {"id": "independent_review", "name_ja": "固定課", "handles": "x"},
    ]
    decision = od.validate_org_plan(_plan(qa_sections=sneaky), project_id=task.project_id)
    assert decision.qa_sections == []
    assert any("独立" in r or "固定の課" in r for r in decision.rejected)
    granted = [{**QA[0], "permissions": ["code.edit", "deploy.production"]}]
    decision = od.apply_org_design(db_session, task=task, payload=_plan(qa_sections=granted))
    assert [s.name_ja for s in decision.qa_sections] == ["受講者目線検証課"]
    cfg = load_config()
    checker = project_qa_reviewers(task.project_id)[0]
    assert "deploy.production" not in permissions_for_role(cfg, checker)


def test_sections_dissolve_with_the_project(
    db_session: Session, org_on: Path  # noqa: F811
) -> None:
    task = _apply(db_session, qa_sections=QA)
    pid = task.project_id
    checker = project_qa_reviewers(pid)[0]
    dissolve_project_org(db_session, project_id=pid, deliverable_type="document")
    from ai_company.services.dynamic_org import load_registry

    load_registry(db_session)
    assert project_qa_reviewers(pid) == []
    assert permissions_for_role(load_config(), checker) == set()


def test_no_sections_keeps_the_usual_reviews(
    db_session: Session, org_on: Path  # noqa: F811
) -> None:
    task = _apply(db_session)
    work = _work(db_session, task.project_id)[0]
    plan = start_validation_gate(db_session, parent=work, source_execution_id=None)
    assert plan is not None and plan.required_review_types == ["document"]


def test_mock_run_with_a_qa_section_reaches_release(
    db_session: Session, org_on: Path, monkeypatch: Any  # noqa: F811
) -> None:
    from tests.conftest import run_until_released

    monkeypatch.setattr(od, "build_mock_org_design", lambda task: _plan(qa_sections=QA))
    task = _start(db_session)
    pid = task.project_id
    auto = run_until_released(db_session, pid, max_cycles=200, runner="mock")
    assert auto.release_candidate_id is not None, auto.stopped_reason
    reviews = db_session.scalars(
        select(Task).where(Task.project_id == pid, Task.kind == TaskKind.VALIDATION)
    ).all()
    assert {r.review_type for r in reviews} == {"document", "qa_focus_1"}
    focus = [r for r in reviews if r.review_type == "qa_focus_1"]
    assert focus and all(r.status == TaskStatus.DONE for r in focus)
    assert unit_label(focus[0].department_id, focus[0].section_id).startswith("品質保証部／")


def test_status_and_console_show_the_org(
    db_session: Session, org_on: Path  # noqa: F811
) -> None:
    from ai_company.services.status_report import human_summary

    task = _apply(db_session, qa_sections=QA, closure_checks=["usability"])
    text = human_summary(db_session, project_id=task.project_id)
    assert "組織: 研修企画部（カリキュラム課・教材制作課） ＋ 品質保証部（常設）" in text
    assert "品質保証部に追加: 受講者目線検証課" in text
    assert "完了の定義: 残件は本当に無いか・使い勝手（読みやすさ）・品質（品質保証部）" in text


def test_org_line_explains_the_fallback(
    db_session: Session, org_on: Path  # noqa: F811
) -> None:
    task = _start(db_session)
    assert od.org_brief_lines(db_session, task.project_id) == [
        "組織: 秘書室／企画課が、この依頼に必要な組織を設計中です"
    ]
    od.fallback_org_design(db_session, task=task, reason="mock")
    assert od.org_brief_lines(db_session, task.project_id) == [
        "組織: 固定の型（開発部・品質保証部など）で進めています（模擬実行のため）"
    ]
