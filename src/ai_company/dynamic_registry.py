"""In-process view of the per-project (dynamic) organization.

Departments, sections and roles designed by the org-design worker and accepted
by the secretary are stored in the DB (``org_units`` / ``org_roles``, see
``services/dynamic_org.py``). Lookups such as ``role_ja``, ``role_def``,
``department_by_id`` and ``permissions_for_role`` have no DB session, so the
rows are mirrored here. ``db.session_scope`` refreshes this mirror whenever a
session opens; ``dynamic_org`` updates it after persisting.

Dynamic ids always end in ``__<6 hex>`` (derived from the project id), so they
never collide with the fixed catalog and never end in ``_reviewer`` (that suffix
would pick up the reviewer permission alias in ``policy_engine``).

This module must stay import-light (no DB, no services): ``org`` / ``roles`` /
``ui_ja`` import it.
"""

from __future__ import annotations

import hashlib
import re
import threading
from dataclasses import dataclass, field

DYNAMIC_SUFFIX_RE = re.compile(r"__[0-9a-f]{6}$")
BASE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


@dataclass(frozen=True)
class DynRole:
    id: str
    project_id: str
    title_ja: str
    layer: str  # manager (部長) | worker (担当)
    reports_to: str
    department_id: str
    section_id: str | None
    handles: str
    instructions: str
    permissions: tuple[str, ...]
    dissolved: bool = False


@dataclass(frozen=True)
class DynSection:
    id: str
    name_ja: str
    handles: str
    member_roles: tuple[str, ...]


@dataclass(frozen=True)
class DynDepartment:
    id: str
    project_id: str
    name_ja: str
    mission: str
    head_role: str
    sections: tuple[DynSection, ...] = field(default_factory=tuple)
    dissolved: bool = False


@dataclass(frozen=True)
class DynExtraSection:
    """A section a project adds to a standing department (品質保証部の課)."""

    department_id: str
    project_id: str
    section: DynSection
    dissolved: bool = False


_lock = threading.Lock()
_roles: dict[str, DynRole] = {}
_departments: dict[str, DynDepartment] = {}
_extra: dict[tuple[str, str], DynExtraSection] = {}


def project_tag(project_id: str) -> str:
    return hashlib.sha1(project_id.encode("utf-8")).hexdigest()[:6]


def dynamic_id(base: str, project_id: str) -> str:
    return f"{base}__{project_tag(project_id)}"


def is_dynamic_id(value: str | None) -> bool:
    return bool(value) and bool(DYNAMIC_SUFFIX_RE.search(str(value)))


def replace_all(roles: list[DynRole], departments: list[DynDepartment]) -> None:
    """Swap in new mappings at once (readers never see a half-built registry).

    Mock workers run in threads and each opens a session; rebinding the module
    globals is atomic, so a concurrent lookup sees either the old or the new view.
    """
    global _roles, _departments, _extra
    new_roles = {r.id: r for r in roles}
    new_departments = {d.id: d for d in departments}
    with _lock:
        _roles = new_roles
        _departments = new_departments
        _extra = {}


def merge(
    roles: list[DynRole],
    departments: list[DynDepartment],
    extra_sections: list[DynExtraSection] | None = None,
) -> None:
    """Upsert rows read from the DB, keeping entries this process added.

    A session that opens while another one holds a not-yet-committed org must
    not hide that org from the process (org rows are never deleted; dissolution
    is a flag, so an upsert carries it).
    """
    global _roles, _departments, _extra
    with _lock:
        _roles = {**_roles, **{r.id: r for r in roles}}
        _departments = {**_departments, **{d.id: d for d in departments}}
        _extra = {
            **_extra,
            **{(e.department_id, e.section.id): e for e in extra_sections or []},
        }


def clear() -> None:
    replace_all([], [])


def get_role(role_id: str | None) -> DynRole | None:
    if not role_id:
        return None
    return _roles.get(str(role_id))


def get_extra_section(dept_id: str | None, section_id: str | None) -> DynExtraSection | None:
    if not dept_id or not section_id:
        return None
    return _extra.get((str(dept_id), str(section_id)))


def extra_sections_of_project(project_id: str) -> list[DynExtraSection]:
    return [e for e in _extra.values() if e.project_id == project_id]


def get_department(dept_id: str | None) -> DynDepartment | None:
    if not dept_id:
        return None
    return _departments.get(str(dept_id))


def roles_of_project(project_id: str) -> list[DynRole]:
    return [r for r in _roles.values() if r.project_id == project_id]


def departments_of_project(project_id: str) -> list[DynDepartment]:
    return [d for d in _departments.values() if d.project_id == project_id]
