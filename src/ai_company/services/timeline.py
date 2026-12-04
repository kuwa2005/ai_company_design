"""案件の経緯（社長が久しぶりに戻ってきたときの「これまで」。記録から作る。LLM は使わない）.

依頼の受付・重役会議・組織の決定・確認事項への回答・追加指示・差し戻し・仕上げの点検・
リリース候補・検収・中止・優先度と納期の変更・実行の区切りを、時刻順の短い行にする。
同じ種類の出来事が続いたら 1 行にまとめる（「差し戻し ×3」）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ai_company.db.models import Artifact, AuditEvent, Project, Task

_STOP_JA = {
    "all_implementation_done": "作業がひととおり終わった",
    "awaiting_decision": "社長の確認事項待ち",
    "blocked_exception": "承認待ち・止まっている作業あり",
    "idle_incomplete": "進められる作業なし",
    "max_cycles": "区切りまで進めた",
    "budget_wait": "時間枠の上限で一時停止",
    "policy_denied": "権限の判断待ち",
    "cursor_auth": "Cursor の認証エラー",
    "cursor_sandbox": "Cursor のサンドボックスが起動できない",
    "stalled": "失敗した作業の後ろで停止",
    "run_limit": "暴走止めの上限",
}


@dataclass
class Entry:
    at: datetime  # UTC (naive)
    text: str
    kind: str  # まとめるための種類（同じ kind が続いたら 1 行に）


def _clip(text: object, n: int = 50) -> str:
    from ai_company.services.redact import redact_text, single_line

    line = single_line(redact_text(str(text or "")))
    return line if len(line) <= n else line[: n - 1] + "…"


def _local(at: datetime) -> str:
    return f"{at.replace(tzinfo=UTC).astimezone():%m/%d %H:%M}"


def _event_entry(event: AuditEvent) -> Entry | None:
    meta = event.metadata_json or {}
    et = event.event_type
    at = event.created_at
    if et == "project_created":
        return Entry(at, "依頼を受け付けました", et)
    if et == "executive_meeting_held":
        n = len(meta.get("open_questions") or [])
        tail = f"（社長への確認事項 {n} 件）" if n else ""
        return Entry(at, f"重役会議を開き、各部に指示を出しました{tail}", et)
    if et == "org_design_applied":
        n = len(meta.get("roles") or [])
        return Entry(at, f"組織が決まりました（担当 {n} 役）", et)
    if et == "meeting_question_resolved":
        q, a = _clip(meta.get("question"), 30), _clip(meta.get("answer"))
        return Entry(at, f"確認事項に回答: {q} → {a}", et)
    if et == "president_directive":
        return Entry(at, f"{meta.get('question')}: {_clip(meta.get('answer'))}", et)
    if et == "project_priority_set":
        from ai_company.services.priorities import LEVEL_JA

        return Entry(at, f"優先度を{LEVEL_JA.get(str(meta.get('level')), '通常')}に", et)
    if et == "project_deadline_set":
        raw = str(meta.get("date") or "")
        if not raw:
            return Entry(at, "納期を外しました", et)
        try:
            d = datetime.fromisoformat(raw).date()
        except ValueError:
            return None
        return Entry(at, f"納期を {d.month}/{d.day} に", et)
    if et == "project_budget_set":
        return Entry(at, f"予算を Worker 起動 {meta.get('runs')} 回に", et)
    if et == "project_based_on":
        n = int(meta.get("copied_files") or 0)
        return Entry(at, f"過去の案件の成果物を土台に複製（{n} ファイル）", et)
    if et == "repair_task_created":
        return Entry(at, "品質保証部が差し戻し", et)
    if et == "closure_loop_spawned":
        from ai_company.services.org_design import CLOSURE_CHECK_JA

        phase = str(meta.get("phase") or "")
        return Entry(at, f"仕上げの点検「{CLOSURE_CHECK_JA.get(phase, phase)}」", et)
    if et == "project_accepted":
        rating = meta.get("rating")
        tail = f"（評価 {rating}/5）" if isinstance(rating, int) else ""
        return Entry(at, f"社長が検収しました{tail}", et)
    if et == "project_reopened":
        return Entry(at, "進行中に戻しました", et)
    if et == "project_closed":
        return Entry(at, "案件を閉じました（中止）", et)
    if et == "project_archived":
        return Entry(at, "アーカイブしました（ふだんの一覧から外す）", et)
    if et == "project_unarchived":
        return Entry(at, "アーカイブから戻しました", et)
    if et == "project_deleted":
        return Entry(at, "削除しました（フォルダはごみ箱へ）", et)
    if et == "project_redone":
        return Entry(at, f"やり直しました（新しい案件 {meta.get('new_project_id') or '-'}）", et)
    if et == "project_redo_of":
        return Entry(at, f"案件 {meta.get('old_project_id') or '-'} のやり直しとして始めました", et)
    if et == "scheduler_continue_finished":
        reason = str(meta.get("stopped_reason") or "")
        started = int(meta.get("started_total") or 0)
        if not started and reason in ("awaiting_decision", "idle_incomplete"):
            return None  # 何も起動せずに止まった実行は経緯に残さない
        what = _STOP_JA.get(reason, reason or "-")
        return Entry(at, f"実行（Worker 起動 {started} 回）→ {what}", et)
    return None


def build_timeline(session: Session, project_id: str) -> list[Entry]:
    task_ids = list(
        session.scalars(select(Task.id).where(Task.project_id == project_id)).all()
    )
    conds = [
        (AuditEvent.target_type == "project") & (AuditEvent.target_id == project_id),
    ]
    if task_ids:
        conds.append((AuditEvent.target_type == "task") & AuditEvent.target_id.in_(task_ids))
    events = session.scalars(
        select(AuditEvent).where(or_(*conds)).order_by(AuditEvent.created_at, AuditEvent.id)
    ).all()
    entries = [e for e in (_event_entry(ev) for ev in events) if e is not None]
    for art in session.scalars(
        select(Artifact).where(
            Artifact.project_id == project_id, Artifact.kind == "release_candidate"
        )
    ).all():
        entries.append(Entry(art.created_at, "リリース候補になりました", "release_candidate"))
    entries.sort(key=lambda e: e.at)
    return entries


def timeline_lines(session: Session, project_id: str, *, limit: int = 20) -> list[str]:
    """時刻つきの行（同じ種類が続けば ×N でまとめる。古いものは省略して件数を示す）."""
    merged: list[tuple[Entry, int]] = []
    for e in build_timeline(session, project_id):
        if merged and merged[-1][0].kind == e.kind and e.kind in (
            "repair_task_created",
            "scheduler_continue_finished",
        ):
            first, n = merged[-1]
            # 実行の区切りは最後の結果を残す（回数はまとめる）
            keep = e if e.kind == "scheduler_continue_finished" else first
            merged[-1] = (Entry(first.at, keep.text, keep.kind), n + 1)
            continue
        merged.append((e, 1))
    lines = [
        f"{_local(e.at)} {e.text}" + (f" ×{n}" if n > 1 else "") for e, n in merged
    ]
    if len(lines) > limit:
        hidden = len(lines) - limit
        lines = [f"（それより前の {hidden} 件は省略）", *lines[-limit:]]
    return lines


def recap_needed(session: Session, project: Project, *, idle_hours: float = 12.0) -> bool:
    """しばらく動いていない案件か（戻ってきたときに経緯を短く添える）."""
    from ai_company.services.stocktake import last_activity

    now = datetime.now(UTC).replace(tzinfo=None)
    return (now - last_activity(session, project)).total_seconds() >= idle_hours * 3600
