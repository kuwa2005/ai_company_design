"""依頼の見積り（始める前に、秘書が規模と上限との関係を伝える）.

LLM は使わない。似た過去の案件の実績（解散時の記録の起動回数）があればそれを、
無ければ成果物の種類ごとの目安を使う。所要時間は過去の実行（実 Cursor）の所要時間の
中央値と、案件あたりの同時実行数から出す。あくまで目安で、上限（暴走止め・時間枠）は別に効く。
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.config import AppConfig, load_config
from ai_company.db.models import Execution

# 似た案件がないときの目安（模擬実行の実測: Web 勤怠 41 回・小さな CLI 32 回）
BASELINE_RUNS = {"software": 45, "document": 20, "research": 15, "unknown": 40}
DEFAULT_MINUTES_PER_RUN = 5.0
SIMILAR_ENOUGH = 0.3


@dataclass
class Estimate:
    runs: int
    basis: str  # 見積りの根拠（日本語）
    minutes_per_run: float
    parallel: int
    project_cap: int
    hourly_cap: int

    @property
    def hours(self) -> tuple[float, float]:
        center = self.runs * self.minutes_per_run / max(1, self.parallel) / 60
        return round(center * 0.7, 1), round(center * 1.5, 1)

    def lines(self) -> list[str]:
        lo, hi = self.hours
        out = [
            f"見積り: Worker の起動 約 {self.runs} 回（{self.basis}）",
            f"        所要時間 約 {lo}〜{hi} 時間（1 回 約 {self.minutes_per_run:g} 分・"
            f"同時 {self.parallel} 件で計算）",
        ]
        if self.project_cap and self.runs * 2 > self.project_cap:
            out.append(
                f"注意: 差し戻しが多いと案件の上限（{self.project_cap} 回）に届き、"
                "途中で社長に引き上げを確認します"
            )
        if self.hourly_cap and self.runs > self.hourly_cap:
            out.append(
                f"注意: 1 時間の上限（{self.hourly_cap} 回）を超えるため、途中で「予算待ち」に"
                "なり、時間をおいて再開します"
            )
        return out


def guess_kind(goal: str) -> str:
    from ai_company.services.intake import _DOCUMENT, _RESEARCH, _SOFTWARE, _has

    if _has(goal, _SOFTWARE):
        return "software"
    if _has(goal, _DOCUMENT):
        return "document"
    if _has(goal, _RESEARCH):
        return "research"
    return "unknown"


def _minutes_per_run(session: Session) -> float:
    rows = session.execute(
        select(Execution.started_at, Execution.finished_at)
        .where(Execution.runner_kind == "cursor", Execution.finished_at.is_not(None))
        .order_by(Execution.started_at.desc())
        .limit(200)
    ).all()
    minutes = [
        (f - s).total_seconds() / 60 for s, f in rows if s is not None and f is not None and f > s
    ]
    if len(minutes) < 5:
        return DEFAULT_MINUTES_PER_RUN
    return round(max(0.5, float(statistics.median(minutes))), 1)


def estimate_request(
    session: Session, goal: str, *, config: AppConfig | None = None
) -> Estimate:
    from ai_company.services.org_learning import relevant_history

    cfg = config or load_config()
    kind = guess_kind(goal)
    runs = BASELINE_RUNS[kind]
    kind_ja = {"software": "ソフトウェア", "document": "資料", "research": "調査"}.get(kind)
    basis = f"{kind_ja}の目安" if kind_ja else "標準の目安"
    similar = [
        (h, score)
        for h, score in relevant_history(session, goal, 3)
        if score >= SIMILAR_ENOUGH and (h.outcome or {}).get("runs")
    ]
    if similar:
        past = [int((h.outcome or {})["runs"]) for h, _ in similar]
        runs = int(round(statistics.mean(past)))
        basis = f"似た過去の案件 {len(past)} 件の実績"
    return Estimate(
        runs=runs,
        basis=basis,
        minutes_per_run=_minutes_per_run(session),
        parallel=max(1, cfg.settings.scheduler.max_workers_per_project),
        project_cap=cfg.budget.budget.project.max_worker_runs,
        hourly_cap=cfg.budget.budget.hourly.max_runs,
    )
