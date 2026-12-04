"""案件の納期（社長が決める期限。秘書が近づいた・過ぎたを知らせる）.

納期は日付（現地の暦日）。監査イベント ``project_deadline_set`` の最新で表す（スキーマを
変えない。``date`` が空なら「納期なし」に戻す）。効くところ:

- 秘書の報告: 進行中の案件の納期が明日以内・過ぎたら「社長にお願いしたいこと」に挙げる
- 順番: 同じ優先度なら納期の早い案件から（納期なしは後）
- 完了報告書: 納期とリリース候補になった日の比較
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import AuditEvent, Project

DEADLINE_EVENT = "project_deadline_set"
WARN_DAYS = 1  # 残りこの日数以下で知らせる
_NONE_WORDS = ("なし", "無し", "解除", "取り消し", "none", "clear")


def today() -> date:
    return datetime.now().date()


def parse_deadline(text: str, *, base: date | None = None) -> date | None:
    """「2026-12-10」「12/10」「明日」「3日後」「1週間後」を日付に。読めなければ ValueError.

    「なし」は None（納期を外す）。月日だけで今日より前なら来年とみなす。
    """
    t = text.strip().replace("　", "").lower()
    ref = base or today()
    if t in _NONE_WORDS:
        return None
    if t in ("今日", "本日", "today"):
        return ref
    if t in ("明日", "tomorrow"):
        return ref + timedelta(days=1)
    if t in ("明後日", "あさって"):
        return ref + timedelta(days=2)
    m = re.fullmatch(r"(\d+)日後", t)
    if m:
        return ref + timedelta(days=int(m.group(1)))
    m = re.fullmatch(r"(\d+)週間後", t)
    if m:
        return ref + timedelta(weeks=int(m.group(1)))
    m = re.fullmatch(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?", t)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.fullmatch(r"(\d{1,2})[/月](\d{1,2})日?", t)
    if m:
        d = _safe_date(ref.year, int(m.group(1)), int(m.group(2)))
        return d if d >= ref else _safe_date(ref.year + 1, d.month, d.day)
    raise ValueError(
        "納期は「2026-12-10」「12/10」「明日」「3日後」「1週間後」のように指定してください"
        "（外すときは「なし」）"
    )


def _safe_date(y: int, m: int, d: int) -> date:
    try:
        return date(y, m, d)
    except ValueError:
        raise ValueError(f"日付として正しくありません: {y}-{m}-{d}") from None


def deadlines(session: Session, project_ids: Iterable[str] | None = None) -> dict[str, date]:
    """案件 ID → 納期（納期の無い案件は含まない）."""
    stmt = select(AuditEvent).where(
        AuditEvent.event_type == DEADLINE_EVENT, AuditEvent.target_type == "project"
    )
    if project_ids is not None:
        stmt = stmt.where(AuditEvent.target_id.in_(list(project_ids)))
    out: dict[str, date] = {}
    for event in session.scalars(stmt.order_by(AuditEvent.created_at, AuditEvent.id)).all():
        raw = str((event.metadata_json or {}).get("date") or "")
        if not raw:
            out.pop(event.target_id, None)
            continue
        try:
            out[event.target_id] = date.fromisoformat(raw)
        except ValueError:
            continue
    return out


def deadline_of(session: Session, project_id: str) -> date | None:
    return deadlines(session, [project_id]).get(project_id)


def set_deadline(session: Session, project_id: str, text: str) -> date | None:
    """納期を記録する（「なし」で外す）。読めない・案件なしは ValueError."""
    from ai_company.services.audit import record_audit

    when = parse_deadline(text)
    if session.get(Project, project_id) is None:
        raise ValueError(f"案件が見つかりません: {project_id}")
    record_audit(
        session,
        event_type=DEADLINE_EVENT,
        actor_type="human",
        actor_id="owner",
        target_type="project",
        target_id=project_id,
        metadata={"date": when.isoformat() if when else ""},
    )
    session.flush()
    return when


def fmt(d: date) -> str:
    return f"{d.month}/{d.day}"


def remaining_text(d: date, *, ref: date | None = None) -> str:
    """「12/10（あと 3 日）」「12/10（今日）」「12/10（2 日超過）」."""
    left = (d - (ref or today())).days
    if left > 0:
        return f"{fmt(d)}（あと {left} 日）"
    if left == 0:
        return f"{fmt(d)}（今日）"
    return f"{fmt(d)}（{-left} 日超過）"


def is_due_soon(d: date, *, ref: date | None = None) -> bool:
    return (d - (ref or today())).days <= WARN_DAYS
