"""案件ごとのフォルダ（エクスポートはこのフォルダをコピーするだけ）.

    <作業フォルダ>/projects/              案件フォルダの置き場（AI_COMPANY_PROJECTS_DIR で変更可）
      20261205_研修資料を作って_3431E00C/  1 案件 = 1 フォルダ
        README.md        このフォルダの説明
        project.json     案件の記録（タスク・組織・社長の回答・検証結果）。完了時と export で更新
        work/            作業場所・成果物（担当 Worker の作業フォルダ。git で履歴を残す）
        minutes/         議事録（組織設計・重役会議・部長所見・招集見直し）
        logs/            実行ログ（--log。短いコマンド・対話は常に保存）
        executions/      Worker ごとの実行記録（stdout / stderr / 結果）
        release/         リリース候補

The folder is found by the project id's last 8 hex characters (``*_<hex8>``),
so no DB column is needed and a renamed prefix still resolves. The DB stays in
``.ai_company/`` (shared by all projects); ``project.json`` is the per-project
copy of what the DB knows about the project.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ai_company.paths import project_root

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from ai_company.db.models import Project

SUBDIRS = ("work", "minutes", "logs", "executions", "release")
_SLUG_DROP = re.compile(r"[^\w\-ー]+", re.UNICODE)
_cache: dict[str, Path] = {}
_lock = threading.Lock()

_README = """# {name}

- 案件 ID: {pid}
- 依頼: {goal}

このフォルダには、この案件のものがすべて入っています。エクスポートするときは、このフォルダをそのままコピーしてください。

| 場所 | 中身 |
|---|---|
| work/ | 作業場所・成果物（資料・コードなど）。git で変更履歴を残しています |
| minutes/ | 議事録（組織設計・重役会議など） |
| logs/ | 実行ログ |
| executions/ | AI の担当者ごとの実行記録 |
| release/ | リリース候補（完了時のまとめ） |
| project.json | 案件の記録（タスク・組織・社長の回答・検証結果）。\
`ai-company export` で最新にできます |

AI が作成した成果物です。社外に出す前に人が確認してください。
"""


def projects_root() -> Path:
    override = os.environ.get("AI_COMPANY_PROJECTS_DIR")
    if override:
        return Path(override).resolve()
    return project_root() / "projects"


def _suffix(project_id: str) -> str:
    return project_id.rsplit("-", 1)[-1][:8]


def folder_name(project: Project) -> str:
    created = project.created_at or datetime.now()
    slug = _SLUG_DROP.sub("_", project.name or "").strip("_")[:24] or "project"
    return f"{created:%Y%m%d}_{slug}_{_suffix(project.id)}"


def find_project_dir(project_id: str) -> Path | None:
    with _lock:
        cached = _cache.get(project_id)
    if cached is not None and cached.is_dir():
        return cached
    root = projects_root()
    if not root.is_dir():
        return None
    for path in sorted(root.glob(f"*_{_suffix(project_id)}")):
        if path.is_dir() and not path.is_symlink():
            with _lock:
                _cache[project_id] = path
            return path
    return None


def ensure_project_dir(project: Project, *, git_init: bool = True) -> Path:
    """Create the project's folder (idempotent) and return it."""
    found = find_project_dir(project.id)
    path = found or projects_root() / folder_name(project)
    for sub in SUBDIRS:
        (path / sub).mkdir(parents=True, exist_ok=True)
    readme = path / "README.md"
    if not readme.exists():
        from ai_company.services.redact import redact_text, single_line

        readme.write_text(
            _README.format(
                name=single_line(redact_text(project.name or project.id)),
                pid=project.id,
                goal=single_line(redact_text(project.goal or ""))[:500],
            ),
            encoding="utf-8",
        )
    if git_init:
        _git_init(path / "work")
    with _lock:
        _cache[project.id] = path
    return path


def _git_init(work: Path) -> None:
    """A git repo in work/ gives the evidence check a baseline and keeps history."""
    if (work / ".git").exists() or shutil.which("git") is None:
        return
    keep = work / ".gitkeep"
    try:
        if not any(work.iterdir()):
            keep.write_text("", encoding="utf-8")
        ident = ["-c", "user.name=ai-company", "-c", "user.email=ai-company@localhost"]
        for args in (
            ["git", "init", "-q"],
            ["git", "add", "-A"],
            ["git", *ident, "commit", "-q", "-m", "案件フォルダを作成"],
        ):
            subprocess.run(args, cwd=work, check=True, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass  # no git history: evidence is skipped (same as a non-git workspace)


def project_dir(project_id: str | None) -> Path | None:
    """The project's folder, creating it for projects made before this layout."""
    if not project_id:
        return None
    found = find_project_dir(project_id)
    if found is not None:
        return found
    from ai_company.db import session_scope
    from ai_company.db.models import Project

    try:
        with session_scope() as session:
            project = session.get(Project, project_id)
            if project is None:
                return None
            return ensure_project_dir(project)
    except Exception:
        return None


def sub_dir(project_id: str | None, name: str, *, fallback: Path) -> Path:
    """``<project>/<name>`` or ``fallback`` when the project is unknown."""
    base = project_dir(project_id)
    path = (base / name) if base is not None else fallback
    path.mkdir(parents=True, exist_ok=True)
    return path


def minutes_dir(project_id: str | None) -> Path:
    from ai_company.paths import meetings_dir

    return sub_dir(project_id, "minutes", fallback=meetings_dir())


def executions_dir_for(project_id: str | None) -> Path:
    from ai_company.paths import executions_dir

    return sub_dir(project_id, "executions", fallback=executions_dir())


def work_dir(project_id: str | None) -> Path | None:
    base = project_dir(project_id)
    return (base / "work") if base is not None else None


def clear_cache() -> None:
    with _lock:
        _cache.clear()


# --- export ---------------------------------------------------------------


def export_project(session: Session, project_id: str) -> Path | None:
    """Write ``project.json`` (what the DB knows about the project) into its folder."""
    from sqlalchemy import select

    from ai_company.db.models import (
        Artifact,
        OrgRole,
        OrgUnit,
        Project,
        Task,
        ValidationResult,
    )
    from ai_company.services.meeting_questions import (
        _all_meeting_questions,
        resolved_meeting_questions,
    )

    project = session.get(Project, project_id)
    if project is None:
        return None
    base = ensure_project_dir(project)
    tasks = list(
        session.scalars(
            select(Task).where(Task.project_id == project_id).order_by(Task.created_at)
        ).all()
    )
    reviews = list(
        session.scalars(
            select(ValidationResult)
            .join(Task, Task.id == ValidationResult.task_id)
            .where(Task.project_id == project_id)
        ).all()
    )
    answers = resolved_meeting_questions(session, project_id)

    def _iso(value: Any) -> str | None:
        return value.isoformat() if value is not None else None

    data = {
        "format": "ai-company/project-export@1",
        "exported_at": datetime.now().astimezone().isoformat(),
        "project": {
            "id": project.id,
            "name": project.name,
            "goal": project.goal,
            "status": str(project.status),
            "created_at": _iso(project.created_at),
            "folder": base.name,
        },
        "organization": {
            "units": [
                {
                    "kind": u.kind,
                    "id": u.unit_id,
                    "parent": u.parent_id,
                    "name_ja": u.name_ja,
                    "description": u.description,
                    "head_role": u.head_role,
                    "dissolved_at": _iso(u.dissolved_at),
                }
                for u in session.scalars(
                    select(OrgUnit)
                    .where(OrgUnit.project_id == project_id)
                    .order_by(OrgUnit.position)
                ).all()
            ],
            "roles": [
                {
                    "id": r.role_id,
                    "title_ja": r.title_ja,
                    "layer": r.layer,
                    "reports_to": r.reports_to,
                    "department_id": r.department_id,
                    "section_id": r.section_id,
                    "handles": r.handles,
                    "instructions": r.instructions,
                    "permissions": r.permissions,
                }
                for r in session.scalars(
                    select(OrgRole)
                    .where(OrgRole.project_id == project_id)
                    .order_by(OrgRole.position)
                ).all()
            ],
        },
        "president_questions": [
            {"question": q, "answer": answers.get(q)}
            for q in _all_meeting_questions(session, project_id)
        ],
        "tasks": [
            {
                "id": t.id,
                "title": t.title,
                "kind": str(t.kind),
                "role": t.role_required,
                "status": str(t.status),
                "department_id": t.department_id,
                "section_id": t.section_id,
                "risk_level": t.risk_level,
                "objective": t.objective,
                "acceptance_criteria": t.acceptance_criteria,
                "review_type": t.review_type,
                "parent_task_id": t.parent_task_id,
                "retry_count": t.retry_count,
                "created_at": _iso(t.created_at),
            }
            for t in tasks
        ],
        "validation_results": [
            {
                "task_id": v.task_id,
                "review_type": v.review_type,
                "verdict": v.verdict,
                "findings": v.findings,
                "confidence": v.confidence,
            }
            for v in reviews
        ],
        "artifacts": [
            {"id": a.id, "kind": a.kind, "path": a.path}
            for a in session.scalars(
                select(Artifact).where(Artifact.project_id == project_id)
            ).all()
        ],
    }
    path = base / "project.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return path
