"""Persist / load / dissolve the per-project organization (動的組織).

``org_design`` validates the org-design worker's plan; this module stores the
accepted departments, sections and roles (``org_units`` / ``org_roles``),
mirrors them into ``dynamic_registry`` for session-less lookups, dissolves them
when the project is done and keeps a record (``org_history``) that the next
org design receives as a hint.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session

from ai_company import dynamic_registry
from ai_company.db.models import OrgHistory, OrgRole, OrgUnit, Project, Task
from ai_company.dynamic_registry import DynDepartment, DynRole, DynSection
from ai_company.enums import TaskStatus
from ai_company.ids import new_id

# 部長は読み取り専用（部下の失敗を受けた再計画 replan だけを行う）。固定の部長と同じ扱い。
HEAD_PERMISSIONS: tuple[str, ...] = ("code.read", "validation.read", "project.report")

# 案件が課を足せる常設の部（品質保証部だけ。秘書室には足せない）
QA_DEPARTMENT = "quality_assurance"
STANDING_PARENTS: tuple[str, ...] = (QA_DEPARTMENT,)


@dataclass
class RoleSpec:
    id: str  # dynamic id (``<base>__<tag>``)
    title_ja: str
    handles: str
    instructions: str
    permissions: list[str]
    department_id: str
    section_id: str | None
    layer: str = "worker"
    reports_to: str = ""


@dataclass
class SectionSpec:
    id: str  # unique inside its department
    name_ja: str
    handles: str
    roles: list[RoleSpec] = field(default_factory=list)


@dataclass
class DepartmentSpec:
    id: str  # dynamic id
    name_ja: str
    mission: str
    head: RoleSpec
    sections: list[SectionSpec] = field(default_factory=list)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# --- registry mirror -------------------------------------------------------


def load_registry(session: Session) -> None:
    """Rebuild ``dynamic_registry`` from the DB (cheap; called per session)."""
    try:
        units = list(session.scalars(select(OrgUnit).order_by(OrgUnit.position)).all())
        roles = list(session.scalars(select(OrgRole).order_by(OrgRole.position)).all())
    except (OperationalError, ProgrammingError):
        # Older DB before ``create_all`` added the tables: no dynamic org yet.
        session.rollback()
        return
    dyn_roles, dyn_depts = _to_registry(units, roles)
    dynamic_registry.merge(dyn_roles, dyn_depts, _extra_sections(units, roles))


def _extra_sections(
    units: list[OrgUnit], roles: list[OrgRole]
) -> list[dynamic_registry.DynExtraSection]:
    """Sections a project added to a standing department (品質保証部の課)."""
    out: list[dynamic_registry.DynExtraSection] = []
    for s in units:
        if s.kind != "section" or s.parent_id not in STANDING_PARENTS:
            continue
        members = tuple(
            r.role_id
            for r in roles
            if r.project_id == s.project_id and r.section_id == s.unit_id
        )
        out.append(
            dynamic_registry.DynExtraSection(
                department_id=str(s.parent_id),
                project_id=s.project_id,
                section=DynSection(
                    id=s.unit_id,
                    name_ja=s.name_ja,
                    handles=s.description or "",
                    member_roles=members,
                ),
                dissolved=s.dissolved_at is not None,
            )
        )
    return out


def _to_registry(
    units: list[OrgUnit], roles: list[OrgRole]
) -> tuple[list[DynRole], list[DynDepartment]]:
    dyn_roles = [
        DynRole(
            id=r.role_id,
            project_id=r.project_id,
            title_ja=r.title_ja,
            layer=r.layer,
            reports_to=r.reports_to,
            department_id=r.department_id,
            section_id=r.section_id,
            handles=r.handles or "",
            instructions=r.instructions or "",
            permissions=tuple(str(p) for p in (r.permissions or [])),
            dissolved=r.dissolved_at is not None,
        )
        for r in roles
    ]
    members: dict[tuple[str, str], list[str]] = {}
    for r in roles:
        if r.section_id:
            members.setdefault((r.department_id, r.section_id), []).append(r.role_id)
    dyn_depts: list[DynDepartment] = []
    for dept in (u for u in units if u.kind == "department"):
        sections = tuple(
            DynSection(
                id=s.unit_id,
                name_ja=s.name_ja,
                handles=s.description or "",
                member_roles=tuple(members.get((dept.unit_id, s.unit_id), [])),
            )
            for s in units
            if s.kind == "section" and s.parent_id == dept.unit_id
            and s.project_id == dept.project_id
        )
        dyn_depts.append(
            DynDepartment(
                id=dept.unit_id,
                project_id=dept.project_id,
                name_ja=dept.name_ja,
                mission=dept.description or "",
                head_role=dept.head_role or "",
                sections=sections,
                dissolved=dept.dissolved_at is not None,
            )
        )
    return dyn_roles, dyn_depts


# --- persist ---------------------------------------------------------------


def persist_org(
    session: Session, *, project_id: str, departments: list[DepartmentSpec]
) -> None:
    """Store an accepted org for the project and refresh the registry."""
    pos = 0
    for dept in departments:
        pos += 1
        session.add(
            OrgUnit(
                id=new_id("ORGU"),
                project_id=project_id,
                kind="department",
                unit_id=dept.id,
                parent_id=None,
                name_ja=dept.name_ja,
                description=dept.mission,
                head_role=dept.head.id,
                position=pos,
            )
        )
        session.add(_role_row(project_id, dept.head, pos))
        for section in dept.sections:
            pos += 1
            session.add(
                OrgUnit(
                    id=new_id("ORGU"),
                    project_id=project_id,
                    kind="section",
                    unit_id=section.id,
                    parent_id=dept.id,
                    name_ja=section.name_ja,
                    description=section.handles,
                    position=pos,
                )
            )
            for role in section.roles:
                pos += 1
                session.add(_role_row(project_id, role, pos))
    session.flush()
    load_registry(session)


def persist_qa_sections(
    session: Session, *, project_id: str, sections: list[SectionSpec]
) -> None:
    """Add the project's own sections to the standing 品質保証部."""
    if not sections:
        return
    pos = 900
    for section in sections:
        pos += 1
        session.add(
            OrgUnit(
                id=new_id("ORGU"),
                project_id=project_id,
                kind="section",
                unit_id=section.id,
                parent_id=QA_DEPARTMENT,
                name_ja=section.name_ja,
                description=section.handles,
                position=pos,
            )
        )
        for role in section.roles:
            pos += 1
            session.add(_role_row(project_id, role, pos))
    session.flush()
    load_registry(session)


def _role_row(project_id: str, role: RoleSpec, pos: int) -> OrgRole:
    return OrgRole(
        role_id=role.id,
        project_id=project_id,
        title_ja=role.title_ja,
        layer=role.layer,
        reports_to=role.reports_to,
        department_id=role.department_id,
        section_id=role.section_id,
        handles=role.handles,
        instructions=role.instructions,
        permissions=list(role.permissions),
        position=pos,
    )


def project_has_dynamic_org(session: Session, project_id: str) -> bool:
    return bool(
        session.scalar(
            select(func.count()).select_from(OrgUnit).where(OrgUnit.project_id == project_id)
        )
    )


# --- dissolve + history ----------------------------------------------------


def dissolve_project_org(
    session: Session, *, project_id: str, deliverable_type: str = ""
) -> OrgHistory | None:
    """Mark the project's org dissolved and record its structure and outcome.

    Idempotent: a second call (e.g. a reopened and re-finished project) does
    nothing once every unit is dissolved.
    """
    units = list(
        session.scalars(select(OrgUnit).where(OrgUnit.project_id == project_id)).all()
    )
    roles = list(
        session.scalars(select(OrgRole).where(OrgRole.project_id == project_id)).all()
    )
    if not units or all(u.dissolved_at is not None for u in units):
        return None
    now = _now()
    for u in units:
        u.dissolved_at = now
    for r in roles:
        r.dissolved_at = now
    project = session.get(Project, project_id)
    history = OrgHistory(
        id=new_id("ORGH"),
        project_id=project_id,
        goal=(project.goal if project else "")[:2000],
        deliverable_type=deliverable_type[:32],
        structure=_structure(units, roles),
        outcome=_outcome(session, project_id, {r.role_id for r in roles}),
    )
    session.add(history)
    session.flush()
    load_registry(session)
    return history


def _structure(units: list[OrgUnit], roles: list[OrgRole]) -> dict[str, Any]:
    depts = []
    for d in (u for u in units if u.kind == "department"):
        sections = []
        for s in (u for u in units if u.kind == "section" and u.parent_id == d.unit_id):
            sections.append(
                {
                    "name_ja": s.name_ja,
                    "handles": s.description,
                    "roles": [
                        {"title_ja": r.title_ja, "handles": r.handles}
                        for r in roles
                        if r.department_id == d.unit_id and r.section_id == s.unit_id
                    ],
                }
            )
        depts.append({"name_ja": d.name_ja, "mission": d.description, "sections": sections})
    return {"departments": depts}


def _outcome(session: Session, project_id: str, role_ids: set[str]) -> dict[str, Any]:
    tasks = list(
        session.scalars(
            select(Task).where(Task.project_id == project_id, Task.role_required.in_(role_ids))
        ).all()
    )
    done = sum(1 for t in tasks if t.status == TaskStatus.DONE)
    repairs = int(
        session.scalar(
            select(func.count())
            .select_from(Task)
            .where(Task.project_id == project_id, Task.kind == "repair")
        )
        or 0
    )
    return {
        "tasks": len(tasks),
        "done": done,
        "retries": sum(int(t.retry_count or 0) for t in tasks),
        "repairs": repairs,
    }


def recent_history(session: Session, limit: int) -> list[OrgHistory]:
    if limit <= 0:
        return []
    return list(
        session.scalars(
            select(OrgHistory).order_by(OrgHistory.created_at.desc()).limit(limit)
        ).all()
    )


# --- display ---------------------------------------------------------------


def org_chart_lines(project_id: str) -> list[str]:
    """Human org chart of the project's dynamic org (from the registry)."""
    from ai_company.ui_ja import role_ja

    lines: list[str] = []
    roles = dynamic_registry.roles_of_project(project_id)
    for dept in dynamic_registry.departments_of_project(project_id):
        state = "（解散済み）" if dept.dissolved else ""
        lines.append(f"■ {dept.name_ja}{state} — {dept.mission}")
        lines.append(f"  部長: {role_ja(dept.head_role)}")
        for section in dept.sections:
            lines.append(f"  - {section.name_ja}: {section.handles}")
            for r in roles:
                if r.department_id == dept.id and r.section_id == section.id:
                    lines.append(f"      担当: {r.title_ja} — {r.handles}")
    extra = dynamic_registry.extra_sections_of_project(project_id)
    if extra:
        lines.append("■ 品質保証部（常設）に、この案件のために立ち上げた課")
        for e in extra:
            state = "（解散済み）" if e.dissolved else ""
            lines.append(f"  - {e.section.name_ja}{state}: {e.section.handles}")
            for r in roles:
                if r.section_id == e.section.id and r.department_id == e.department_id:
                    lines.append(f"      担当: {r.title_ja} — {r.handles}")
    return lines
