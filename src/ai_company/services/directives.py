"""社長の追加指示（進行中・完了済みの案件に、あとから指示を足す）.

会社では、走り出した案件に社長が「これも入れて」「ここを直して」と言う。
秘書は指示を記録し（以後の Worker プロンプトの President Decisions に載る）、
案件の担当者への実装作業を 1 件起票する。作業は通常どおり Queue → Scheduler →
Cost Governor → Worker を通り、品質保証部の検証を受ける。完了済みの案件は
進行中に戻し、作業が検証を通れば改めてリリース候補になる。中止した案件には足さない。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import AuditEvent, Project, Task
from ai_company.enums import ProjectStatus, TaskKind

DIRECTIVE_EVENT = "president_directive"
MAX_DIRECTIVES_PER_PROJECT = 10
_MAX_CHARS = 1000


@dataclass
class DirectiveResult:
    number: int
    task: Task
    reopened: bool


def directive_key(text: str) -> str:
    digest = hashlib.sha1(" ".join(text.split()).encode("utf-8")).hexdigest()
    return f"d:{digest[:12]}"


def directives_of(session: Session, project_id: str) -> list[AuditEvent]:
    return list(
        session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.event_type == DIRECTIVE_EVENT,
                AuditEvent.target_type == "project",
                AuditEvent.target_id == project_id,
            )
            .order_by(AuditEvent.created_at.asc(), AuditEvent.id.asc())
        ).all()
    )


def add_directive(session: Session, project_id: str, text: str) -> DirectiveResult:
    """指示を記録して実装作業を 1 件起票する。案件が無い・中止・上限・空・重複は ValueError."""
    from ai_company.services.audit import record_audit
    from ai_company.services.closure_loops import _set_constraints, project_gap_role
    from ai_company.services.redact import multi_line, redact_text, single_line
    from ai_company.services.staffing import ensure_staffing_request
    from ai_company.services.tasks import create_task

    body = multi_line(redact_text(text)).strip()[:_MAX_CHARS]
    if not body:
        raise ValueError("指示が空です")
    project = session.get(Project, project_id)
    if project is None:
        raise ValueError(f"案件が見つかりません: {project_id}")
    if project.status == ProjectStatus.CANCELLED:
        raise ValueError("中止した案件には指示を足せません。新しい依頼としてお出しください")
    past = directives_of(session, project_id)
    key = directive_key(body)
    if any((e.metadata_json or {}).get("question_key") == key for e in past):
        raise ValueError("同じ指示はすでに受けています")
    if len(past) >= MAX_DIRECTIVES_PER_PROJECT:
        raise ValueError(
            f"この案件への追加指示は上限（{MAX_DIRECTIVES_PER_PROJECT} 件）です。"
            "新しい依頼としてお出しください"
        )
    number = len(past) + 1
    role, inherited = project_gap_role(session, project_id, "")
    ensure_staffing_request(
        session,
        project_id=project_id,
        role=role,
        requested_count=1,
        reason=f"president_directive:{number}",
        auto_approve=True,
    )
    headline = single_line(body)
    title = f"社長の追加指示 #{number}: {headline[:60]}" + ("…" if len(headline) > 60 else "")
    task = create_task(
        session,
        title=title,
        priority=90,
        project_id=project_id,
        objective=(
            "社長から、この案件への追加指示がありました。これまでの成果物（作業場所の中身）を"
            "確認し、指示に沿って追加・修正してください。既にできている部分は壊さないこと。\n\n"
            f"社長の追加指示:\n{body}"
        ),
        role_required=role,
        kind=TaskKind.IMPLEMENTATION,
        risk_level="medium",
        acceptance_criteria=(
            "社長の追加指示の内容が成果物に反映され、確認できること。"
            "既存の成果物の検証済みの部分が壊れていないこと。"
        ),
        estimated_cost=0.0,
    )
    _set_constraints(task, {**inherited, "directive_key": key, "directive_number": number})
    reopened = False
    if project.status == ProjectStatus.DONE:
        project.status = ProjectStatus.ACTIVE
        reopened = True
    session.flush()
    # president_decisions が読む形（question / answer / question_key）で残す
    record_audit(
        session,
        event_type=DIRECTIVE_EVENT,
        actor_type="human",
        actor_id="owner",
        target_type="project",
        target_id=project_id,
        metadata={
            "question": f"社長の追加指示 #{number}",
            "question_key": key,
            "answer": body,
            "task_id": task.id,
            "reopened": reopened,
        },
    )
    if reopened:
        record_audit(
            session,
            event_type="project_reopened",
            actor_type="human",
            actor_id="owner",
            target_type="project",
            target_id=project_id,
            metadata={"reason": "president_directive", "directive_key": key},
        )
    return DirectiveResult(number=number, task=task, reopened=reopened)
