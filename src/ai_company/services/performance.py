"""会社の業績（社長向けの経営指標。全案件を横断して記録から集計する。LLM は使わない）.

一件ずつの完了報告書とは別に、「会社としてどうだったか」を見る:
受けた案件と行き先（リリース候補・検収・中止・進行中）、依頼からリリース候補までの時間、
一度で検証を通った割合と、差し戻しの多い部、追加指示（手直し）の数、Worker の稼働、
最近の教訓。期間は「直近 N 日に受けた案件」（0 で全期間）。
"""

from __future__ import annotations

import statistics
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ai_company.db.models import Artifact, AuditEvent, Execution, OrgHistory, Project, Task
from ai_company.enums import ProjectStatus, TaskKind, TaskStatus


@dataclass
class Performance:
    days: int
    received: int = 0
    released: int = 0  # 一度でもリリース候補になった
    accepted: int = 0
    cancelled: int = 0
    active: int = 0
    lead_hours: list[float] = field(default_factory=list)
    work_done: int = 0
    first_pass: int = 0
    repairs: int = 0
    repairs_by_dept: Counter[str] = field(default_factory=Counter)
    directives: int = 0
    ratings: list[int] = field(default_factory=list)
    runs: int = 0
    lessons: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        span = f"直近 {self.days} 日に受けた案件" if self.days else "全期間"
        out = [f"会社の業績（{span}）"]
        if not self.received:
            out.append("  この期間に受けた案件はありません")
            return out
        out.append(
            f"  案件: 受付 {self.received} 件（リリース候補 {self.released}・"
            f"検収済み {self.accepted}・中止 {self.cancelled}・進行中 {self.active}）"
        )
        if self.lead_hours:
            med = statistics.median(self.lead_hours)
            out.append(
                f"  納期: 依頼からリリース候補まで 中央値 {_hours(med)}"
                f"（最短 {_hours(min(self.lead_hours))}・最長 {_hours(max(self.lead_hours))}）"
            )
        if self.work_done:
            rate = round(100 * self.first_pass / self.work_done)
            out.append(
                f"  品質: 完了した作業 {self.work_done} 件のうち、一度で検証を通過 "
                f"{self.first_pass} 件（{rate}%）"
            )
        if self.repairs:
            top = "・".join(f"{name} {n}" for name, n in self.repairs_by_dept.most_common(3))
            out.append(f"  差し戻し: {self.repairs} 件（多い部: {top}）")
        else:
            out.append("  差し戻し: なし")
        if self.ratings:
            avg_rating = sum(self.ratings) / len(self.ratings)
            low = sum(1 for r in self.ratings if r <= 2)
            tail = f"・低評価 {low} 件" if low else ""
            out.append(
                f"  社長の評価: 平均 {avg_rating:.1f} / 5（{len(self.ratings)} 件{tail}）"
            )
        if self.directives:
            out.append(f"  手直し: 社長の追加指示 {self.directives} 件")
        avg = self.runs / self.received
        out.append(f"  稼働: Worker の起動 {self.runs} 回（案件あたり 平均 {avg:.0f} 回）")
        if self.lessons:
            out.append("  最近の教訓:")
            out += [f"    - {x}" for x in self.lessons]
        return out


def _hours(h: float) -> str:
    return f"{h:.1f} 時間" if h < 48 else f"{h / 24:.1f} 日"


def _dept_name(dept_id: str | None) -> str:
    if not dept_id:
        return "部不明"
    try:
        from ai_company.org import department_by_id

        return department_by_id(dept_id).name_ja
    except Exception:  # dissolved / unknown department
        return dept_id.split("__", 1)[0]


def build_performance(
    session: Session, *, days: int = 30, now: datetime | None = None
) -> Performance:
    from ai_company.services.acceptance import accepted_at, accepted_rating
    from ai_company.services.directives import DIRECTIVE_EVENT

    perf = Performance(days=days)
    stmt = select(Project)
    if days > 0:
        ref = now or datetime.now(UTC).replace(tzinfo=None)
        stmt = stmt.where(Project.created_at >= ref - timedelta(days=days))
    projects = list(session.scalars(stmt).all())
    if not projects:
        return perf
    pids = [p.id for p in projects]
    perf.received = len(projects)

    first_rc: dict[str, datetime] = {}
    for pid, ts in session.execute(
        select(Artifact.project_id, func.min(Artifact.created_at))
        .where(Artifact.kind == "release_candidate", Artifact.project_id.in_(pids))
        .group_by(Artifact.project_id)
    ).all():
        if ts is not None:
            first_rc[pid] = ts
    for p in projects:
        if p.status == ProjectStatus.CANCELLED:
            perf.cancelled += 1
        elif p.status == ProjectStatus.ACTIVE:
            perf.active += 1
        if p.id in first_rc:
            perf.released += 1
            if p.created_at is not None:
                hours = (first_rc[p.id] - p.created_at).total_seconds() / 3600
                perf.lead_hours.append(max(0.0, hours))
        if p.status == ProjectStatus.DONE and accepted_at(session, p.id) is not None:
            perf.accepted += 1
            rating = accepted_rating(session, p.id)
            if rating is not None:
                perf.ratings.append(rating)

    tasks = list(session.scalars(select(Task).where(Task.project_id.in_(pids))).all())
    repaired_parents = {t.parent_task_id for t in tasks if t.kind == TaskKind.REPAIR}
    work = [
        t for t in tasks if t.kind == TaskKind.IMPLEMENTATION and t.status == TaskStatus.DONE
    ]
    perf.work_done = len(work)
    perf.first_pass = sum(1 for t in work if t.id not in repaired_parents)
    repairs = [t for t in tasks if t.kind == TaskKind.REPAIR]
    perf.repairs = len(repairs)
    perf.repairs_by_dept = Counter(_dept_name(t.department_id) for t in repairs)

    perf.directives = int(
        session.scalar(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.event_type == DIRECTIVE_EVENT, AuditEvent.target_id.in_(pids)
            )
        )
        or 0
    )
    perf.runs = int(
        session.scalar(
            select(func.count(Execution.id))
            .join(Task, Task.id == Execution.task_id)
            .where(Task.project_id.in_(pids))
        )
        or 0
    )
    for h in session.scalars(
        select(OrgHistory)
        .where(OrgHistory.project_id.in_(pids))
        .order_by(OrgHistory.created_at.desc())
    ).all():
        for lesson in (h.outcome or {}).get("lessons") or []:
            if lesson not in perf.lessons:
                perf.lessons.append(str(lesson))
        if len(perf.lessons) >= 3:
            break
    perf.lessons = perf.lessons[:3]
    return perf
