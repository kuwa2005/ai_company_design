"""秘書の報告（全案件の日報）.

社長が戻ってきたとき、秘書が最初に「前回から何が起きたか」「いま社長にお願いしたいこと」
「進行中の案件の様子」を短く報告する。報告は DB の記録だけから作る（LLM は使わない）。
報告した時刻は監査イベント ``president_briefed`` に残し、次回の「前回から」の起点にする。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import Approval, Artifact, AuditEvent, OrgHistory, Project
from ai_company.enums import ProjectStatus

BRIEFED_EVENT = "president_briefed"

_PHASE_JA = {
    "planning": "計画中",
    "implementing": "作業中",
    "impl_queue_empty_closure_running": "仕上げの点検中",
    "impl_done_closure_pending": "仕上げの点検待ち",
    "release_ready": "リリース可",
    "awaiting_decision": "社長の回答待ち",
    "blocked": "停止中（要判断）",
    "idle_incomplete": "実行できる作業なし",
}


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _short(text: str | None, limit: int = 30) -> str:
    t = " ".join((text or "").split())
    return t if len(t) <= limit else t[: limit - 1] + "…"


def last_briefed_at(session: Session) -> datetime | None:
    return session.scalar(
        select(AuditEvent.created_at)
        .where(AuditEvent.event_type == BRIEFED_EVENT)
        .order_by(AuditEvent.created_at.desc())
        .limit(1)
    )


@dataclass
class Briefing:
    since: datetime | None
    news: list[str] = field(default_factory=list)  # 前回から
    asks: list[str] = field(default_factory=list)  # 社長にお願いしたいこと
    active: list[str] = field(default_factory=list)  # 進行中の案件

    def lines(self) -> list[str]:
        out: list[str] = []
        when = self.since.strftime("%m/%d %H:%M") if self.since else None
        out.append(f"前回の報告（{when}）からの動き:" if when else "これまでの動き:")
        out += [f"  - {n}" for n in self.news] or ["  - 特にありません"]
        out.append("社長にお願いしたいこと:")
        out += [f"  - {a}" for a in self.asks] or ["  - いまはありません"]
        out.append(f"進行中の案件（{len(self.active)} 件）:")
        out += [f"  - {a}" for a in self.active] or ["  - ありません"]
        return out

    def markdown(self, title: str) -> str:
        body = "\n".join(self.lines())
        return f"# {title}\n\n```text\n{body}\n```\n"

    @property
    def needs_president(self) -> bool:
        return bool(self.asks)


def build_briefing(session: Session, *, since: datetime | None = None) -> Briefing:
    from ai_company.services.cost_governor import RAISE_LIMIT_ACTION
    from ai_company.services.delivery_state import project_delivery_phase
    from ai_company.services.meeting_questions import numbered_meeting_questions
    from ai_company.services.org_design import org_brief_lines

    b = Briefing(since=since)
    from ai_company.services.archive import visible

    projects = visible(
        session, list(session.scalars(select(Project).order_by(Project.created_at.asc())).all())
    )
    names = {p.id: _short(p.name) for p in projects}

    # --- 前回から -----------------------------------------------------------
    def after(ts: datetime | None) -> bool:
        return ts is not None and (since is None or ts > since)

    for p in projects:
        if after(p.created_at):
            b.news.append(f"新しい依頼「{names[p.id]}」を受け付けました")
    for art in session.scalars(
        select(Artifact).where(Artifact.kind == "release_candidate").order_by(Artifact.created_at)
    ).all():
        if after(art.created_at):
            from ai_company.services.completion_report import report_path

            report = report_path(art.project_id)
            where = report if report is not None and report.exists() else art.path
            b.news.append(
                f"「{names.get(art.project_id, art.project_id)}」がリリース候補になりました"
                f"（報告書: {where}）"
            )
    for h in session.scalars(select(OrgHistory).order_by(OrgHistory.created_at)).all():
        if after(h.created_at):
            lessons = (h.outcome or {}).get("lessons") or []
            tail = f"。教訓: {lessons[0]}" if lessons else ""
            who = names.get(h.project_id, h.project_id)
            b.news.append(f"「{who}」の組織を解散し、実績を記録しました{tail}")

    # --- 社長にお願いしたいこと -------------------------------------------------
    pending = list(session.scalars(select(Approval).where(Approval.status == "PENDING")).all())
    limit_asks = [a for a in pending if a.action == RAISE_LIMIT_ACTION]
    other_asks = [a for a in pending if a.action != RAISE_LIMIT_ACTION]
    for a in limit_asks:
        what = (a.reason or "").split(";", 1)[0]
        b.asks.append(f"暴走止め: {what}。引き上げるか判断をお願いします")
    if other_asks:
        b.asks.append(f"止まっている作業の承認待ちが {len(other_asks)} 件あります")

    from ai_company.services.acceptance import awaiting_acceptance
    from ai_company.services.stocktake import stale_projects

    for p in awaiting_acceptance(session):
        b.asks.append(
            f"「{names[p.id]}」がリリース候補です。完了報告書をご確認のうえ、受け取るなら「検収」、"
            "手直しは「指示 …」とお知らせください"
        )

    for p, days in stale_projects(session):
        b.asks.append(
            f"「{names[p.id]}」は {days} 日動いていません。続けるなら「続き」、"
            "やめるなら「閉じる」とお知らせください"
        )
    from ai_company.services.priorities import mark, priorities, sort_projects

    active_projects = sort_projects(
        session, [p for p in projects if p.status == ProjectStatus.ACTIVE]
    )
    levels = priorities(session, [p.id for p in active_projects])
    from ai_company.services.deadlines import deadlines, is_due_soon, remaining_text

    due = deadlines(session, [p.id for p in active_projects])
    for p in active_projects:
        if p.id in due and is_due_soon(due[p.id]):
            b.asks.append(
                f"「{names[p.id]}」の納期 {remaining_text(due[p.id])}。"
                "優先度を上げる・納期を見直す・範囲を絞る（「指示 …」）などをご判断ください"
            )
        questions = numbered_meeting_questions(session, p.id)
        if questions:
            first = _short(questions[0][1], 40)
            more = f" ほか {len(questions) - 1} 件" if len(questions) > 1 else ""
            from ai_company.services.precedents import find_precedent

            hint = (
                "（前例あり。「同じ」で前回と同じ回答）"
                if find_precedent(session, p.id, questions[0][1])
                else ""
            )
            b.asks.append(f"「{names[p.id]}」の確認事項 #{questions[0][0]} {first}{more}{hint}")
        phase = str(project_delivery_phase(session, p) or "")
        org = org_brief_lines(session, p.id)
        org_text = f" — {org[0]}" if org else ""
        flag = mark(levels.get(p.id, ""))
        due_text = f"（納期 {remaining_text(due[p.id])}）" if p.id in due else ""
        b.active.append(
            f"{flag}{names[p.id]}{due_text}: {_PHASE_JA.get(phase, phase or '-')}{org_text}"
        )
    return b


def record_briefed(session: Session) -> None:
    from ai_company.services.audit import record_audit

    record_audit(
        session,
        event_type=BRIEFED_EVENT,
        actor_type="system",
        actor_id="secretary",
        target_type="system",
        target_id="president",
        metadata={},
    )
    session.flush()


def save_report(briefing: Briefing, *, now: datetime | None = None) -> Path:
    """日報を ``<data>/reports/<日付>.md`` に追記する（同じ日の報告は 1 ファイル）."""
    from ai_company.paths import data_dir

    ts = now or datetime.now()
    folder = data_dir() / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{ts:%Y%m%d}.md"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(briefing.markdown(f"秘書の報告 {ts:%Y-%m-%d %H:%M}") + "\n")
    return path
