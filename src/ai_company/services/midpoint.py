"""中間報告（作業の半分が検証を通ったところで、社長に途中の成果物を見てもらう）.

会社では、最後に「思っていたのと違う」とならないよう、途中で依頼主に見せる。
案件ごとに「中間報告あり」にすると、実装作業の半分が品質保証部の検証を通った時点で
秘書が社長への確認事項を 1 件出し、回答があるまで新しい作業を始めない（実行中の作業は
そのまま終える）。回答は以後の担当者への指示に「社長の回答・確定事項」として載る。

既定は設定 ``projects.midpoint_review``（既定オフ）。案件ごとに社長が切り替えられる
（監査イベント ``project_midpoint_set``）。作業が ``MIN_WORK`` 件未満の小さな案件では出さない。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.config import AppConfig, load_config
from ai_company.db.models import AuditEvent, Project, Task
from ai_company.enums import ProjectStatus, TaskKind, TaskStatus

REQUESTED_EVENT = "midpoint_review_requested"
SET_EVENT = "project_midpoint_set"
MIN_WORK = 4


def _latest(session: Session, project_id: str, event_type: str) -> AuditEvent | None:
    return session.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.event_type == event_type,
            AuditEvent.target_type == "project",
            AuditEvent.target_id == project_id,
        )
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .limit(1)
    ).first()


def midpoint_enabled(session: Session, project_id: str, cfg: AppConfig | None = None) -> bool:
    event = _latest(session, project_id, SET_EVENT)
    if event is not None:
        return bool((event.metadata_json or {}).get("enabled"))
    return bool((cfg or load_config()).settings.projects.midpoint_review)


def set_midpoint(session: Session, project_id: str, enabled: bool) -> None:
    from ai_company.services.audit import record_audit

    if session.get(Project, project_id) is None:
        raise ValueError(f"案件が見つかりません: {project_id}")
    record_audit(
        session,
        event_type=SET_EVENT,
        actor_type="human",
        actor_id="owner",
        target_type="project",
        target_id=project_id,
        metadata={"enabled": enabled},
    )
    session.flush()


def midpoint_questions(session: Session, project_id: str) -> list[str]:
    """出した中間報告の確認事項（社長への確認事項の一覧に最後に足す）."""
    event = _latest(session, project_id, REQUESTED_EVENT)
    q = (event.metadata_json or {}).get("question") if event else None
    return [q] if isinstance(q, str) and q else []


def _open_question(session: Session, project_id: str) -> str | None:
    from ai_company.services.meeting_questions import resolved_meeting_questions
    from ai_company.services.redact import redact_text, single_line

    resolved = resolved_meeting_questions(session, project_id)
    for q in midpoint_questions(session, project_id):
        if single_line(redact_text(q))[:200] not in resolved and q not in resolved:
            return q
    return None


def _work_counts(session: Session, project_id: str) -> tuple[int, int]:
    work = session.scalars(
        select(Task).where(
            Task.project_id == project_id, Task.kind == TaskKind.IMPLEMENTATION
        )
    ).all()
    return sum(1 for t in work if t.status == TaskStatus.DONE), len(work)


def maybe_request(session: Session, project_id: str, cfg: AppConfig | None = None) -> bool:
    """半分を超えたら確認事項を 1 回だけ出す。出したら True."""
    from ai_company.services.audit import record_audit

    project = session.get(Project, project_id)
    if project is None or project.status != ProjectStatus.ACTIVE:
        return False
    if _latest(session, project_id, REQUESTED_EVENT) is not None:
        return False
    if not midpoint_enabled(session, project_id, cfg):
        return False
    done, total = _work_counts(session, project_id)
    if total < MIN_WORK or done * 2 < total or done >= total:
        return False
    question = (
        f"中間報告（社長）: 作業 {done}/{total} 件が品質保証部の検証を通りました。"
        "作業場所（work/）の途中の成果物をご確認ください。方針どおりなら「このまま」、"
        "変えたい点があればその内容をお答えください（以後の作業に反映します）"
    )
    record_audit(
        session,
        event_type=REQUESTED_EVENT,
        actor_type="secretary",
        actor_id="secretary",
        target_type="project",
        target_id=project_id,
        metadata={"question": question, "done": done, "total": total},
    )
    session.flush()
    return True


def midpoint_hold(session: Session, project_id: str, cfg: AppConfig | None = None) -> bool:
    """中間報告の回答待ちで、新しい作業を始めずに止めるべきか."""
    maybe_request(session, project_id, cfg)
    return _open_question(session, project_id) is not None
