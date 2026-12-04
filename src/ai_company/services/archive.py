"""案件のアーカイブ・削除・やり直し.

- アーカイブ: 終わった案件（リリース候補・中止）を、秘書の対話・報告・台帳・既定の案件から
  外す。記録と案件フォルダはそのまま残り、いつでも一覧で見られ、戻せる。
- 削除: アーカイブした案件だけを対象に、案件フォルダを ``<データ>/trash/`` へ移し、
  どの一覧にも出さない。監査の記録（DB）は消さない（会社の記録として残す）。
  ごみ箱のフォルダは、社長が確認したうえで手で消せる。
- やり直し: 案件を閉じて（進行中なら中止）アーカイブし、同じ（または直した）依頼文で
  新しい案件として受け直す。新旧の案件を記録でつなぐ。

状態は監査イベント（``project_archived`` / ``project_unarchived`` / ``project_deleted`` /
``project_redone``）で表す（スキーマを変えない）。
"""

from __future__ import annotations

import shutil
import threading
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import AuditEvent, Project
from ai_company.enums import ProjectStatus

ARCHIVED = "project_archived"
UNARCHIVED = "project_unarchived"
DELETED = "project_deleted"
REDONE = "project_redone"
# 指示の欄に「やり直し」だけが入ったら、追加指示ではなく案件のやり直しか確かめる
REDO_WORDS: tuple[str, ...] = ("やり直", "最初から", "作り直", "redo")

_pending_redo: str | None = None
_pending_lock = threading.Lock()


def looks_like_redo(text: str) -> bool:
    """短い文で「やり直し」「最初から」などだけを言っている（中身のある手直し指示ではない）."""
    body = " ".join(text.split()).strip("。．.！!？?　 ")
    return 0 < len(body) <= 12 and any(w in body.lower() for w in REDO_WORDS)


def set_pending_redo(project_id: str | None) -> None:
    """次に作る案件を、この案件のやり直しとして記録する（作った時点で新旧をつなぐ）."""
    global _pending_redo
    with _pending_lock:
        _pending_redo = project_id


def take_pending_redo() -> str | None:
    global _pending_redo
    with _pending_lock:
        pid, _pending_redo = _pending_redo, None
    return pid


def _states(session: Session) -> tuple[set[str], set[str]]:
    """(アーカイブ中, 削除済み) の案件 ID."""
    archived: set[str] = set()
    deleted: set[str] = set()
    for event in session.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.event_type.in_((ARCHIVED, UNARCHIVED, DELETED)),
            AuditEvent.target_type == "project",
        )
        .order_by(AuditEvent.created_at, AuditEvent.id)
    ).all():
        pid = event.target_id
        if event.event_type == ARCHIVED:
            archived.add(pid)
        elif event.event_type == UNARCHIVED:
            archived.discard(pid)
        else:
            deleted.add(pid)
            archived.discard(pid)
    return archived, deleted


def hidden_project_ids(session: Session) -> set[str]:
    """ふだんの一覧から外す案件（アーカイブ中・削除済み）."""
    archived, deleted = _states(session)
    return archived | deleted


def deleted_project_ids(session: Session) -> set[str]:
    return _states(session)[1]


def is_archived(session: Session, project_id: str) -> bool:
    return project_id in _states(session)[0]


def visible(session: Session, projects: list[Project]) -> list[Project]:
    hidden = hidden_project_ids(session)
    return [p for p in projects if p.id not in hidden]


def archived_projects(session: Session) -> list[Project]:
    """アーカイブ中の案件（新しい順）."""
    archived, _ = _states(session)
    if not archived:
        return []
    return list(
        session.scalars(
            select(Project)
            .where(Project.id.in_(archived))
            .order_by(Project.created_at.desc())
        ).all()
    )


def latest_project(session: Session) -> Project | None:
    """アーカイブ・削除していない、いちばん新しい案件."""
    hidden = hidden_project_ids(session)
    stmt = select(Project).order_by(Project.created_at.desc())
    if hidden:
        stmt = stmt.where(Project.id.not_in(hidden))
    return session.scalar(stmt.limit(1))


def archive_lines(session: Session) -> list[str]:
    """アーカイブの一覧（番号つき・新しい順）."""
    from ai_company.secretary_console import _short
    from ai_company.ui_ja import status_ja

    rows = archived_projects(session)
    if not rows:
        return ["アーカイブした案件はありません。"]
    return [
        f"{i}. {_short(p.name, 40)}（{status_ja(str(p.status))}・"
        f"{p.created_at:%Y-%m-%d} 受付・{p.id}）"
        for i, p in enumerate(rows, 1)
    ]


def redo_goal(session: Session, project_id: str) -> str:
    project = session.get(Project, project_id)
    if project is None:
        raise ValueError(f"案件が見つかりません: {project_id}")
    return project.goal or project.name


def _record(session: Session, event_type: str, project_id: str, **meta: object) -> None:
    from ai_company.services.audit import record_audit

    record_audit(
        session,
        event_type=event_type,
        actor_type="human",
        actor_id="owner",
        target_type="project",
        target_id=project_id,
        metadata=dict(meta),
    )
    session.flush()


def archive_project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None or project_id in deleted_project_ids(session):
        raise ValueError(f"案件が見つかりません: {project_id}")
    if project.status == ProjectStatus.ACTIVE:
        raise ValueError(
            "進行中の案件はアーカイブできません。先に「閉じる」か「やり直し」を選んでください"
        )
    if is_archived(session, project_id):
        raise ValueError("この案件はすでにアーカイブしています")
    _record(session, ARCHIVED, project_id, status=str(project.status))
    return project


def finished_projects(session: Session) -> list[Project]:
    """アーカイブできる終わった案件（リリース候補・中止。まだ一覧に出ているもの）."""
    hidden = hidden_project_ids(session)
    return [
        p
        for p in session.scalars(
            select(Project)
            .where(Project.status.in_((ProjectStatus.DONE, ProjectStatus.CANCELLED)))
            .order_by(Project.created_at.asc())
        ).all()
        if p.id not in hidden
    ]


def archive_finished(session: Session) -> list[Project]:
    done = finished_projects(session)
    for p in done:
        _record(session, ARCHIVED, p.id, status=str(p.status))
    return done


def unarchive_project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None or not is_archived(session, project_id):
        raise ValueError("アーカイブにその案件はありません")
    _record(session, UNARCHIVED, project_id)
    return project


def delete_project(session: Session, project_id: str) -> Path | None:
    """アーカイブした案件を削除する（フォルダはごみ箱へ。記録は残す）。移した先を返す."""
    from ai_company.paths import data_dir
    from ai_company.services.project_dirs import clear_cache, find_project_dir

    project = session.get(Project, project_id)
    if project is None or not is_archived(session, project_id):
        raise ValueError("削除できるのはアーカイブした案件だけです（先にアーカイブしてください）")
    folder = find_project_dir(project_id)
    moved: Path | None = None
    if folder is not None and folder.exists():
        trash = data_dir() / "trash"
        trash.mkdir(parents=True, exist_ok=True)
        moved = trash / f"{datetime.now():%Y%m%d%H%M%S}_{folder.name}"
        shutil.move(str(folder), str(moved))
        clear_cache()
    _record(session, DELETED, project_id, moved_to=str(moved) if moved else "")
    return moved


def prepare_redo(session: Session, project_id: str) -> Project:
    """やり直しの前段: 進行中なら閉じ、アーカイブする（新しい案件は呼び出し側で受ける）."""
    from ai_company.services.stocktake import close_project

    project = session.get(Project, project_id)
    if project is None or project_id in deleted_project_ids(session):
        raise ValueError(f"案件が見つかりません: {project_id}")
    if project.status in (ProjectStatus.ACTIVE, ProjectStatus.PAUSED):
        close_project(session, project_id, reason="やり直し")
    if not is_archived(session, project_id):
        _record(session, ARCHIVED, project_id, status=str(project.status), reason="redo")
    return project


def record_redo(session: Session, old_id: str, new_id: str) -> None:
    _record(session, REDONE, old_id, new_project_id=new_id)
    _record(session, "project_redo_of", new_id, old_project_id=old_id)
