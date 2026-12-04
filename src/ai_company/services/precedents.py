"""前例（ほかの案件で社長が似た確認事項に答えた内容を、回答の参考に出す）.

会社では「前回と同じで」が通じる。確認事項に答えるとき、秘書はほかの案件で社長が
似た確認事項に答えた記録を探し、「前例: ○○ の案件では『…』とお答えでした」と添える。
社長が「同じ」と答えれば、その回答をそのまま使う（自動では答えない）。中間報告の確認は
案件ごとの判断なので前例にしない。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import AuditEvent, Project

SIMILAR_ENOUGH = 0.6
SAME_WORDS = ("同じ", "前例", "前と同じ", "前回と同じ", "同じで", "same")
_SKIP_PREFIX = ("中間報告",)


@dataclass
class Precedent:
    project_id: str
    project_name: str
    question: str
    answer: str
    score: float

    def line(self) -> str:
        from ai_company.secretary_console import _short

        return (
            f"前例: 「{_short(self.project_name)}」の案件では「{_short(self.answer, 60)}」"
            "とお答えでした（同じでよければ「同じ」）"
        )


def find_precedent(session: Session, project_id: str, question: str) -> Precedent | None:
    """ほかの案件で似た確認事項に答えた、いちばん似ている（同点なら新しい）記録."""
    from ai_company.services.meeting_questions import MEETING_QUESTION_RESOLVED
    from ai_company.services.org_learning import similarity

    if question.startswith(_SKIP_PREFIX):
        return None
    best: Precedent | None = None
    events = session.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.event_type == MEETING_QUESTION_RESOLVED,
            AuditEvent.target_type == "project",
            AuditEvent.target_id != project_id,
        )
        .order_by(AuditEvent.created_at.desc())
        .limit(500)
    ).all()
    for event in events:
        meta = event.metadata_json or {}
        past_q, past_a = str(meta.get("question") or ""), str(meta.get("answer") or "")
        if not past_q or not past_a or past_q.startswith(_SKIP_PREFIX):
            continue
        score = similarity(question, past_q)
        if score < SIMILAR_ENOUGH or (best is not None and score <= best.score):
            continue
        project = session.get(Project, event.target_id)
        best = Precedent(
            event.target_id, project.name if project else event.target_id, past_q, past_a, score
        )
    return best


def is_same(answer: str) -> bool:
    return answer.strip().lower() in SAME_WORDS
