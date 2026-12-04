"""解散した組織の実績から学ぶ（組織設計の改善・doc/17 段階 C）.

組織は案件ごとに立ち上がって解散する。解散時に「どの役割で差し戻しが多かったか」
「完了前の点検で何が見つかったか」「何回 Worker を起動したか」を記録し、
決まった規則で教訓（lessons）を書く。次の組織設計には、依頼が似ている過去の案件の
構成・結果・教訓をデータとして渡す。教訓はコードが書く（LLM の文章ではない）。
"""

from __future__ import annotations

import json
import unicodedata
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import OrgHistory, OrgRole, OrgUnit, Project, Task
from ai_company.enums import TaskStatus

# 差し戻しがこの回数以上、または作業数の半分以上なら教訓にする
REPAIR_LESSON_MIN = 2
_CANDIDATES = 50  # 類似度を測る過去の記録の件数


def _constraints(task: Task) -> dict[str, Any]:
    raw = task.constraints
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip().startswith("{"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}
    return {}


def build_outcome(
    session: Session, project_id: str, roles: list[OrgRole], units: list[OrgUnit]
) -> dict[str, Any]:
    """解散する組織の実績（数値）と教訓."""
    from ai_company.services.closure_loops import is_closure_task
    from ai_company.services.cost_governor import project_run_count
    from ai_company.services.org_design import project_closure_checks

    tasks = list(session.scalars(select(Task).where(Task.project_id == project_id)).all())
    role_ids = {r.role_id for r in roles}
    work = [t for t in tasks if t.role_required in role_ids and t.kind == "implementation"]
    repairs = [t for t in tasks if t.kind == "repair"]

    per_role = []
    for r in roles:
        if r.layer == "manager":
            continue
        mine = [t for t in work if t.role_required == r.role_id]
        if not mine and r.department_id != "quality_assurance":
            continue
        per_role.append(
            {
                "title_ja": r.title_ja,
                "qa": r.department_id == "quality_assurance",
                "tasks": len(mine),
                "done": sum(1 for t in mine if t.status == TaskStatus.DONE),
                "repairs": sum(1 for t in repairs if t.role_required == r.role_id),
                "retries": sum(int(t.retry_count or 0) for t in mine),
            }
        )

    gaps: dict[str, int] = {}
    for t in tasks:
        if not is_closure_task(t):
            continue
        data = _constraints(t)
        if data.get("closure_verdict") != "GAPS":
            continue
        phase = str(data.get("closure_phase") or "other")
        created = sum(1 for c in tasks if c.parent_task_id == t.id)
        gaps[phase] = gaps.get(phase, 0) + created

    project = session.get(Project, project_id)
    outcome: dict[str, Any] = {
        # 0.2.0 からのキー（互換）
        "tasks": len(work),
        "done": sum(1 for t in work if t.status == TaskStatus.DONE),
        "retries": sum(int(t.retry_count or 0) for t in work),
        "repairs": len(repairs),
        # 0.3.5〜
        "runs": project_run_count(session, project_id),
        "released": bool(project is not None and str(project.status) == "DONE"),
        "roles": per_role,
        "closure_gaps": gaps,
        "closure_checks": project_closure_checks(session, project_id),
        "qa_sections": [
            u.name_ja for u in units if u.kind == "section" and u.parent_id == "quality_assurance"
        ],
    }
    outcome["lessons"] = derive_lessons(outcome)
    return outcome


def derive_lessons(outcome: dict[str, Any]) -> list[str]:
    from ai_company.services.org_design import CLOSURE_CHECK_JA

    lessons: list[str] = []
    rating = outcome.get("president_rating")
    comment = str(outcome.get("president_comment") or "")
    if isinstance(rating, int) and rating <= 2:
        said = f"（{comment}）" if comment else ""
        lessons.append(
            f"社長の評価が低い（{rating}/5）{said}。同種の依頼では、受付で完成の目安と"
            "使う人を具体的に確かめ、途中で社長に見せる確認事項を増やす"
        )
    elif isinstance(rating, int) and rating >= 4 and comment:
        lessons.append(f"社長の評価 {rating}/5（{comment}）。同種の依頼ではこの進め方が参考になる")
    for r in outcome.get("roles") or []:
        n, tasks = int(r.get("repairs") or 0), int(r.get("tasks") or 0)
        if n >= REPAIR_LESSON_MIN or (tasks and n * 2 >= tasks and n > 0):
            lessons.append(
                f"「{r.get('title_ja')}」の作業は差し戻しが {n} 回（作業 {tasks} 件）。"
                "作業を小さく分けるか、指示と合格条件を具体的にする"
            )
    for phase, n in sorted((outcome.get("closure_gaps") or {}).items()):
        if n > 0:
            lessons.append(
                f"完了前の点検「{CLOSURE_CHECK_JA.get(phase, phase)}」で残件が {n} 件見つかった。"
                "同種の依頼では最初のワークフローに含める"
            )
    if not lessons and outcome.get("released"):
        lessons.append("差し戻し・点検の残件なしで完了。同種の依頼ではこの構成が参考になる")
    return lessons[:6]


# --- similarity ----------------------------------------------------------------


def _bigrams(text: str) -> set[str]:
    norm = "".join(
        ch for ch in unicodedata.normalize("NFKC", text or "").lower() if not ch.isspace()
    )
    return {norm[i : i + 2] for i in range(len(norm) - 1)}


def similarity(a: str, b: str) -> float:
    x, y = _bigrams(a), _bigrams(b)
    if not x or not y:
        return 0.0
    return len(x & y) / len(x | y)


def relevant_history(session: Session, goal: str, limit: int) -> list[tuple[OrgHistory, float]]:
    """依頼が似ている順（同点は新しい順）に、過去の組織の記録を返す."""
    if limit <= 0:
        return []
    rows = list(
        session.scalars(
            select(OrgHistory).order_by(OrgHistory.created_at.desc()).limit(_CANDIDATES)
        ).all()
    )
    scored = [(h, similarity(goal, h.goal or ""), i) for i, h in enumerate(rows)]
    scored.sort(key=lambda t: (-t[1], t[2]))
    return [(h, s) for h, s, _ in scored[:limit]]


# --- rendering -----------------------------------------------------------------


def structure_text(structure: dict[str, Any] | None) -> str:
    depts = []
    for d in (structure or {}).get("departments") or []:
        secs = "・".join(str(s.get("name_ja")) for s in d.get("sections") or [])
        depts.append(f"{d.get('name_ja')}" + (f"（{secs}）" if secs else ""))
    return "、".join(depts) or "-"


def outcome_text(outcome: dict[str, Any] | None) -> str:
    o = outcome or {}
    gaps = sum(int(v) for v in (o.get("closure_gaps") or {}).values())
    parts = [
        f"作業 {o.get('tasks', 0)} 件（完了 {o.get('done', 0)}）",
        f"差し戻し {o.get('repairs', 0)}",
        f"点検の残件 {gaps}",
    ]
    if "runs" in o:
        parts.append(f"起動 {o['runs']} 回")
    if isinstance(o.get("president_rating"), int):
        parts.append(f"社長評価 {o['president_rating']}/5")
    if o.get("qa_sections"):
        parts.append("品質保証部に追加: " + "・".join(str(x) for x in o["qa_sections"]))
    return "・".join(parts)


def history_hint_lines(session: Session, goal: str, limit: int) -> list[str]:
    """組織設計のコンテキストに渡す過去の記録（データ。伏せ字化・1 行化）."""
    from ai_company.services.redact import redact_text, single_line

    def clean(text: Any, n: int) -> str:
        return single_line(redact_text(str(text or "")))[:n]

    out = []
    for h, score in relevant_history(session, goal, limit):
        lessons = (h.outcome or {}).get("lessons") or []
        out.append(
            f"  - 依頼: {clean(h.goal, 120)}（類似度 {score:.2f}）"
            f" / 種類: {h.deliverable_type or '-'}"
            f" / 組織: {clean(structure_text(h.structure), 300)}"
            f" / 結果: {clean(outcome_text(h.outcome), 200)}"
            + (f" / 教訓: {clean(' '.join(lessons), 500)}" if lessons else "")
        )
    return out


def history_report_lines(session: Session, limit: int = 10) -> list[str]:
    """社長向け: 過去に立ち上げて解散した組織と、その教訓."""
    from ai_company.services.redact import redact_text, single_line

    rows = list(
        session.scalars(
            select(OrgHistory).order_by(OrgHistory.created_at.desc()).limit(limit)
        ).all()
    )
    if not rows:
        return ["まだ解散した組織の記録はありません（案件がリリース候補まで進むと記録されます）。"]
    lines: list[str] = []
    for h in rows:
        when = h.created_at.strftime("%Y-%m-%d") if h.created_at else "-"
        goal = single_line(redact_text(h.goal or ""))[:60]
        lines.append(f"■ {when} {goal}（{h.deliverable_type or '-'}）")
        lines.append(f"  組織: {structure_text(h.structure)}")
        lines.append(f"  結果: {outcome_text(h.outcome)}")
        for lesson in (h.outcome or {}).get("lessons") or []:
            lines.append(f"  教訓: {lesson}")
    return lines
