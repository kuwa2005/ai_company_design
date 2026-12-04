"""検収（社長がリリース候補を確かめて受け取る）.

リリース候補（DONE）は会社として出せる状態になっただけで、社長が受け取ったわけではない。
秘書は完了報告書を示し、社長が「受け取る（検収）」か「手直しを指示する」かを決める。
検収は監査イベント ``project_accepted`` で記録する。手直しの指示（追加指示）で案件が
進行中に戻ると検収は無効になり（``project_reopened`` の方が新しい）、もう一度検収を待つ。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import AuditEvent, Project
from ai_company.enums import ProjectStatus

ACCEPTED_EVENT = "project_accepted"
REOPENED_EVENT = "project_reopened"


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


def accepted_at(session: Session, project_id: str) -> datetime | None:
    """検収した日時（その後に進行中へ戻っていれば None）."""
    accepted = _latest(session, project_id, ACCEPTED_EVENT)
    if accepted is None:
        return None
    reopened = _latest(session, project_id, REOPENED_EVENT)
    if reopened is not None and reopened.created_at >= accepted.created_at:
        return None
    return accepted.created_at


def accepted_note(session: Session, project_id: str) -> str:
    if accepted_at(session, project_id) is None:
        return ""
    event = _latest(session, project_id, ACCEPTED_EVENT)
    return str(((event.metadata_json or {}) if event else {}).get("note") or "")


def accepted_rating(session: Session, project_id: str) -> int | None:
    """検収時の社長の評価（1〜5。付けなかった・未検収なら None）."""
    if accepted_at(session, project_id) is None:
        return None
    event = _latest(session, project_id, ACCEPTED_EVENT)
    raw = ((event.metadata_json or {}) if event else {}).get("rating")
    return raw if isinstance(raw, int) and 1 <= raw <= 5 else None


def awaiting_acceptance(session: Session) -> list[Project]:
    """リリース候補になったが、まだ社長が受け取っていない案件（古い順）."""
    done = session.scalars(
        select(Project)
        .where(Project.status == ProjectStatus.DONE)
        .order_by(Project.created_at.asc())
    ).all()
    from ai_company.services.archive import hidden_project_ids

    hidden = hidden_project_ids(session)
    return [p for p in done if p.id not in hidden and accepted_at(session, p.id) is None]


def accept_project(
    session: Session, project_id: str, *, note: str = "", rating: int | None = None
) -> Project:
    """検収を記録して完了報告書を書き直す。リリース候補でない・検収済みは ValueError.

    ``rating``（1〜5）と ``note`` は、解散した組織の実績にも書き加え、次の組織設計の
    教訓にする（評価が低ければ「何が足りなかったか」を教訓に残す）。
    """
    if rating is not None and not 1 <= rating <= 5:
        raise ValueError("評価は 1〜5 で付けてください")
    from ai_company.services.audit import record_audit
    from ai_company.services.redact import redact_text, single_line

    project = session.get(Project, project_id)
    if project is None:
        raise ValueError(f"案件が見つかりません: {project_id}")
    if project.status != ProjectStatus.DONE:
        raise ValueError("まだリリース候補になっていない案件は検収できません")
    if accepted_at(session, project_id) is not None:
        raise ValueError("この案件はすでに検収済みです")
    record_audit(
        session,
        event_type=ACCEPTED_EVENT,
        actor_type="human",
        actor_id="owner",
        target_type="project",
        target_id=project_id,
        metadata={"note": single_line(redact_text(note))[:300], "rating": rating},
    )
    session.flush()
    if rating is not None or note.strip():
        _record_on_history(session, project_id, rating, single_line(redact_text(note))[:200])
    try:
        from ai_company.services.completion_report import write_completion_report
        from ai_company.services.project_dirs import export_project

        export_project(session, project_id)
        write_completion_report(session, project_id)
    except Exception:  # the acceptance is recorded even if the paperwork fails
        pass
    return project


def _record_on_history(
    session: Session, project_id: str, rating: int | None, comment: str
) -> None:
    """社長の評価を、解散した組織の実績（OrgHistory.outcome）に書き加えて教訓を作り直す."""
    from ai_company.db.models import OrgHistory
    from ai_company.services.org_learning import derive_lessons

    history = session.scalars(
        select(OrgHistory)
        .where(OrgHistory.project_id == project_id)
        .order_by(OrgHistory.created_at.desc())
        .limit(1)
    ).first()
    if history is None:
        return
    outcome = dict(history.outcome or {})
    outcome["president_rating"] = rating
    outcome["president_comment"] = comment
    outcome["lessons"] = derive_lessons(outcome)
    history.outcome = outcome  # 新しい dict を入れて変更を検出させる
    session.flush()
