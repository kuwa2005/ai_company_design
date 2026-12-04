"""案件の棚卸し（長く動いていない案件を見つけ、続けるか閉じるかを社長に聞く）.

進行中（ACTIVE）のまま放置された案件は、報告や「続き」の対象に残り続けて邪魔になる。
最後の動き（タスクの更新）から ``projects.stale_days`` 日を過ぎた案件を秘書が挙げ、
社長が「閉じる」と決めたら中止（CANCELLED）にする。閉じても記録は消さない:
未着手の作業は取り消し、立ち上げた組織は解散して実績を記録し、完了報告書と project.json を残す。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ai_company.config import AppConfig, load_config
from ai_company.db.models import Approval, Project, Task
from ai_company.enums import ProjectStatus, TaskStatus

_OPEN = (
    TaskStatus.BACKLOG,
    TaskStatus.WAITING,
    TaskStatus.READY,
    TaskStatus.BLOCKED,
    TaskStatus.FAILED,
    TaskStatus.DEFERRED_BUDGET,
    TaskStatus.REVIEW_REQUIRED,
)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def last_activity(session: Session, project: Project) -> datetime:
    latest = session.scalar(
        select(func.max(Task.updated_at)).where(Task.project_id == project.id)
    )
    candidates = [d for d in (latest, project.created_at) if d is not None]
    return max(candidates) if candidates else _now()


def stale_projects(
    session: Session, *, now: datetime | None = None, config: AppConfig | None = None
) -> list[tuple[Project, int]]:
    """進行中のまま ``stale_days`` 日以上動いていない案件（古い順）."""
    cfg = config or load_config()
    days = cfg.settings.projects.stale_days
    if days <= 0:
        return []
    ref = now or _now()
    out: list[tuple[Project, int]] = []
    for p in session.scalars(select(Project).where(Project.status == ProjectStatus.ACTIVE)):
        idle = (ref - last_activity(session, p)).days
        if idle >= days:
            out.append((p, idle))
    out.sort(key=lambda t: -t[1])
    return out


def close_project(
    session: Session, project_id: str, *, reason: str = "", closed_by: str = "owner"
) -> Project:
    """案件を中止（CANCELLED）にする。記録は消さない."""
    from ai_company.services.audit import record_audit
    from ai_company.services.cost_governor import RAISE_LIMIT_ACTION, _project_of_approval

    project = session.get(Project, project_id)
    if project is None:
        raise ValueError(f"案件が見つかりません: {project_id}")
    if project.status in (ProjectStatus.DONE, ProjectStatus.CANCELLED):
        raise ValueError(f"この案件はすでに {project.status} です")
    cancelled = 0
    for t in session.scalars(
        select(Task).where(Task.project_id == project_id, Task.status.in_(_OPEN))
    ).all():
        t.status = TaskStatus.CANCELLED
        cancelled += 1
    for a in session.scalars(
        select(Approval).where(
            Approval.action == RAISE_LIMIT_ACTION, Approval.status == "PENDING"
        )
    ).all():
        if _project_of_approval(a) == project_id:
            a.status = "REJECTED"
            a.approved_by = closed_by
            a.resolved_at = _now()
    project.status = ProjectStatus.CANCELLED
    session.flush()
    record_audit(
        session,
        event_type="project_closed",
        actor_type="human" if closed_by == "owner" else "system",
        actor_id=closed_by,
        target_type="project",
        target_id=project_id,
        metadata={"reason": reason[:300], "cancelled_tasks": cancelled},
    )
    # 立ち上げた組織は解散して実績を記録（中止も次の組織設計の材料になる）
    from ai_company.services.dynamic_org import dissolve_project_org, project_has_dynamic_org

    if project_has_dynamic_org(session, project_id):
        from ai_company.services.org_design import project_deliverable_type

        dissolve_project_org(
            session,
            project_id=project_id,
            deliverable_type=project_deliverable_type(session, project_id),
        )
    try:
        from ai_company.services.completion_report import write_completion_report
        from ai_company.services.project_dirs import export_project

        export_project(session, project_id)
        write_completion_report(session, project_id)
    except Exception:  # closing must not fail on the paperwork
        pass
    return project
