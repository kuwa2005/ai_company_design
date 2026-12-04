"""Project and task services with queue readiness."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.config import AppConfig, load_config
from ai_company.db.models import Project, Task, TaskDependency
from ai_company.enums import ProjectStatus, TaskStatus
from ai_company.ids import new_id
from ai_company.services.audit import record_audit

TERMINAL_DONE = {TaskStatus.DONE}
BLOCKING_STATUSES = {
    TaskStatus.BACKLOG,
    TaskStatus.WAITING,
    TaskStatus.READY,
    TaskStatus.RUNNING,
    TaskStatus.REVIEW,
    TaskStatus.REVIEW_REQUIRED,
    TaskStatus.FAILED,
    TaskStatus.BLOCKED,
    TaskStatus.DEFERRED_BUDGET,
    TaskStatus.CANCELLED,
}


def create_project(
    session: Session,
    *,
    name: str,
    goal: str = "",
    budget_soft: float | None = None,
    budget_hard: float | None = None,
) -> Project:
    project = Project(
        id=new_id("PROJECT"),
        name=name,
        goal=goal,
        status=ProjectStatus.ACTIVE,
        budget_soft=budget_soft,
        budget_hard=budget_hard,
    )
    session.add(project)
    session.flush()
    from ai_company.config import load_config
    from ai_company.services.project_dirs import _git_init, ensure_project_dir
    from ai_company.services.reuse import copy_base, take_pending_base

    git_init = load_config().settings.projects.git_init
    folder = ensure_project_dir(project, git_init=False)
    record_audit(
        session,
        event_type="project_created",
        actor_type="human",
        actor_id="owner",
        target_type="project",
        target_id=project.id,
        metadata={"name": name},
    )
    from ai_company.services.archive import record_redo, take_pending_redo

    redo_of = take_pending_redo()
    if redo_of:
        record_redo(session, redo_of, project.id)
    base = take_pending_base()
    if base:
        # 土台の成果物を先に複製し、git の最初の版に含める（以後の変更だけが証跡になる）
        copied = copy_base(base, folder / "work")
        record_audit(
            session,
            event_type="project_based_on",
            actor_type="human",
            actor_id="owner",
            target_type="project",
            target_id=project.id,
            metadata={"base_project_id": base, "copied_files": copied},
        )
    if git_init:
        _git_init(folder / "work")
    return project


def get_or_create_default_project(session: Session) -> Project:
    existing = session.scalar(select(Project).order_by(Project.created_at.asc()).limit(1))
    if existing:
        return existing
    return create_project(session, name="default", goal="Default project")


def create_task(
    session: Session,
    *,
    title: str,
    priority: int = 50,
    project_id: str | None = None,
    objective: str = "",
    role_required: str = "coding_worker",
    max_retries: int | None = None,
    estimated_cost: float | None = None,
    depends_on: list[str] | None = None,
    parent_task_id: str | None = None,
    kind: str = "implementation",
    risk_level: str = "medium",
    validation_plan_id: str | None = None,
    review_type: str | None = None,
    source_execution_id: str | None = None,
    acceptance_criteria: str | None = None,
    department_id: str | None = None,
    section_id: str | None = None,
    config: AppConfig | None = None,
) -> Task:
    cfg = config or load_config()
    if department_id is None:
        from ai_company.org import org_unit_ids_for_task

        department_id, derived_section = org_unit_ids_for_task(title, role_required, kind)
        if section_id is None:
            section_id = derived_section
    project = (
        session.get(Project, project_id)
        if project_id
        else get_or_create_default_project(session)
    )
    if project is None:
        raise ValueError(f"Project not found: {project_id}")

    task = Task(
        id=new_id("TASK"),
        project_id=project.id,
        parent_task_id=parent_task_id,
        title=title,
        objective=objective or title,
        role_required=role_required,
        kind=kind,
        risk_level=risk_level,
        validation_plan_id=validation_plan_id,
        review_type=review_type,
        department_id=department_id,
        section_id=section_id,
        source_execution_id=source_execution_id,
        acceptance_criteria=acceptance_criteria or "",
        status=TaskStatus.BACKLOG,
        priority=priority,
        max_retries=max_retries if max_retries is not None else cfg.default_max_retries,
        estimated_cost=(
            estimated_cost if estimated_cost is not None else cfg.default_estimated_cost
        ),
    )
    session.add(task)
    session.flush()

    for dep_id in depends_on or []:
        if session.get(Task, dep_id) is None:
            raise ValueError(f"Dependency task not found: {dep_id}")
        session.add(TaskDependency(task_id=task.id, depends_on_task_id=dep_id))
    session.flush()

    record_audit(
        session,
        event_type="task_created",
        actor_type="human",
        actor_id="owner",
        target_type="task",
        target_id=task.id,
        metadata={
            "title": title,
            "priority": priority,
            "project_id": project.id,
            "department_id": department_id,
            "section_id": section_id,
        },
    )

    refresh_task_readiness(session, task.id)
    return task


def dependencies_satisfied(session: Session, task_id: str) -> bool:
    deps = session.scalars(
        select(TaskDependency).where(TaskDependency.task_id == task_id)
    ).all()
    if not deps:
        return True
    for dep in deps:
        parent = session.get(Task, dep.depends_on_task_id)
        if parent is None:
            return False
        if parent.status == TaskStatus.DONE:
            continue
        # A cancelled document task (部門作業・部長所見・招集見直し) never blocks the
        # work that only waited to read it (gate_design_on).
        if parent.status == TaskStatus.CANCELLED and str(parent.kind) in _SOFT_GATE_KINDS:
            continue
        return False
    return True


_SOFT_GATE_KINDS = frozenset(
    {"department_work", "head_brief", "attendance_review", "org_design"}
)


def refresh_task_readiness(session: Session, task_id: str) -> Task:
    task = session.get(Task, task_id)
    if task is None:
        raise ValueError(f"Task not found: {task_id}")

    if task.status in {
        TaskStatus.RUNNING,
        TaskStatus.REVIEW,
        TaskStatus.REVIEW_REQUIRED,
        TaskStatus.DONE,
        TaskStatus.CANCELLED,
        TaskStatus.BLOCKED,
    }:
        return task

    # FAILED may be re-queued by retry logic elsewhere
    if task.status == TaskStatus.FAILED:
        return task

    if task.status == TaskStatus.DEFERRED_BUDGET:
        return task

    deps_ok = dependencies_satisfied(session, task.id)
    results_ok = True
    if task.kind == "judge":
        results_ok = _judge_required_results_ready(session, task)

    if deps_ok and results_ok:
        if task.status != TaskStatus.READY:
            task.status = TaskStatus.READY
            session.flush()
            record_audit(
                session,
                event_type="task_ready",
                actor_type="system",
                actor_id="queue",
                target_type="task",
                target_id=task.id,
                metadata={"priority": task.priority, "kind": task.kind},
            )
    else:
        if task.status != TaskStatus.WAITING:
            task.status = TaskStatus.WAITING
            session.flush()
            record_audit(
                session,
                event_type="task_waiting",
                actor_type="system",
                actor_id="queue",
                target_type="task",
                target_id=task.id,
                metadata={
                    "deps_ok": deps_ok,
                    "results_ok": results_ok,
                    "kind": task.kind,
                },
            )
    return task


def _judge_required_results_ready(session: Session, judge_task: Task) -> bool:
    """Judge stays WAITING until required ValidationResults exist (not only task deps)."""
    from ai_company.db.models import ValidationPlan, ValidationResult

    if not judge_task.validation_plan_id:
        return False
    plan = session.get(ValidationPlan, judge_task.validation_plan_id)
    if plan is None:
        return False
    required = set(plan.required_review_types or [])
    if not required:
        return True
    got = {
        r.review_type
        for r in session.scalars(
            select(ValidationResult).where(ValidationResult.plan_id == plan.id)
        ).all()
    }
    return required.issubset(got)


def refresh_dependents(session: Session, completed_task_id: str) -> None:
    dependents = session.scalars(
        select(TaskDependency).where(TaskDependency.depends_on_task_id == completed_task_id)
    ).all()
    for dep in dependents:
        refresh_task_readiness(session, dep.task_id)


def list_tasks(
    session: Session,
    *,
    status: str | None = None,
    project_id: str | None = None,
    department_id: str | None = None,
) -> list[Task]:
    stmt = select(Task).order_by(Task.priority.desc(), Task.created_at.asc())
    if status:
        stmt = stmt.where(Task.status == status)
    if department_id:
        stmt = stmt.where(Task.department_id == department_id)
    if project_id:
        stmt = stmt.where(Task.project_id == project_id)
    return list(session.scalars(stmt).all())


def list_ready_tasks(
    session: Session, *, limit: int | None = None, project_id: str | None = None
) -> list[Task]:
    stmt = (
        select(Task)
        .where(Task.status == TaskStatus.READY)
        .order_by(Task.priority.desc(), Task.created_at.asc())
    )
    if project_id is not None:
        stmt = stmt.where(Task.project_id == project_id)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt).all())
