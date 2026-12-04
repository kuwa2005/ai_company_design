"""案件の優先度（社長が決める: 至急・通常・後回し）.

案件が複数あるとき、どれから進めるかは社長が決める。優先度は監査イベント
``project_priority_set`` の最新で表す（スキーマを変えない）。効くところ:

- 「続き」（案件を指定しないとき）と秘書の対話の既定の案件: 至急 → 通常 → 後回し、同じなら新しい順
- 「全案件を順に進める」: 至急 → 通常 → 後回し、同じなら古い順
- 秘書の報告の「進行中の案件」: 優先度の高い順に、至急・後回しを印で示す
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import AuditEvent, Project

PRIORITY_EVENT = "project_priority_set"
URGENT, NORMAL, LATER = "urgent", "normal", "later"
LEVELS = (URGENT, NORMAL, LATER)
_RANK = {URGENT: 0, NORMAL: 1, LATER: 2}
LEVEL_JA = {URGENT: "至急", NORMAL: "通常", LATER: "後回し"}
_ALIASES = {
    "至急": URGENT,
    "急ぎ": URGENT,
    "優先": URGENT,
    "最優先": URGENT,
    "urgent": URGENT,
    "high": URGENT,
    "通常": NORMAL,
    "ふつう": NORMAL,
    "普通": NORMAL,
    "normal": NORMAL,
    "後回し": LATER,
    "あとまわし": LATER,
    "保留": LATER,
    "later": LATER,
    "low": LATER,
}


def parse_level(text: str) -> str | None:
    t = text.strip().lower()
    if t in ("1", "2", "3"):
        return LEVELS[int(t) - 1]
    return _ALIASES.get(t)


def priorities(session: Session, project_ids: Iterable[str] | None = None) -> dict[str, str]:
    """案件 ID → 優先度（記録が無い案件は含まない＝通常）."""
    stmt = select(AuditEvent).where(
        AuditEvent.event_type == PRIORITY_EVENT, AuditEvent.target_type == "project"
    )
    if project_ids is not None:
        stmt = stmt.where(AuditEvent.target_id.in_(list(project_ids)))
    out: dict[str, str] = {}
    for event in session.scalars(stmt.order_by(AuditEvent.created_at, AuditEvent.id)).all():
        level = str((event.metadata_json or {}).get("level") or "")
        if level in _RANK:
            out[event.target_id] = level
    return out


def priority_of(session: Session, project_id: str) -> str:
    return priorities(session, [project_id]).get(project_id, NORMAL)


def rank(level: str) -> int:
    return _RANK.get(level, _RANK[NORMAL])


def sort_projects(
    session: Session, projects: list[Project], *, newest_first: bool = False
) -> list[Project]:
    """優先度の高い順。同じ優先度は納期の早い順（納期なしは後）、その次は作成日時の順
    （newest_first で新しい順）."""
    from ai_company.services.deadlines import deadlines

    levels = priorities(session, [p.id for p in projects])
    due = deadlines(session, [p.id for p in projects])

    def key(p: Project) -> tuple[int, int, float, str]:
        ts = p.created_at.timestamp() if p.created_at else 0.0
        d = due.get(p.id)
        return (
            rank(levels.get(p.id, NORMAL)),
            d.toordinal() if d else 10**9,
            -ts if newest_first else ts,
            p.id,  # 同じ時刻に作られた案件でも順番を一定にする
        )

    return sorted(projects, key=key)


def set_priority(session: Session, project_id: str, level: str) -> str:
    """優先度を記録して、記録した優先度を返す。未知の値・案件なしは ValueError."""
    from ai_company.services.audit import record_audit

    parsed = level if level in _RANK else parse_level(level)
    if parsed is None:
        raise ValueError("優先度は「至急」「通常」「後回し」のどれかで指定してください")
    if session.get(Project, project_id) is None:
        raise ValueError(f"案件が見つかりません: {project_id}")
    record_audit(
        session,
        event_type=PRIORITY_EVENT,
        actor_type="human",
        actor_id="owner",
        target_type="project",
        target_id=project_id,
        metadata={"level": parsed},
    )
    session.flush()
    return parsed


def mark(level: str) -> str:
    """一覧で目立たせる印（通常は印なし）."""
    return f"【{LEVEL_JA[level]}】" if level in (URGENT, LATER) else ""
