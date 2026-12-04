"""Product-level autonomous / no-look run loop (M10)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ai_company.config import AppConfig, load_config
from ai_company.db.models import Artifact, Project, Task
from ai_company.enums import CostDecision, ProjectStatus, TaskKind, TaskStatus
from ai_company.ids import new_id
from ai_company.paths import executions_dir
from ai_company.services import runlog
from ai_company.services.audit import record_audit
from ai_company.services.cost_governor import (
    TIME_WINDOW_DEFER_REASONS,
    BudgetWindowWait,
    budget_window_wait,
    count_active_workers,
    pending_limit_raise,
)
from ai_company.services.progress import emit as progress
from ai_company.services.scheduler import SchedulerResult, run_once
from ai_company.services.secretary import exception_digest, human_summary
from ai_company.services.staffing import auto_approve_open_requests
from ai_company.services.workers import RunnerKind

TERMINAL_TASK = {
    TaskStatus.DONE,
    TaskStatus.BLOCKED,
    TaskStatus.CANCELLED,
}


@dataclass
class AutonomousResult:
    cycles: int = 0
    started_total: int = 0
    project_status: str = ""
    stopped_reason: str = ""
    release_candidate_id: str | None = None
    summaries: list[str] = field(default_factory=list)
    last_scheduler: SchedulerResult | None = None
    # Set when stopped_reason == "budget_wait" (hourly/daily window cap hit).
    budget_wait: BudgetWindowWait | None = None
    # Projects completed by a ``scheduler continue`` without ``--project``.
    completed_project_ids: list[str] = field(default_factory=list)
    # Every release candidate created in this run (``release_candidate_id`` is the last).
    release_candidate_ids: list[str] = field(default_factory=list)
    # Set when stopped_reason == "policy_denied": "<task id>: <reason>" lines.
    policy_denials: list[str] = field(default_factory=list)


# Cycles in a row where every candidate was denied by policy and nothing ran.
# Nothing can change without a person (or a supervisor) acting, so looping on is
# pure spin (live Cursor 2026-11-18: 64 cycles in ~2 s on one denied repair task).
POLICY_DEADLOCK_CYCLES = 3


def _policy_denials(session: Session, sched: SchedulerResult) -> list[str] | None:
    """Denied-only cycle with no live worker → the denial lines, else None."""
    if (
        sched.started
        or not sched.denied
        or sched.deferred
        or sched.throttled
        or count_active_workers(session)
    ):
        return None
    lines = [
        f"{d.get('task_id', '?')}: {d.get('reason', '')}"
        for d in sched.details
        if d.get("result") == "DENY"
    ]
    return lines or ["(policy denied)"]


def _policy_deadlock_progress(lines: list[str]) -> str:
    shown = "  /  ".join(lines[:3])
    return (
        f"停止  理由=権限で起動できないタスクだけが残っています（{POLICY_DEADLOCK_CYCLES}"
        f"サイクル連続）  {shown}"
    )


def _cursor_env_failure(session: Session, sched: SchedulerResult) -> str | None:
    """``error_kind`` of a run this cycle that failed for a machine-wide reason.

    A rejected login or a sandbox that cannot start fails every later task the
    same way in about a second, burning retries and cycles (owner reports
    2026-12-04). Stop on the first one and tell the person what to fix.
    """
    from ai_company.db.models import Execution
    from ai_company.services.cursor_runner import CURSOR_AUTH_ERROR, CURSOR_SANDBOX_ERROR

    for d in sched.details:
        exec_id = d.get("execution_id")
        if not exec_id:
            continue
        execution = session.get(Execution, str(exec_id))
        payload = (execution.result_json or {}) if execution is not None else {}
        kind = payload.get("error_kind")
        if kind in (CURSOR_AUTH_ERROR, CURSOR_SANDBOX_ERROR):
            return str(kind)
    return None


CURSOR_ENV_STOP_MESSAGES = {
    "cursor_auth": (
        "停止  理由=Cursorの認証エラー（APIキーが無効、またはログイン切れ）。"
        "`agent login` でログインし直すか、"
        "CURSOR_API_KEY を有効なキーに替えて（または外して）から、"
        "`ai-company doctor` で確認して再開してください"
    ),
    "cursor_sandbox": (
        "停止  理由=この PC では Cursor のサンドボックスが起動できません"
        "（AppArmor などの設定）。下の案内に従って直し、"
        "`ai-company doctor` で確認して再開してください"
    ),
}


def _stall_cycles(cfg: AppConfig) -> int:
    """Idle cycles in a row before ``run_autonomous`` gives up as "stalled".

    Waiting head briefs / attendance reviews fall back to templates after their
    ``max_wait_cycles``; that must happen before the loop concludes nothing moves.
    """
    meeting = cfg.settings.executive_meeting
    return (
        max(meeting.head_llm.max_wait_cycles, meeting.attendance_review.max_wait_cycles) + 2
    )


def _time_window_stall(
    session: Session, sched: SchedulerResult, cfg: AppConfig
) -> BudgetWindowWait | None:
    """Nothing started and every deferral was a rolling-window cap.

    Retrying in the same window only re-defers (DEFERRED_BUDGET is revived to
    READY every cycle), so the loop would spin until max_cycles. Detect it and
    let the caller stop with "budget_wait".
    """
    if sched.started > 0 or sched.deferred == 0:
        return None
    reasons = [
        str(d.get("reason") or "")
        for d in sched.details
        if d.get("result") in {CostDecision.DEFER, CostDecision.DEFER.value}
    ]
    if not reasons or any(r not in TIME_WINDOW_DEFER_REASONS for r in reasons):
        return None
    # Mirror evaluate's cost check (spent + estimate > cap) with the cheapest
    # deferred task, so a cost-cap DEFER below the raw cap is still detected.
    deferred_ids = [
        str(d.get("task_id"))
        for d in sched.details
        if d.get("result") in {CostDecision.DEFER, CostDecision.DEFER.value}
        and d.get("task_id")
    ]
    costs = [
        float(t.estimated_cost or 0.0)
        for t in (session.get(Task, tid) for tid in deferred_ids)
        if t is not None
    ]
    wait = budget_window_wait(session, config=cfg, next_cost=min(costs) if costs else 0.0)
    if wait is None:  # window moved on between evaluate and now — keep going
        return None
    return wait


def _budget_wait_progress(wait: BudgetWindowWait) -> str:
    mins = wait.wait_minutes()
    eta = (
        f"約{mins}分後（{wait.resume_at_local_text()} 頃）に再開可"
        if mins is not None
        else "再開時刻は不明"
    )
    return (
        f"停止  理由=予算待ち・{wait.reason_ja}（{wait.used:g}/{wait.limit:g}）  {eta}"
    )


def _implementation_tasks(session: Session, project_id: str) -> list[Task]:
    return list(
        session.scalars(
            select(Task).where(
                Task.project_id == project_id,
                Task.kind.in_((TaskKind.IMPLEMENTATION, "implementation")),
            )
        ).all()
    )


def _project_complete(session: Session, project_id: str) -> bool:
    from ai_company.services.closure_loops import (
        all_implementation_done,
        closure_loops_finished,
    )

    if not all_implementation_done(session, project_id):
        return False
    if _open_document_work(session, project_id):
        # 部門作業（社長回答による改訂を含む）・部長所見が残っていれば未完了 (H-1)
        return False
    if not closure_loops_finished(session, project_id):
        return False
    # 社長への確認事項（価格・法務の最終確認など）が未回答ならリリース可にしない
    from ai_company.services.meeting_questions import decisions_pending

    return not decisions_pending(session, project_id)


def _midpoint_hold(session: Session, project_id: str, cfg: AppConfig) -> bool:
    from ai_company.services.midpoint import midpoint_hold

    return midpoint_hold(session, project_id, cfg)


def _awaiting_decision(session: Session, project_id: str | None) -> bool:
    """Nothing left to run; only the president's answers hold the release."""
    if not project_id:
        return any(
            _awaiting_decision(session, p.id)
            for p in session.scalars(
                select(Project).where(Project.status == ProjectStatus.ACTIVE)
            ).all()
        )
    from ai_company.services.delivery_state import project_delivery_phase

    return project_delivery_phase(session, session.get(Project, project_id)) == (
        "awaiting_decision"
    )


_DOCUMENT_WORK_KINDS = ("department_work", "head_brief", "attendance_review", "org_design")


def _open_document_work(session: Session, project_id: str) -> int:
    """Open (not DONE / CANCELLED) department_work / head_brief / attendance_review tasks."""
    return int(
        session.scalar(
            select(func.count())
            .select_from(Task)
            .where(
                Task.project_id == project_id,
                Task.kind.in_(_DOCUMENT_WORK_KINDS),
                Task.status.not_in((TaskStatus.DONE, TaskStatus.CANCELLED)),
            )
        )
        or 0
    )


def _active_project_count(session: Session) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(Project)
            .where(Project.status == ProjectStatus.ACTIVE)
        )
        or 0
    )


def _record_release(result: AutonomousResult, art_id: str) -> None:
    """Keep every release candidate made in this run (L-1), latest last."""
    result.release_candidate_id = art_id
    if art_id not in result.release_candidate_ids:
        result.release_candidate_ids.append(art_id)


def _has_blocking_exception(session: Session, project_id: str) -> bool:
    blocked = int(
        session.scalar(
            select(func.count())
            .select_from(Task)
            .where(Task.project_id == project_id, Task.status == TaskStatus.BLOCKED)
        )
        or 0
    )
    return blocked > 0


def _idle(session: Session, project_id: str) -> bool:
    """No READY/RUNNING work left for the project (and dependents)."""
    active = int(
        session.scalar(
            select(func.count())
            .select_from(Task)
            .where(
                Task.project_id == project_id,
                Task.status.in_(
                    (
                        TaskStatus.READY,
                        TaskStatus.RUNNING,
                        TaskStatus.WAITING,
                        TaskStatus.REVIEW_REQUIRED,
                        TaskStatus.FAILED,
                    )
                ),
            )
        )
        or 0
    )
    return active == 0


def create_release_candidate(
    session: Session, *, project: Project
) -> Artifact:
    from ai_company.config import load_config
    from ai_company.services.closure_loops import CLOSURE_KINDS, closure_loops_finished
    from ai_company.services.policy import policy_snapshot
    from ai_company.services.project_dirs import sub_dir
    from ai_company.services.secretary import project_delivery_phase

    out_dir = sub_dir(
        project.id, "release", fallback=executions_dir() / "release_candidates"
    )
    path = out_dir / f"{project.id}.md"
    summary = human_summary(session, project_id=project.id)
    digest = exception_digest(session, project_id=project.id)
    cfg = load_config()
    phase = project_delivery_phase(session, project)
    closure_ok = closure_loops_finished(session, project.id, config=cfg)
    closure_rows = list(
        session.scalars(
            select(Task).where(
                Task.project_id == project.id,
                Task.kind.in_(tuple(CLOSURE_KINDS)),
            )
        ).all()
    )
    clear_list = [
        f"- [{t.status}] {t.kind}: {t.title}"
        for t in closure_rows
        if t.status == TaskStatus.DONE
    ]
    demo_tasks = list(
        session.scalars(
            select(Task).where(
                Task.project_id == project.id,
                Task.title.like("%デモ%"),
            )
        ).all()
    )
    demo_ok = bool(demo_tasks) and all(t.status == TaskStatus.DONE for t in demo_tasks)
    from ai_company.services.dynamic_org import org_chart_lines, project_has_dynamic_org

    dynamic = project_has_dynamic_org(session, project.id)
    org_lines = org_chart_lines(project.id) if dynamic else []
    phase_mark = "[x]" if phase == "release_ready" else "[ ]"
    from ai_company.services.meeting_questions import (
        numbered_meeting_questions,
        resolved_meeting_questions,
    )

    open_q = numbered_meeting_questions(session, project.id)
    answered = len(resolved_meeting_questions(session, project.id))
    checklist = [
        f"- {phase_mark} 進行フェーズ: {phase}",
        f"- {'[x]' if closure_ok else '[ ]'} 自問ループ完了",
        f"- {'[ ]' if open_q else '[x]'} 社長への確認事項: 回答済み {answered} 件"
        + (f"・未回答 {len(open_q)} 件" if open_q else ""),
        f"- [x] 出荷ポリシー: {policy_snapshot(cfg)}",
    ]
    if dynamic:
        # 動的組織: 管理者デモの型は無い。組織設計で起票した作業の完了で見る
        from ai_company.services.closure_loops import all_implementation_done

        work_ok = all_implementation_done(session, project.id)
        checklist.append(
            f"- {'[x]' if work_ok else '[ ]'} 組織設計で立ち上げた部・課の作業がすべて検証済み"
        )
    else:
        checklist += [
            f"- {'[x]' if demo_ok else '[ ]'} 管理者デモシナリオ通過"
            + (f"（{len(demo_tasks)} tasks）" if demo_tasks else "（デモタスク未作成）"),
            "- [ ] 営業／保守資料パス（あれば）",
        ]
    # Attach recent validation evidence paths / execution ids
    from ai_company.db.models import Execution, ValidationResult

    evidence_lines: list[str] = []
    for vr in session.scalars(
        select(ValidationResult)
        .join(Task, Task.id == ValidationResult.task_id)
        .where(Task.project_id == project.id)
        .limit(30)
    ).all():
        n_findings = len(vr.findings or [])
        evidence_lines.append(
            f"- {vr.review_type}:{vr.verdict} exec={vr.execution_id} "
            f"findings={n_findings}"
        )
    execs = list(
        session.scalars(
            select(Execution)
            .join(Task, Task.id == Execution.task_id)
            .where(Task.project_id == project.id)
            .order_by(Execution.started_at.desc())
            .limit(10)
        ).all()
    )
    commit_lines = []
    for e in execs:
        rj = e.result_json or {}
        if rj.get("commit"):
            commit_lines.append(f"- {e.id}: {rj.get('commit')}")
        ev = rj.get("evidence") or {}
        if isinstance(ev, dict) and ev.get("baseline_ref"):
            commit_lines.append(f"- {e.id} baseline={ev.get('baseline_ref')}")
    body = (
        f"# Release Candidate\n\n"
        f"Project: {project.id} — {project.name}\n\n"
        f"Goal: {project.goal}\n\n"
        f"## Checklist\n\n" + "\n".join(checklist) + "\n\n"
        + (
            "## 組織（この案件のために立ち上げ、完了で解散）\n\n"
            + "\n".join(org_lines)
            + "\n\n"
            if org_lines
            else ""
        )
        + "## Closure CLEAR\n\n"
        + ("\n".join(clear_list) if clear_list else "(none)")
        + "\n\n"
        "## Validation Evidence\n\n"
        + ("\n".join(evidence_lines) if evidence_lines else "(none)")
        + "\n\n"
        "## Commits / baselines\n\n"
        + ("\n".join(commit_lines) if commit_lines else "(none)")
        + "\n\n"
        f"## Summary\n\n{summary}\n\n"
        f"## Exceptions\n\n{digest}\n"
    )
    path.write_text(body, encoding="utf-8")
    art = Artifact(
        id=new_id("ART"),
        project_id=project.id,
        task_id=None,
        kind="release_candidate",
        path=str(path),
        metadata_json={
            "goal": project.goal,
            "phase": phase,
            "closure_finished": closure_ok,
            "policy": policy_snapshot(cfg),
            "checklist": checklist,
        },
    )
    session.add(art)
    session.flush()
    record_audit(
        session,
        event_type="release_candidate_created",
        actor_type="system",
        actor_id="autonomous",
        target_type="artifact",
        target_id=art.id,
        metadata={"project_id": project.id, "path": str(path), "phase": phase},
    )
    if dynamic:
        # 案件の完了で組織を解散し、構成と結果を記録する（次の組織設計の参考）
        from ai_company.services.dynamic_org import dissolve_project_org
        from ai_company.services.org_design import project_deliverable_type

        dissolve_project_org(
            session,
            project_id=project.id,
            deliverable_type=project_deliverable_type(session, project.id),
        )
    from ai_company.services.project_dirs import export_project

    try:
        export_project(session, project.id)  # 案件フォルダの project.json を最新に
    except Exception:  # the release must not fail on the export copy
        pass
    try:
        from ai_company.services.completion_report import write_completion_report

        write_completion_report(session, project.id)  # 社長向けの 1 枚
    except Exception:  # the release must not fail on the report
        pass
    return art


def _progress_snapshot(session: Session, project_id: str) -> str:
    counts: dict[str, int] = {str(s): 0 for s in (
        TaskStatus.DONE,
        TaskStatus.READY,
        TaskStatus.WAITING,
        TaskStatus.RUNNING,
        TaskStatus.REVIEW_REQUIRED,
        TaskStatus.BLOCKED,
        TaskStatus.FAILED,
    )}
    rows = session.execute(
        select(Task.status, func.count())
        .where(Task.project_id == project_id)
        .group_by(Task.status)
    ).all()
    for status, n in rows:
        counts[str(status)] = int(n)
    return (
        f"完了={counts.get(str(TaskStatus.DONE), 0)} "
        f"実行待ち={counts.get(str(TaskStatus.READY), 0)} "
        f"依存待ち={counts.get(str(TaskStatus.WAITING), 0)} "
        f"実行中={counts.get(str(TaskStatus.RUNNING), 0)} "
        f"検証待ち={counts.get(str(TaskStatus.REVIEW_REQUIRED), 0)} "
        f"停止={counts.get(str(TaskStatus.BLOCKED), 0)} "
        f"失敗={counts.get(str(TaskStatus.FAILED), 0)}"
    )


def _pending_approvals(session: Session) -> int:
    from ai_company.db.models import Approval

    return int(
        session.scalar(
            select(func.count())
            .select_from(Approval)
            .where(Approval.status == "PENDING")
        )
        or 0
    )


def _has_runnable_work(session: Session, project_id: str | None = None) -> bool:
    """READY / RUNNING / DEFERRED_BUDGET (reviveable) remain."""
    stmt = select(func.count()).select_from(Task).where(
        Task.status.in_(
            (
                TaskStatus.READY,
                TaskStatus.RUNNING,
                TaskStatus.DEFERRED_BUDGET,
            )
        )
    )
    if project_id:
        stmt = stmt.where(Task.project_id == project_id)
    return int(session.scalar(stmt) or 0) > 0


def _has_ready_or_running(session: Session, project_id: str) -> bool:
    """READY / RUNNING left in the project.

    Unlike ``_has_runnable_work`` this leaves out DEFERRED_BUDGET: a deferral that
    can clear is revived to READY at the start of every cycle, so one still
    deferred here is held by a sticky stop (circuit breaker, hard cap).
    """
    n = session.scalar(
        select(func.count())
        .select_from(Task)
        .where(
            Task.project_id == project_id,
            Task.status.in_((TaskStatus.READY, TaskStatus.RUNNING)),
        )
    )
    return int(n or 0) > 0


def _complete_finished_projects(session: Session, result: AutonomousResult) -> list[str]:
    """Mark every ACTIVE project whose completion conditions hold as DONE.

    Used when ``scheduler continue`` runs without ``--project`` (all projects):
    previously only the ``--project`` path created the release candidate, so a
    project resumed from "予算待ち" by the guidance stayed ACTIVE forever.
    Returns the ids of the projects completed in this call.
    """
    done: list[str] = []
    for project in session.scalars(
        select(Project)
        .where(Project.status == ProjectStatus.ACTIVE)
        .order_by(Project.created_at.asc())
    ).all():
        if not _project_complete(session, project.id):
            continue
        project.status = ProjectStatus.DONE
        session.flush()
        art = create_release_candidate(session, project=project)
        _record_release(result, art.id)
        result.completed_project_ids.append(project.id)
        done.append(project.id)
    return done


def _no_project_stop_reason(session: Session) -> str:
    """After completing projects without ``--project`` and nothing is runnable:
    "all done" only if no ACTIVE project is left, else idle_incomplete (M-1)."""
    if not _active_project_count(session):
        return "all_implementation_done"
    return "awaiting_decision" if _awaiting_decision(session, None) else "idle_incomplete"


def _no_project_stop_progress(session: Session, result: AutonomousResult) -> str:
    remaining = _active_project_count(session)
    done = len(result.completed_project_ids)
    if remaining:
        return (
            f"継続実行停止  理由=完了 {done} 件、未完了 {remaining} 件"
            "（実行できるタスクがない案件あり）"
        )
    return f"継続実行完了  理由=完了条件を満たした案件を完了処理（{done} 件）"


def _start_tracker(session: Session, project_id: str | None) -> Any:
    """節目の報告の基準を取る（案件を指定した実行だけ）."""
    if not project_id:
        return None
    from ai_company.services.milestones import MilestoneTracker

    tracker = MilestoneTracker(project_id)
    tracker.update(session)
    return tracker


def _announce_milestones(session: Session, tracker: Any) -> None:
    if tracker is None:
        return
    from ai_company.services.milestones import announce_lines

    announce_lines(tracker.update(session))


def continue_until_gate(
    session: Session,
    *,
    project_id: str | None = None,
    max_cycles: int = 200,
    runner: RunnerKind = "mock",
    mock_succeed: bool = True,
    config: AppConfig | None = None,
) -> AutonomousResult:
    """
    Keep calling Scheduler until a human gate, idle, or max cycles.

    Humans are NOT asked to re-run after THROTTLE / partial cycles —
    only when BLOCKED / pending approval / truly idle.
    """
    cfg = config or load_config()
    result = AutonomousResult()
    auto_approve_open_requests(session, project_id=project_id, config=cfg)
    from ai_company.services.escalation import recover_orphaned_blocked_to_manager
    from ai_company.ui_ja import runner_ja

    recovered = recover_orphaned_blocked_to_manager(
        session, project_id=project_id, config=cfg
    )
    progress(
        f"継続実行を開始  実行方式={runner_ja(runner)}  最大サイクル={max_cycles}"
        + (f"  案件={project_id}" if project_id else "")
        + (f"  孤児回収={len(recovered)}" if recovered else "")
    )

    denied_streak = 0
    tracker = _start_tracker(session, project_id)
    for cycle in range(1, max_cycles + 1):
        session.commit()  # 前のサイクルまでを確定（別の画面から見える・中断しても残る）
        result.cycles = cycle

        if project_id and _midpoint_hold(session, project_id, cfg):
            result.stopped_reason = "awaiting_decision"
            progress("継続実行停止  理由=中間報告（社長に途中の成果物の確認をお願いしています）")
            break

        if _pending_approvals(session) > 0 or (
            project_id and _has_blocking_exception(session, project_id)
        ) or (
            not project_id
            and int(
                session.scalar(
                    select(func.count())
                    .select_from(Task)
                    .where(Task.status == TaskStatus.BLOCKED)
                )
                or 0
            )
            > 0
        ):
            result.stopped_reason = "blocked_exception"
            progress("継続実行停止  理由=人間の承認／停止タスクあり")
            break

        if project_id and _project_complete(session, project_id):
            project = session.get(Project, project_id)
            if project is not None:
                project.status = ProjectStatus.DONE
                session.flush()
                art = create_release_candidate(session, project=project)
                _record_release(result, art.id)
            result.stopped_reason = "all_implementation_done"
            progress("継続実行完了  理由=実装タスクすべて完了")
            break

        # No --project: finish every ACTIVE project that is complete (N-1);
        # stop only when nothing runnable is left anywhere.
        if not project_id and _complete_finished_projects(session, result):
            # Stop here only when no ACTIVE project is left. Otherwise run the
            # scheduler: it spawns the next closure phase of the other projects
            # (M-1: stopping early left them ACTIVE with "実装完了").
            if not _has_runnable_work(session, None) and not _active_project_count(session):
                result.stopped_reason = _no_project_stop_reason(session)
                progress(_no_project_stop_progress(session, result))
                break

        snap = (
            _progress_snapshot(session, project_id)
            if project_id
            else "（全案件）"
        )
        progress(f"サイクル {cycle}/{max_cycles}  {snap}")
        sched = run_once(
            session,
            config=cfg,
            mock_succeed=mock_succeed,
            runner=runner,
            max_to_start=cfg.settings.scheduler.max_concurrent_workers,
            project_id=project_id,
        )
        result.last_scheduler = sched
        _announce_milestones(session, tracker)
        result.started_total += sched.started
        runlog.log_cycle(f"サイクル {cycle}", sched.details)
        progress(
            f"サイクル {cycle} 結果  開始={sched.started} 拒否={sched.denied} "
            f"延期={sched.deferred} 抑制={sched.throttled}"
        )

        env_failure = _cursor_env_failure(session, sched)
        if env_failure is not None:
            result.stopped_reason = env_failure
            progress("継続実行" + CURSOR_ENV_STOP_MESSAGES[env_failure])
            break

        # After a cycle: stop only for human gates or no runnable work
        if _pending_approvals(session) > 0:
            result.stopped_reason = "blocked_exception"
            progress("継続実行停止  理由=人間の承認が必要")
            break

        if project_id and _has_blocking_exception(session, project_id):
            result.stopped_reason = "blocked_exception"
            progress("継続実行停止  理由=停止タスクあり（要判断）")
            break

        if not project_id:
            blocked_n = int(
                session.scalar(
                    select(func.count())
                    .select_from(Task)
                    .where(Task.status == TaskStatus.BLOCKED)
                )
                or 0
            )
            if blocked_n > 0:
                result.stopped_reason = "blocked_exception"
                progress("継続実行停止  理由=停止タスクあり（要判断）")
                break

        wait = _time_window_stall(session, sched, cfg)
        if wait is not None:
            result.stopped_reason = "budget_wait"
            result.budget_wait = wait
            progress("継続実行" + _budget_wait_progress(wait))
            break

        if sched.started == 0 and not _has_runnable_work(session, project_id):
            if project_id and _project_complete(session, project_id):
                project = session.get(Project, project_id)
                if project is not None:
                    project.status = ProjectStatus.DONE
                    session.flush()
                    art = create_release_candidate(session, project=project)
                    _record_release(result, art.id)
                result.stopped_reason = "all_implementation_done"
                progress("継続実行完了  理由=実装タスクすべて完了")
            elif not project_id and _complete_finished_projects(session, result):
                result.stopped_reason = _no_project_stop_reason(session)
                progress(_no_project_stop_progress(session, result))
            elif _awaiting_decision(session, project_id):
                result.stopped_reason = "awaiting_decision"
                progress("継続実行停止  理由=社長の回答待ち（会議の確認事項が未回答）")
            else:
                result.stopped_reason = "idle_incomplete"
                progress("継続実行停止  理由=実行できるタスクがない")
            break

        denials = _policy_denials(session, sched)
        denied_streak = denied_streak + 1 if denials else 0
        if denials and denied_streak >= POLICY_DEADLOCK_CYCLES:
            result.stopped_reason = "policy_denied"
            result.policy_denials = denials
            progress("継続実行" + _policy_deadlock_progress(denials))
            break

        # started==0 but READY remains (e.g. all THROTTLE) → keep looping
        if sched.started == 0 and sched.throttled > 0:
            progress("同時起動上限のため次サイクルへ（人の操作は不要）")
            continue

        if cycle == max_cycles:
            result.stopped_reason = "max_cycles"
            progress("継続実行停止  理由=最大サイクル到達")
    else:
        result.stopped_reason = result.stopped_reason or "max_cycles"
    _announce_milestones(session, tracker)

    if project_id:
        project = session.get(Project, project_id)
        if project is not None:
            result.project_status = project.status
        result.summaries.append(human_summary(session, project_id=project_id))

    record_audit(
        session,
        event_type="scheduler_continue_finished",
        actor_type="system",
        actor_id="scheduler",
        target_type="project" if project_id else "system",
        target_id=project_id or "all",
        metadata={
            "cycles": result.cycles,
            "started_total": result.started_total,
            "stopped_reason": result.stopped_reason,
            "budget_wait": (
                {
                    "reason": result.budget_wait.reason,
                    "resume_at": (
                        result.budget_wait.resume_at.isoformat()
                        if result.budget_wait.resume_at
                        else None
                    ),
                }
                if result.budget_wait
                else None
            ),
        },
    )
    return result


def run_autonomous(
    session: Session,
    *,
    project_id: str,
    max_cycles: int = 40,
    runner: RunnerKind = "mock",
    mock_succeed: bool = True,
    config: AppConfig | None = None,
) -> AutonomousResult:
    """
    Drive Scheduler until implementation tasks are DONE, blocked, or idle.

    Humans are not required to open each Task; they get summaries + exceptions.
    """
    cfg = config or load_config()
    project = session.get(Project, project_id)
    if project is None:
        raise ValueError(f"Project not found: {project_id}")

    result = AutonomousResult(project_status=project.status)
    auto_approve_open_requests(session, project_id=project_id, config=cfg)
    from ai_company.services.escalation import recover_orphaned_blocked_to_manager
    from ai_company.ui_ja import runner_ja

    recovered = recover_orphaned_blocked_to_manager(
        session, project_id=project_id, config=cfg
    )

    progress(
        f"自動実行を開始  案件={project_id}  実行方式={runner_ja(runner)}  "
        f"最大サイクル={max_cycles}  {_progress_snapshot(session, project_id)}"
        + (f"  孤児回収={len(recovered)}" if recovered else "")
    )

    denied_streak = 0
    stall_streak = 0
    stall_limit = _stall_cycles(cfg)
    tracker = _start_tracker(session, project_id)
    for cycle in range(1, max_cycles + 1):
        session.commit()  # 前のサイクルまでを確定（別の画面から見える・中断しても残る）
        result.cycles = cycle
        # A rejected/reconsidered old approval must not leave the company idle.
        # Give such work back to its nearest AI supervisor before considering a stop.
        recover_orphaned_blocked_to_manager(
            session, project_id=project_id, config=cfg
        )
        if _midpoint_hold(session, project_id, cfg):
            result.project_status = project.status
            result.stopped_reason = "awaiting_decision"
            progress("自動実行停止  理由=中間報告（社長に途中の成果物の確認をお願いしています）")
            break
        if _project_complete(session, project_id):
            project.status = ProjectStatus.DONE
            session.flush()
            art = create_release_candidate(session, project=project)
            _record_release(result, art.id)
            result.project_status = project.status
            result.stopped_reason = "all_implementation_done"
            result.summaries.append(human_summary(session, project_id=project_id))
            progress(f"自動実行完了  理由=実装タスクすべて完了  候補={art.id}")
            break

        if _has_blocking_exception(session, project_id):
            result.project_status = project.status
            result.stopped_reason = "blocked_exception"
            result.summaries.append(exception_digest(session, project_id=project_id))
            progress("自動実行停止  理由=停止タスクあり（要判断）")
            progress(
                "次は `ai-company status` か、表示された承認 resolve 手順を確認してください"
            )
            break

        progress(
            f"サイクル {cycle}/{max_cycles}  {_progress_snapshot(session, project_id)}"
        )
        sched = run_once(
            session,
            config=cfg,
            mock_succeed=mock_succeed,
            runner=runner,
            max_to_start=cfg.settings.scheduler.max_concurrent_workers,
            project_id=project_id,
        )
        result.last_scheduler = sched
        _announce_milestones(session, tracker)
        result.started_total += sched.started
        runlog.log_cycle(f"サイクル {cycle}", sched.details)
        progress(
            f"サイクル {cycle} 結果  開始={sched.started} 拒否={sched.denied} "
            f"延期={sched.deferred} 抑制={sched.throttled}  "
            f"{_progress_snapshot(session, project_id)}"
        )

        env_failure = _cursor_env_failure(session, sched)
        if env_failure is not None:
            result.stopped_reason = env_failure
            result.project_status = project.status
            result.summaries.append(human_summary(session, project_id=project_id))
            progress("自動実行" + CURSOR_ENV_STOP_MESSAGES[env_failure])
            break

        if pending_limit_raise(session, project_id) is not None:
            result.stopped_reason = "run_limit"
            result.project_status = project.status
            result.summaries.append(human_summary(session, project_id=project_id))
            progress(
                "自動実行停止  理由=暴走止め（この案件の起動回数の上限）。"
                "社長の承認で上限を引き上げて再開できます"
            )
            break

        wait = _time_window_stall(session, sched, cfg)
        if wait is not None:
            result.stopped_reason = "budget_wait"
            result.budget_wait = wait
            result.project_status = project.status
            result.summaries.append(human_summary(session, project_id=project_id))
            progress("自動実行" + _budget_wait_progress(wait))
            break

        denials = _policy_denials(session, sched)
        denied_streak = denied_streak + 1 if denials else 0
        if denials and denied_streak >= POLICY_DEADLOCK_CYCLES:
            result.stopped_reason = "policy_denied"
            result.policy_denials = denials
            result.project_status = project.status
            result.summaries.append(exception_digest(session, project_id=project_id))
            progress("自動実行" + _policy_deadlock_progress(denials))
            break

        if sched.started == 0 and _idle(session, project_id):
            if _project_complete(session, project_id):
                project.status = ProjectStatus.DONE
                session.flush()
                art = create_release_candidate(session, project=project)
                _record_release(result, art.id)
                result.stopped_reason = "all_implementation_done"
                progress(f"自動実行完了  理由=実装タスクすべて完了  候補={art.id}")
            elif _awaiting_decision(session, project_id):
                result.stopped_reason = "awaiting_decision"
                progress("自動実行停止  理由=社長の回答待ち（会議の確認事項が未回答）")
            else:
                result.stopped_reason = "idle_incomplete"
                progress("自動実行停止  理由=実行できるタスクがない（未完了）")
            result.project_status = project.status
            result.summaries.append(human_summary(session, project_id=project_id))
            break

        # Nothing ran and nothing can run: what is left only waits on work that
        # failed (or on a person). Give waiting head briefs / attendance reviews
        # their fallback cycles, then stop instead of spinning to max_cycles.
        if (
            sched.started == 0
            and sched.deferred == 0
            and not _has_ready_or_running(session, project_id)
            and _pending_approvals(session) == 0
        ):
            stall_streak += 1
        else:
            stall_streak = 0
        if stall_streak >= stall_limit:
            result.stopped_reason = "stalled"
            result.project_status = project.status
            result.summaries.append(human_summary(session, project_id=project_id))
            progress(
                "自動実行停止  理由=失敗したタスク（または安全装置で止まったタスク）の後ろで"
                "待っているタスクしか残っていません"
                f"（{stall_limit}サイクル連続で起動なし）"
            )
            break

        if cycle == max_cycles:
            result.stopped_reason = "max_cycles"
            result.project_status = project.status
            result.summaries.append(exception_digest(session, project_id=project_id))
            progress("自動実行停止  理由=最大サイクル到達")
    else:
        result.stopped_reason = result.stopped_reason or "max_cycles"
    _announce_milestones(session, tracker)

    record_audit(
        session,
        event_type="autonomous_run_finished",
        actor_type="system",
        actor_id="autonomous",
        target_type="project",
        target_id=project_id,
        metadata={
            "cycles": result.cycles,
            "started_total": result.started_total,
            "stopped_reason": result.stopped_reason,
            "release_candidate_id": result.release_candidate_id,
            "release_candidate_ids": result.release_candidate_ids,
            "completed_project_ids": result.completed_project_ids,
            "budget_wait_reason": result.budget_wait.reason if result.budget_wait else None,
        },
    )
    return result
