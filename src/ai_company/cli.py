"""ai-company CLI."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table
from typer.core import TyperGroup

from ai_company.config import clear_config_cache, load_config
from ai_company.db import init_db, reset_engine, session_scope
from ai_company.paths import data_dir, db_path, executions_dir
from ai_company.roles import org_chart_text
from ai_company.services.approval_flow import (
    run_interactive_approval_session,
    should_run_interactive,
)
from ai_company.services.audit import list_audit_events
from ai_company.services.cleanup import run_cleanup
from ai_company.services.cost_governor import get_budget_snapshot
from ai_company.services.debug_trace import (
    debug_enabled,
    stuck_trace,
    task_trace,
)
from ai_company.services.escalation import list_approvals, resolve_approval
from ai_company.services.redact import single_line
from ai_company.services.scheduler import run_once
from ai_company.services.secretary import (
    human_next_actions,
    human_summary,
    list_staffing,
    start_goal,
)
from ai_company.services.tasks import create_project, create_task, list_tasks
from ai_company.services.validation import validation_status
from ai_company.services.workers import list_workers


class _CompanyGroup(TyperGroup):
    """``ai-company "依頼文"`` → ``ai-company 依頼 "依頼文"``.

    Only text with a space or a non-ASCII character becomes a request, so a
    mistyped command name (``ai-company statsu``) still errors instead of
    starting a real run.
    """

    def parse_args(self, ctx: Any, args: list[str]) -> list[str]:
        if args and args[0] not in self.commands and _looks_like_request(args[0]):
            from ai_company.services.secretary_answers import looks_like_question

            # 質問らしい文（「いま何が止まってる？」）は記録から答える。Worker は起動しない
            args = ["ask" if looks_like_question(args[0]) else "依頼", *args]
        return super().parse_args(ctx, args)


def _looks_like_request(text: str) -> bool:
    if text.startswith("-"):
        return False
    return any(ch.isspace() or ord(ch) > 127 for ch in text)


app = typer.Typer(
    name="ai-company",
    help=(
        "AI の会社。引数なしで起動すると秘書との対話が始まります。"
        "短いコマンド: ai-company \"依頼文\" / 続き / 回答 <番号> \"回答\" / 状況"
    ),
    cls=_CompanyGroup,
    no_args_is_help=False,
)


@app.callback(invoke_without_command=True)
def _root(ctx: typer.Context) -> None:
    """引数なし: 秘書との対話（何をしたいかを秘書が聴く）."""
    if ctx.invoked_subcommand is None:
        from ai_company.secretary_console import run_console

        run_console()
project_app = typer.Typer(help="Project commands")
task_app = typer.Typer(help="Task commands")
scheduler_app = typer.Typer(help="Scheduler commands")
worker_app = typer.Typer(help="Worker commands")
budget_app = typer.Typer(help="Budget commands")
audit_app = typer.Typer(help="Audit commands")
staffing_app = typer.Typer(help="Staffing request commands")
approval_app = typer.Typer(help="Human approval / escalation commands")

app.add_typer(project_app, name="project")
app.add_typer(task_app, name="task")
app.add_typer(scheduler_app, name="scheduler")
app.add_typer(worker_app, name="worker")
app.add_typer(budget_app, name="budget")
app.add_typer(audit_app, name="audit")
app.add_typer(staffing_app, name="staffing")
app.add_typer(approval_app, name="approval")

console = Console()

LOG_HELP = "デバッグ用の実行ログを .ai_company/logs/ に保存する（環境・Cursor の出力・判断理由）"
LOG_FILE_HELP = "実行ログの保存先ファイル（指定すると --log も有効）"


@contextmanager
def _run_log(command: str, *, enabled: bool, log_file: str | None) -> Iterator[None]:
    """``--log`` / ``--log-file``: write a redacted debug log of this run.

    The log gets the environment header, every progress line, each Cursor run
    (command, exit code, stderr, stdout head), each cycle's decisions, the
    screen output and, if the command crashes, the traceback.
    """
    if not (enabled or log_file):
        yield
        return
    import traceback

    from ai_company.services import runlog

    path = runlog.open_log(
        Path(log_file) if log_file else runlog.default_log_path(command), command=command
    )
    console.print(f"[dim]実行ログ: {escape(str(path))}[/dim]")
    was_recording = console.record
    console.record = True
    try:
        yield
    except BaseException as exc:
        runlog.block("例外", "".join(traceback.format_exception(exc)))
        raise
    finally:
        runlog.block("画面出力", console.export_text(clear=True))
        console.record = was_recording
        runlog.log("終了")
        runlog.close_log()
        console.print(f"[dim]実行ログを保存しました: {escape(str(path))}[/dim]")


def _apply_delivery_mode_override(mode: str) -> None:
    """Patch validation.yaml in the active config dir for this process."""
    import yaml

    from ai_company.paths import config_dir

    mode_l = mode.strip().lower()
    if mode_l not in {"strict", "ship_first", "prototype", "balanced"}:
        raise typer.BadParameter("delivery-mode must be strict|ship_first|prototype|balanced")
    path = config_dir() / "validation.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    judge = data.setdefault("judge", {})
    repair = data.setdefault("repair_loop", {})
    if mode_l in {"ship_first", "prototype"}:
        judge["delivery_mode"] = "ship_first"
        judge["release_policy"] = "prototype"
        repair["auto_fire_stubborn_supervisor"] = mode_l == "prototype"
    elif mode_l == "balanced":
        judge["delivery_mode"] = "strict"
        judge["release_policy"] = "balanced"
        repair["auto_fire_stubborn_supervisor"] = False
    else:
        judge["delivery_mode"] = "strict"
        judge["release_policy"] = "strict"
        repair["auto_fire_stubborn_supervisor"] = False
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    clear_config_cache()


def ensure_runtime_ready() -> None:
    """Create local data/DB if missing so `start` works without a prior `init`."""
    clear_config_cache()
    data_dir().mkdir(parents=True, exist_ok=True)
    executions_dir().mkdir(parents=True, exist_ok=True)
    reset_engine()
    init_db()


@app.command("init")
def init_cmd() -> None:
    """Initialize local data directory, SQLite schema, and verify config."""
    ensure_runtime_ready()
    cfg = load_config()
    console.print(f"[green]Initialized[/green] project: {Path.cwd().resolve()}")
    console.print(f"Data dir: {data_dir()}")
    console.print(f"DB: {db_path()}")
    console.print(f"delivery_mode: {cfg.judge.delivery_mode}")


@app.command("doctor")
def doctor_cmd(
    workspace: str | None = typer.Option(
        None, "--workspace", help="Workspace to diagnose (default: cwd)"
    ),
    json_out: bool = typer.Option(False, "--json", help="Machine-readable JSON"),
) -> None:
    """Side-effect free preflight checks (PASS/WARN/FAIL + fix hints)."""
    from ai_company.services.doctor import report_to_dict, run_doctor

    ws = Path(workspace).resolve() if workspace else Path.cwd()
    report = run_doctor(workspace=ws)
    if json_out:
        import json

        console.print_json(json.dumps(report_to_dict(report), ensure_ascii=False))
    else:
        table = Table(title="ai-company doctor")
        table.add_column("Check")
        table.add_column("Status")
        table.add_column("Detail")
        table.add_column("Fix")
        for c in report.checks:
            color = {"PASS": "green", "WARN": "yellow", "FAIL": "red"}.get(c.status, "white")
            table.add_row(c.name, f"[{color}]{c.status}[/{color}]", c.detail, c.fix or "")
        console.print(table)
        if report.ok:
            console.print("[green]doctor: OK (no FAIL)[/green]")
        else:
            console.print("[red]doctor: FAIL — fix items above before live Cursor runs[/red]")
            raise typer.Exit(code=1)


@app.command("db-backup")
def db_backup_cmd(
    dest_dir: str | None = typer.Option(
        None, "--dest-dir", help="Backup directory (default: data/backups)"
    ),
) -> None:
    """Copy SQLite DB to a timestamped backup (safe under WAL)."""
    from ai_company.services.db_backup import backup_sqlite

    path = backup_sqlite(dest_dir=Path(dest_dir) if dest_dir else None)
    console.print(f"[green]backup[/green] {path}")


@app.command("db-restore")
def db_restore_cmd(
    backup: str = typer.Argument(..., help="Path to backup .db file"),
    yes: bool = typer.Option(False, "--yes", help="Confirm overwrite of live DB"),
) -> None:
    """Restore SQLite DB from a backup file (overwrites live DB)."""
    from ai_company.services.db_backup import restore_sqlite

    if not yes:
        raise typer.BadParameter("Refusing to overwrite without --yes")
    path = restore_sqlite(Path(backup))
    console.print(f"[yellow]restored[/yellow] {path}")


def _log_debug_trace(session: object, project_id: str | None) -> None:
    """With --log: add the `status --debug` trace (tasks, approvals, paths)."""
    from ai_company.services import runlog

    if not runlog.is_active():
        return
    try:
        runlog.block("status --debug", stuck_trace(session, project_id=project_id))  # type: ignore[arg-type]
    except Exception as exc:  # debugging aid only
        runlog.log(f"status --debug の取得に失敗: {exc}")


MOCK_NOTICE = (
    "※ 模擬実行（--runner mock）です。AI は実際には作業しておらず、"
    "成果物（資料・コード）は作られていません。"
    "本番の作業は --runner cursor（既定）で実行してください。"
)


def _print_mock_notice(runner: str) -> None:
    if runner == "mock":
        console.print(f"[yellow]{MOCK_NOTICE}[/yellow]")


@app.command("start")
def start_cmd(
    goal: str = typer.Argument(..., help="Human goal for Secretary to plan"),
    dispatch: bool = typer.Option(
        False,
        "--dispatch",
        help="After planning, run scheduler once (CLI layer — not Secretary spawn)",
    ),
    autonomous: bool = typer.Option(
        False,
        "--autonomous",
        help="Run Scheduler until DONE / blocked / idle (M10 no-look loop)",
    ),
    max_cycles: int = typer.Option(40, "--max-cycles", help="Autonomous cycle cap"),
    runner: str = typer.Option(
        "cursor",
        "--runner",
        help="cursor（既定・実際に作業）| mock（動作確認用の模擬。成果物は作られない）",
    ),
    quiet: bool = typer.Option(
        False, "--quiet", help="Disable live progress lines on stderr"
    ),
    delivery_mode: str | None = typer.Option(
        None,
        "--delivery-mode",
        help="strict | ship_first | prototype | balanced",
    ),
    no_meeting: bool = typer.Option(
        False, "--no-meeting", help="重役会議（部長招集と部/課への割り当て）を省略"
    ),
    all_departments: bool = typer.Option(
        False, "--all-departments", help="重役会議に全部長を招集する"
    ),
    log: bool = typer.Option(False, "--log", help=LOG_HELP),
    log_file: str | None = typer.Option(None, "--log-file", help=LOG_FILE_HELP),
) -> None:
    """Secretary plans Tasks + Staffing Requests. Never spawns workers itself."""
    if runner not in {"mock", "cursor"}:
        raise typer.BadParameter("runner must be 'mock' or 'cursor'")
    if delivery_mode is not None:
        _apply_delivery_mode_override(delivery_mode)
    ensure_runtime_ready()
    from ai_company.services.progress import set_progress
    from ai_company.ui_ja import role_ja, runner_ja, status_ja

    if autonomous or dispatch:
        set_progress(not quiet)
    with _run_log("start", enabled=log, log_file=log_file), session_scope() as session:
        result = start_goal(
            session,
            goal,
            hold_meeting=not no_meeting,
            all_departments=all_departments,
        )
        from ai_company.services import runlog as _runlog
        from ai_company.services.project_dirs import project_dir as _project_dir

        _runlog.set_project(result.project.id)
        _folder = _project_dir(result.project.id)
        if _folder is not None:
            console.print(f"案件フォルダ: {_folder}", markup=False)
        console.print(f"[green]案件[/green] {result.project.id}  {escape(result.project.name)}")
        if result.org_design_task is not None:
            console.print(
                "組織設計: 秘書室／企画課が、依頼に合わせて部・課・担当者とワークフローを設計します"
                f"（{result.org_design_task.id}）。秘書が検証して立ち上げます"
                "（不合格・失敗のときは固定の型＝重役会議で進めます）。",
                markup=False,
            )
        if result.meeting is not None:
            from ai_company.services.executive_meeting import minutes_brief

            console.print(minutes_brief(result.meeting), markup=False)
        if result.attendance_review_task is not None:
            console.print(
                "招集見直し: 1件 — 推進課 Worker が欠席した部の追加招集を判断"
                "（追加のみ。結果は議事録の _kickoff_attendance.md）",
                markup=False,
            )
        if result.head_brief_tasks:
            depts = "、".join(str(t.department_id) for t in result.head_brief_tasks)
            console.print(
                f"部長所見: {len(result.head_brief_tasks)}件（{depts}）"
                "— 部長 Worker の判断後にその部の部門作業を起票",
                markup=False,
            )
        gated = _design_gates(session, result.tasks)
        if gated:
            console.print(
                f"設計の開始待ち: {gated} — 終わってから開発部が設計を始めます"
                "（成果は設計・実装の前提として渡します）",
                markup=False,
            )
        if result.head_brief_skipped:
            from ai_company.org import department_by_id

            console.print(
                f"部長所見を見送り: {len(result.head_brief_skipped)}部"
                "（その部はテンプレートの部門作業で起票）",
                markup=False,
            )
            for dept_id, why in result.head_brief_skipped.items():
                try:
                    name = department_by_id(dept_id).name_ja
                except KeyError:
                    name = dept_id
                console.print(f"  - {name}: {why}", markup=False)
            if len(result.head_brief_skipped) and not result.head_brief_tasks:
                console.print(
                    "  ※ 部長が全員見送りです。config/permissions.yaml に部長ロールの"
                    "プロファイル（code.read 等）が無い可能性があります（追加は要承認）",
                    markup=False,
                )
        console.print(f"作成したタスク: {len(result.tasks)}")
        if result.work_order_tasks:
            console.print(f"部門作業指示: {len(result.work_order_tasks)}")
            for t in result.work_order_tasks:
                console.print(
                    f"  - [{status_ja(t.status)}] {t.id}  {t.title}  "
                    f"役割={role_ja(t.role_required)}",
                    markup=False,
                )
        console.print(f"人員依頼: {len(result.staffing)}")
        console.print(f"検証提案: {len(result.validation_requests)}")
        for t in result.tasks:
            console.print(
                f"  - [{status_ja(t.status)}] {t.id}  {t.title}  "
                f"役割={role_ja(t.role_required)}  リスク={t.risk_level}",
                markup=False,
            )
        for s in result.staffing:
            console.print(
                f"  - 人員 {s.id}  役割={role_ja(s.role)}  x{s.requested_count}  "
                f"（{s.status}）"
            )
        for vr in result.validation_requests:
            console.print(
                f"  - 検証提案 リスク={vr.risk_level} 必須={vr.required_review_types}"
            )
        console.print("")
        console.print(result.summary, markup=False)
        if autonomous:
            from ai_company.services.autonomous import run_autonomous

            console.print("")
            _print_mock_notice(runner)
            console.print(
                "[cyan]自動実行中…[/cyan] 進捗は随時表示されます "
                "（Ctrl+C で停止）"
            )
            auto = run_autonomous(
                session,
                project_id=result.project.id,
                max_cycles=max_cycles,
                runner=runner,  # type: ignore[arg-type]
            )
            console.print("")
            stop_ja = {
                "blocked_exception": "停止タスクあり（要判断）",
                "idle_incomplete": "実行可能タスクなし（未完了）",
                "max_cycles": "最大サイクル到達",
                "all_implementation_done": "実装完了",
                "budget_wait": "予算待ち（時間枠の上限）",
                "policy_denied": "権限で起動できないタスクのみ（要判断）",
                "cursor_auth": "Cursorの認証エラー（agent login / CURSOR_API_KEY を確認）",
                "cursor_sandbox": "Cursorのサンドボックスが起動できない（doctor で確認）",
                "stalled": "失敗タスクの後ろで待機のみ（要確認）",
            "run_limit": "暴走止め（案件の起動回数の上限。社長の承認待ち）",
            }.get(auto.stopped_reason, auto.stopped_reason)
            console.print(
                f"[cyan]自動実行[/cyan] サイクル={auto.cycles} "
                f"開始数={auto.started_total} 停止理由={stop_ja} "
                f"リリース候補={auto.release_candidate_id or 'なし'}"
            )
            console.print(human_summary(session, project_id=result.project.id), markup=False)
            console.print("")
            console.print(
                human_next_actions(
                    session,
                    project_id=result.project.id,
                    stopped_reason=auto.stopped_reason,
                    runner=runner,
                ),
                markup=False,
            )
            _print_mock_notice(runner)
            _log_debug_trace(session, result.project.id)
        elif dispatch:
            # Dispatch is owned by CLI → Scheduler, not Secretary.
            sched = run_once(session, runner=runner)  # type: ignore[arg-type]
            console.print("")
            console.print(
                f"[cyan]スケジューラ実行[/cyan] 方式={runner_ja(runner)} "
                f"開始={sched.started} 拒否={sched.denied} 抑制={sched.throttled}"
            )
            _print_mock_notice(runner)
            console.print(human_summary(session, project_id=result.project.id), markup=False)


@app.command("status")
def status_cmd(
    project: str | None = typer.Option(None, "--project", help="Project id"),
    guide: bool = typer.Option(
        True, "--guide/--no-guide", help="停止時の次アクション案内を出す"
    ),
    debug: bool | None = typer.Option(
        None,
        "--debug/--no-debug",
        help="トレース／デバッグ情報を出す（AI_COMPANY_DEBUG=1 でも有効）",
    ),
) -> None:
    with session_scope() as session:
        console.print(human_summary(session, project_id=project), markup=False)
        if guide:
            from sqlalchemy import select

            from ai_company.db.models import Project
            from ai_company.services.secretary import infer_runner

            # Same project as the summary above (latest when omitted), so the
            # resume command can name it (--project) and its runner (N-1/N-3).
            pid = project or session.scalar(
                select(Project.id).order_by(Project.created_at.desc()).limit(1)
            )
            console.print("")
            console.print(
                human_next_actions(
                    session, project_id=pid, runner=infer_runner(session, pid)
                ),
                markup=False,
            )
        if debug_enabled(flag=debug):
            console.print("")
            console.print(stuck_trace(session, project_id=project), markup=False)


debug_app = typer.Typer(help="Development debug / trace dumps")
app.add_typer(debug_app, name="debug")


@debug_app.command("stuck")
def debug_stuck_cmd(
    project: str | None = typer.Option(None, "--project"),
) -> None:
    """Dump BLOCKED / PENDING / runtime paths for investigation."""
    with session_scope() as session:
        console.print(stuck_trace(session, project_id=project), markup=False)


@debug_app.command("task")
def debug_task_cmd(
    task_id: str = typer.Argument(..., help="Task id"),
) -> None:
    """Dump validation / judge / approval / audit trace for one task."""
    with session_scope() as session:
        console.print(task_trace(session, task_id), markup=False)


@app.command("roles")
def roles_cmd() -> None:
    """Show AI employee roles, layers, and who reports to whom."""
    console.print(org_chart_text(), markup=False)


@app.command("org")
def org_cmd(
    project: str | None = typer.Option(
        None, "--project", help="この案件のために立ち上げた組織（動的組織）を表示する"
    ),
    history: bool = typer.Option(
        False, "--history", help="過去に立ち上げて解散した組織と、その結果・教訓を表示する"
    ),
    limit: int = typer.Option(10, "--limit", help="--history で表示する件数"),
) -> None:
    """Show departments (部) → sections (課) → roles, and department heads."""
    if history:
        from ai_company.services.org_learning import history_report_lines

        with session_scope() as session:
            console.print("\n".join(history_report_lines(session, limit)), markup=False)
        return
    if project:
        from ai_company.services.dynamic_org import org_chart_lines
        from ai_company.services.org_design import minutes_path

        with session_scope():  # refreshes the dynamic org mirror
            lines = org_chart_lines(project)
        if not lines:
            console.print(
                "この案件には組織設計で立ち上げた組織がありません"
                "（組織設計の結果待ち、または固定の型で進行中）。",
                markup=False,
            )
            return
        console.print("常設: 秘書室（計画・進行）、品質保証部（独立検証・判定）", markup=False)
        console.print("\n".join(lines), markup=False)
        console.print(f"議事録: {minutes_path(project)}", markup=False)
        return
    from ai_company.org import org_tree_text

    console.print(org_tree_text(), markup=False)


@app.command("meeting")
def meeting_cmd(
    goal: str = typer.Argument(..., help="社長の依頼（重役会議の議題）"),
    all_departments: bool = typer.Option(
        False, "--all-departments", help="全部長を招集する"
    ),
) -> None:
    """Preview the executive meeting minutes for a goal (no DB writes)."""
    from ai_company.services.executive_meeting import (
        convene_executive_meeting,
        render_minutes_markdown,
    )
    from ai_company.services.secretary import understand_goal

    minutes = convene_executive_meeting(
        understand_goal(goal), all_departments=all_departments
    )
    console.print(render_minutes_markdown(minutes), markup=False)


def _design_gates(session: Any, tasks: list[Any]) -> str:
    """「最初の設計が待っている部門作業・部長所見」の表示用ラベル（無ければ空）."""
    from sqlalchemy import select

    from ai_company.db.models import Task, TaskDependency

    names: list[str] = []
    for task in tasks:
        for dep_id in session.scalars(
            select(TaskDependency.depends_on_task_id).where(TaskDependency.task_id == task.id)
        ).all():
            dep = session.get(Task, dep_id)
            if dep is not None and dep.kind in ("department_work", "head_brief"):
                label = single_line(dep.title)[:40]
                if label not in names:
                    names.append(label)
    return "、".join(names)


@app.command("redact")
def redact_cmd(
    text: str = typer.Argument(..., help="伏せ字化を試す文（依頼文など）。どこにも送信しない"),
) -> None:
    """Preview how a goal is redacted before it reaches prompts / minutes (local only)."""
    from ai_company.services.redact import (
        clear_redact_terms_cache,
        parse_redact_terms,
        redact_terms_path,
        redact_text,
    )

    path = redact_terms_path()
    clear_redact_terms_cache()
    if path.exists():
        n = len(parse_redact_terms(path.read_text(encoding="utf-8")))
        console.print(f"伏せ字語リスト: {path}（{n}語）", markup=False)
    else:
        console.print(
            f"伏せ字語リスト: {path}（未作成）— 顧客名・個人名・案件名を1行1語で登録できます"
            "（「語 => 置き換え名」も可）",
            markup=False,
        )
    console.print(single_line(redact_text(text)), markup=False)


@app.command("decide")
def decide_cmd(
    number: int = typer.Argument(..., help="status に出る会議の確認事項の番号（#n）"),
    answer: str = typer.Argument(..., help="社長の回答・決定"),
    project: str | None = typer.Option(None, "--project", help="Project id（省略時は最新）"),
) -> None:
    """Answer / resolve an executive-meeting open question (社長の回答)."""

    from ai_company.db.models import Project
    from ai_company.services.secretary import resolve_meeting_question

    with session_scope() as session:
        proj = (
            session.get(Project, project)
            if project
            else _latest_visible(session)
        )
        if proj is None:
            console.print("[red]案件が見つかりません[/red]")
            raise typer.Exit(code=2)
        try:
            question = resolve_meeting_question(
                session, project_id=proj.id, number=number, answer=answer
            )
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=2) from exc
        console.print(f"解決済み #{number}: {question}", markup=False)
        from ai_company.services.decisions import apply_latest_decision

        applied = apply_latest_decision(session, project_id=proj.id, question=question)
        if applied is not None:
            targets = ["後続 Worker のプロンプト（President Decisions）"]
            targets += [f"改訂タスク {tid}" for tid in applied.revision_task_ids]
            console.print("反映先: " + "、".join(targets), markup=False)
            for note in applied.skipped:
                console.print(f"  - {note}", markup=False)
            if applied.reopened:
                from ai_company.services.secretary import (
                    infer_runner,
                    scheduler_continue_command,
                )

                console.print(
                    "案件を再開しました（完了 → 進行中）。改訂タスクを実行し、"
                    "完了後にリリース候補を作り直します:",
                    markup=False,
                )
                console.print(
                    "   " + scheduler_continue_command(infer_runner(session, proj.id), proj.id),
                    markup=False,
                )


@app.command("聞く")
@app.command("ask")
def ask_cmd(
    question: str = typer.Argument(..., help="Question for Secretary about current state"),
    project: str | None = typer.Option(None, "--project"),
) -> None:
    from ai_company.services.secretary_answers import answer

    with session_scope() as session:
        console.print(answer(session, question, project_id=project), markup=False)


validation_app = typer.Typer(help="Validation / Judge status")
app.add_typer(validation_app, name="validation")


@validation_app.command("status")
def validation_status_cmd(
    task_id: str = typer.Argument(..., help="Implementation or related task id"),
) -> None:
    with session_scope() as session:
        info = validation_status(session, task_id)
        console.print(info)


@project_app.command("create")
def project_create(
    name: str = typer.Argument(..., help="Project name"),
    goal: str = typer.Option("", "--goal", help="Project goal"),
) -> None:
    with session_scope() as session:
        project = create_project(session, name=name, goal=goal)
        console.print(f"[green]Created[/green] {project.id}  {project.name}")


@task_app.command("create")
def task_create(
    title: str = typer.Option(..., "--title", help="Task title"),
    priority: int = typer.Option(50, "--priority", help="Priority 1-100"),
    project: str | None = typer.Option(None, "--project", help="Project id"),
    depends_on: list[str] | None = typer.Option(  # noqa: B008
        None, "--depends-on", help="Dependency task ids"
    ),
    estimated_cost: float | None = typer.Option(
        None, "--estimated-cost", help="Estimated USD cost"
    ),
) -> None:
    with session_scope() as session:
        task = create_task(
            session,
            title=title,
            priority=priority,
            project_id=project,
            depends_on=depends_on,
            estimated_cost=estimated_cost,
        )
        console.print(
            f"[green]Created[/green] {task.id}  status={task.status}  priority={task.priority}"
        )


@task_app.command("list")
def task_list(
    status: str | None = typer.Option(None, "--status"),
    dept: str | None = typer.Option(
        None,
        "--dept",
        help="部で絞り込む（部 id 例: development / legal、または部名 例: 法務部）",
    ),
) -> None:
    from ai_company.org import DEPARTMENTS, unit_label

    dept_id: str | None = None
    if dept:
        match = [d for d in DEPARTMENTS if dept in (d.id, d.name_ja)]
        if not match:
            known = "、".join(f"{d.id}({d.name_ja})" for d in DEPARTMENTS)
            console.print(f"[red]不明な部です:[/red] {escape(dept)}  候補: {known}")
            raise typer.Exit(code=2)
        dept_id = match[0].id
    with session_scope() as session:
        tasks = list_tasks(session, status=status, department_id=dept_id)
        table = Table(title="Tasks")
        table.add_column("ID")
        table.add_column("Title")
        table.add_column("部／課")
        table.add_column("Status")
        table.add_column("Priority")
        table.add_column("Retries")
        for t in tasks:
            table.add_row(
                t.id,
                escape(single_line(t.title)),
                unit_label(t.department_id, t.section_id),
                t.status,
                str(t.priority),
                f"{t.retry_count}/{t.max_retries}",
            )
        console.print(table)


@task_app.command("handoff-manager")
def task_handoff_manager(
    task_id: str = typer.Argument(..., help="BLOCKED など停止中のタスク ID"),
    runner: str = typer.Option("cursor", "--runner"),
) -> None:
    """Give a stuck task to engineering_manager (nearest supervisor), not the president."""
    from ai_company.db.models import Task
    from ai_company.roles import format_role_label
    from ai_company.services.escalation import hand_to_manager

    with session_scope() as session:
        task = session.get(Task, task_id)
        if task is None:
            raise typer.BadParameter(f"Task not found: {task_id}")
        result = hand_to_manager(
            session,
            task=task,
            reason="manual_handoff:nearest_manager",
        )
        if hasattr(result, "status") and getattr(result, "action", None):
            console.print(
                f"[yellow]社長承認が必要[/yellow] {result.id} "
                f"（マネージャー経路を使い切り）"
            )
        else:
            console.print(
                f"[green]移管[/green] {task_id} → "
                f"{format_role_label('engineering_manager')}  "
                f"再計画={result.id}"
            )
        console.print("")
        console.print(
            human_next_actions(session, runner=runner, stopped_reason="scheduler_pause"),
            markup=False,
        )


@task_app.command("fire-supervisor")
def task_fire_supervisor(
    task_id: str = typer.Argument(..., help="わからず屋ループ中のタスク ID"),
    reason: str = typer.Option(
        "manual_fire:ship_first",
        "--reason",
        help="解雇理由（監査用）",
    ),
    runner: str = typer.Option("cursor", "--runner"),
) -> None:
    """Fire a pedantic supervisor mid-process and mark the task DONE (ship next)."""
    from ai_company.db.models import Task
    from ai_company.services.dismissal import fire_stubborn_supervisor, reasons_are_fireable

    with session_scope() as session:
        task = session.get(Task, task_id)
        if task is None:
            raise typer.BadParameter(f"Task not found: {task_id}")
        if not reasons_are_fireable(reason) and "manual_fire" not in reason:
            raise typer.BadParameter(
                "セキュリティ／critical／予算系の理由では解雇できません。"
                " --reason に manual_fire: を付けるか、別経路で対応してください。"
            )
        # Manual fire always allowed (president decision to ship)
        root = fire_stubborn_supervisor(
            session,
            task=task,
            reason=reason if reason.startswith("manual_fire") else f"manual_fire:{reason}",
            fired_role=task.role_required,
            actor_id="human:owner",
        )
        root_title = escape(single_line(root.title))
        console.print(
            f"[green]解雇→出荷[/green] {root.id}「{root_title}」を完了にしました。"
            " 依存タスクが解放されます。"
        )
        console.print("")
        console.print(
            human_next_actions(session, runner=runner, stopped_reason="scheduler_pause"),
            markup=False,
        )


@scheduler_app.command("run-once")
def scheduler_run_once(
    fail: bool = typer.Option(False, "--fail", help="Force mock worker failure"),
    runner: str = typer.Option(
        "mock",
        "--runner",
        help="Worker runner: mock | cursor (always via Scheduler/Cost Guard)",
    ),
    quiet: bool = typer.Option(False, "--quiet", help="Disable live progress lines"),
) -> None:
    """1サイクルだけ実行（デバッグ用）。通常は scheduler continue を使う。"""
    if runner not in {"mock", "cursor"}:
        raise typer.BadParameter("runner must be 'mock' or 'cursor'")
    from ai_company.services.progress import set_progress
    from ai_company.ui_ja import runner_ja

    set_progress(not quiet)
    with session_scope() as session:
        result = run_once(session, mock_succeed=not fail, runner=runner)  # type: ignore[arg-type]
        console.print(
            f"方式={runner_ja(runner)} 試行={result.attempted} 開始={result.started} "
            f"拒否={result.denied} 延期={result.deferred} 抑制={result.throttled} "
            f"リース回収={result.leases_reclaimed} ゾンビ停止={result.zombies_killed}"
        )
        for d in result.details or []:
            console.print(d)
        console.print("")
        console.print(
            human_next_actions(
                session,
                stopped_reason="scheduler_pause",
                runner=runner,
                throttled=result.throttled,
                started=result.started,
            ),
            markup=False,
        )


@scheduler_app.command("continue")
def scheduler_continue(
    fail: bool = typer.Option(False, "--fail", help="Force mock worker failure"),
    runner: str = typer.Option(
        "cursor",
        "--runner",
        help="Worker runner: mock | cursor",
    ),
    max_cycles: int = typer.Option(
        200, "--max-cycles", help="Safety cap on scheduler cycles"
    ),
    project: str | None = typer.Option(None, "--project", help="Limit to project id"),
    quiet: bool = typer.Option(False, "--quiet", help="Disable live progress lines"),
    log: bool = typer.Option(False, "--log", help=LOG_HELP),
    log_file: str | None = typer.Option(None, "--log-file", help=LOG_FILE_HELP),
) -> str:
    """THROTTLE／実行待ちが残っている間は自動で回し、人間承認が要るまで止めない。"""
    if runner not in {"mock", "cursor"}:
        raise typer.BadParameter("runner must be 'mock' or 'cursor'")
    from ai_company.services.autonomous import continue_until_gate
    from ai_company.services.progress import set_progress
    from ai_company.ui_ja import runner_ja

    set_progress(not quiet)
    with (
        _run_log("continue", enabled=log, log_file=log_file),
        session_scope() as session,
    ):
        from ai_company.services import runlog as _runlog

        _runlog.set_project(project)
        auto = continue_until_gate(
            session,
            project_id=project,
            max_cycles=max_cycles,
            runner=runner,  # type: ignore[arg-type]
            mock_succeed=not fail,
        )
        stop_ja = {
            "blocked_exception": "人間の承認／停止タスク",
            "idle_incomplete": "実行できるタスクなし",
            "max_cycles": "最大サイクル到達",
            "all_implementation_done": "実装すべて完了",
            "budget_wait": "予算待ち（時間枠の上限）",
            "policy_denied": "権限で起動できないタスクのみ（要判断）",
            "cursor_auth": "Cursorの認証エラー（agent login / CURSOR_API_KEY を確認）",
            "cursor_sandbox": "Cursorのサンドボックスが起動できない（doctor で確認）",
            "stalled": "失敗タスクの後ろで待機のみ（要確認）",
            "run_limit": "暴走止め（案件の起動回数の上限。社長の承認待ち）",
        }.get(auto.stopped_reason, auto.stopped_reason)
        console.print(
            f"[cyan]継続実行[/cyan] 方式={runner_ja(runner)} "
            f"サイクル={auto.cycles} 開始合計={auto.started_total} 停止理由={stop_ja}"
        )
        if auto.release_candidate_ids:
            console.print(
                f"リリース候補: {len(auto.release_candidate_ids)} 件", markup=False
            )
            for art_id in auto.release_candidate_ids:
                console.print(f"  - {art_id}", markup=False)
        console.print("")
        console.print(
            human_next_actions(
                session,
                project_id=project,
                stopped_reason=auto.stopped_reason,
                runner=runner,
            ),
            markup=False,
        )
        _print_mock_notice(runner)
        _log_debug_trace(session, project)
        return str(auto.stopped_reason or "")


@scheduler_app.command("cleanup")
def scheduler_cleanup() -> None:
    """Reclaim expired leases and kill zombie workers."""
    with session_scope() as session:
        result = run_cleanup(session)
        console.print(
            f"leases_reclaimed={result.leases_reclaimed} zombies_killed={result.zombies_killed}"
        )


@worker_app.command("list")
def worker_list() -> None:
    with session_scope() as session:
        workers = list_workers(session)
        table = Table(title="Workers")
        table.add_column("ID")
        table.add_column("Role")
        table.add_column("Task")
        table.add_column("Status")
        table.add_column("Cost est")
        table.add_column("Cost actual")
        for w in workers:
            table.add_row(
                w.id,
                w.role,
                w.task_id,
                w.status,
                f"{w.cost_estimated:.2f}",
                "" if w.cost_actual is None else f"{w.cost_actual:.2f}",
            )
        console.print(table)


@budget_app.command("status")
def budget_status() -> None:
    with session_scope() as session:
        snap = get_budget_snapshot(session)
        console.print(f"使用済み:   ${snap.spent:.2f}")
        console.print(f"予約中:     ${snap.reserved:.2f}")
        if snap.hard_limit <= 0:
            console.print("利用可能:   制限なし（Cursor購読モード・USD上限なし）")
        else:
            console.print(f"利用可能:   ${snap.usable:.2f}")
        console.print(f"ソフト上限: ${snap.soft_limit:.2f}  （使用率={snap.soft_usage_ratio:.0%}）")
        console.print(f"ハード上限: ${snap.hard_limit:.2f}")
        console.print(f"直近1時間:  {snap.hourly_runs} 回 / ${snap.hourly_spent:.2f}")
        console.print(f"本日:       {snap.daily_runs} 回 / ${snap.daily_spent:.2f}")


@audit_app.command("list")
def audit_list(limit: int = typer.Option(20, "--limit")) -> None:
    with session_scope() as session:
        events = list_audit_events(session, limit=limit)
        table = Table(title="Audit")
        table.add_column("Time")
        table.add_column("Event")
        table.add_column("Actor")
        table.add_column("Target")
        for e in events:
            table.add_row(
                str(e.created_at),
                e.event_type,
                f"{e.actor_type}:{e.actor_id}",
                f"{e.target_type}:{e.target_id}",
            )
        console.print(table)


@staffing_app.command("list")
def staffing_list(
    project: str | None = typer.Option(None, "--project"),
) -> None:
    with session_scope() as session:
        rows = list_staffing(session, project_id=project)
        table = Table(title="Staffing Requests")
        table.add_column("ID")
        table.add_column("Role")
        table.add_column("Requested")
        table.add_column("Approved")
        table.add_column("Status")
        table.add_column("Reason")
        for r in rows:
            table.add_row(
                r.id,
                r.role,
                str(r.requested_count),
                str(r.approved_count),
                r.status,
                r.reason[:60],
            )
        console.print(table)


@staffing_app.command("approve")
def staffing_approve(
    request_id: str = typer.Argument(..., help="Staffing request id"),
    count: int | None = typer.Option(None, "--count", help="Approved headcount"),
) -> None:
    from ai_company.services.staffing import approve_staffing

    with session_scope() as session:
        req = approve_staffing(session, request_id=request_id, approved_count=count)
        console.print(
            f"[green]Approved[/green] {req.id} role={req.role} x{req.approved_count}"
        )


@staffing_app.command("reject")
def staffing_reject(
    request_id: str = typer.Argument(..., help="Staffing request id"),
    reason: str = typer.Option("", "--reason"),
) -> None:
    from ai_company.services.staffing import reject_staffing

    with session_scope() as session:
        req = reject_staffing(session, request_id=request_id, reason=reason)
        console.print(f"[yellow]Rejected[/yellow] {req.id}")


@approval_app.command("list")
def approval_list(
    status: str | None = typer.Option(None, "--status"),
    interactive: bool | None = typer.Option(
        None,
        "--interactive/--no-interactive",
        help="未承認を対話形式で処理（TTY + PENDING のとき既定で ON）",
    ),
    runner: str = typer.Option("cursor", "--runner", help="解決後の案内に出す runner"),
) -> None:
    with session_scope() as session:
        rows = list_approvals(session, status=status)
        if should_run_interactive(status=status, row_count=len(rows), interactive=interactive):
            run_interactive_approval_session(session, rows, runner=runner, console=console)
            return

        table = Table(title="Approvals")
        table.add_column("ID")
        table.add_column("Action")
        table.add_column("Status")
        table.add_column("Reason")
        for r in rows:
            table.add_row(
                escape(r.id), escape(r.action), escape(r.status), escape(single_line(r.reason)[:80])
            )
        console.print(table)
        if (status or "").upper() == "PENDING" and rows:
            console.print("")
            console.print(
                "[dim]対話形式で処理する: ai-company approval list --status PENDING[/dim]"
            )


@approval_app.command("resolve")
def approval_resolve(
    approval_id: str = typer.Argument(..., help="Approval id"),
    approve: bool = typer.Option(False, "--approve", help="Approve and requeue task"),
    reject: bool = typer.Option(False, "--reject", help="Reject approval"),
    note: str = typer.Option("", "--note"),
    runner: str = typer.Option("cursor", "--runner", help="案内に出す runner"),
) -> None:
    if approve == reject:
        raise typer.BadParameter("Specify exactly one of --approve or --reject")
    with session_scope() as session:
        row = resolve_approval(
            session,
            approval_id=approval_id,
            approve=approve,
            note=note,
        )
        console.print(f"[green]解決[/green] {row.id} -> {row.status}")
        console.print("")
        console.print(
            human_next_actions(
                session,
                stopped_reason="scheduler_pause" if approve else None,
                runner=runner,
            ),
            markup=False,
        )


# --- 短いコマンド（社長向け。案件 ID・ランナー・自動実行・ログは秘書が決める） ---------


def request_cmd(
    goal: str = typer.Argument(..., help="社長の依頼"),
    runner: str = typer.Option(
        "cursor", "--runner", help="cursor（既定）| mock（動作確認用の模擬）"
    ),
    base: str | None = typer.Option(
        None,
        "--base",
        help="土台にする過去の案件 ID（その成果物を複製してから始める。台帳で探せる）",
    ),
) -> None:
    """新しい依頼を出す（組織設計から最後まで自動で進め、ログも残す）."""
    from ai_company.secretary_console import run_request
    from ai_company.services.reuse import base_note, set_pending_base, suggest_base

    if base:
        from ai_company.db.models import Project
        from ai_company.services.reuse import BaseCandidate

        with session_scope() as session:
            proj = session.get(Project, base)
            if proj is None:
                console.print(f"土台にする案件が見つかりません: {base}", markup=False)
                raise typer.Exit(code=2)
            goal += base_note(BaseCandidate(proj.id, proj.name, 1.0, "", None, 0))
    else:
        with session_scope() as session:
            cand = suggest_base(session, goal)
        if cand is not None:
            console.print(
                f"（前に作った「{cand.name}」が似ています。"
                f"土台にするなら --base {cand.project_id}）",
                markup=False,
            )
    set_pending_base(base)
    try:
        run_request(goal, runner=runner)
    finally:
        set_pending_base(None)


def resume_cmd(
    project: str | None = typer.Option(None, "--project", help="案件 ID（省略時は最新の進行中）"),
    all_projects: bool = typer.Option(
        False, "--all", help="進行中の全案件を古い順に進める（共通の止まり方で全体を止める）"
    ),
    runner: str = typer.Option(
        "cursor", "--runner", help="cursor（既定）| mock（動作確認用の模擬）"
    ),
) -> None:
    """進行中の案件の続きを進める（既定は実 Cursor。ログも残す）."""
    if runner not in {"mock", "cursor"}:
        raise typer.BadParameter("runner must be 'mock' or 'cursor'")
    from ai_company.secretary_console import (
        batch_summary_lines,
        latest_active_project,
        run_all_active,
        run_resume,
    )

    if all_projects:
        results = run_all_active(
            lambda line: console.print(line, markup=False), runner=runner
        )
        if not results:
            console.print("進行中の案件はありません", markup=False)
        for line in batch_summary_lines(results):
            console.print(line, markup=False)
        return

    pid = project or latest_active_project()
    if pid is None:
        console.print("進行中の案件はありません。依頼は: ai-company \"依頼文\"", markup=False)
        raise typer.Exit(code=0)
    run_resume(pid, runner=runner)


def answer_cmd(
    number: int = typer.Argument(..., help="確認事項の番号（#n）"),
    answer: str = typer.Argument(..., help="社長の回答"),
    project: str | None = typer.Option(None, "--project", help="案件 ID（省略時は最新）"),
) -> None:
    """社長への確認事項に答える（すべて答えたら「続き」で進む）."""
    from ai_company.secretary_console import run_answer

    run_answer(number, answer, project_id=project)
    with session_scope() as session:
        from ai_company.db.models import Project
        from ai_company.services.meeting_questions import numbered_meeting_questions

        proj = (
            session.get(Project, project)
            if project
            else _latest_visible(session)
        )
        if proj is not None and not numbered_meeting_questions(session, proj.id):
            console.print("確認事項はすべて回答済みです。続きは: ai-company 続き", markup=False)


def _latest_visible(session: Any) -> Any:
    """アーカイブ・削除していない最新の案件."""
    from ai_company.services.archive import latest_project

    return latest_project(session)


def select_latest_project() -> Any:
    from sqlalchemy import select

    from ai_company.db.models import Project

    return select(Project).order_by(Project.created_at.desc()).limit(1)


def export_cmd(
    project: str | None = typer.Option(None, "--project", help="案件 ID（省略時は最新）"),
) -> None:
    """案件フォルダの project.json を最新にして、フォルダの場所を表示する（コピーで書き出し）."""
    from ai_company.db.models import Project
    from ai_company.services.project_dirs import export_project

    with session_scope() as session:
        proj = session.get(Project, project) if project else _latest_visible(session)
        if proj is None:
            console.print("案件が見つかりません", markup=False)
            raise typer.Exit(code=2)
        path = export_project(session, proj.id)
    if path is None:
        console.print("書き出せませんでした", markup=False)
        raise typer.Exit(code=2)
    console.print(f"書き出しました: {path}", markup=False)
    console.print(
        f"このフォルダをコピーすれば、案件一式を持ち出せます: {path.parent}", markup=False
    )


def report_cmd() -> None:
    """秘書の報告: 前回からの動き・社長にお願いしたいこと・進行中の案件（日報に保存）."""
    from ai_company.services.briefing import (
        build_briefing,
        last_briefed_at,
        record_briefed,
        save_report,
    )

    with session_scope() as session:
        briefing = build_briefing(session, since=last_briefed_at(session))
        record_briefed(session)
    console.print("\n".join(briefing.lines()), markup=False)
    path = save_report(briefing)
    console.print(f"日報に保存しました: {path}", markup=False)


def estimate_cmd(
    goal: str = typer.Argument(..., help="依頼文（何も起動しません）"),
) -> None:
    """依頼の見積り: Worker の起動回数・所要時間の目安と、上限に届くか（何も起動しない）."""
    from ai_company.services.estimate import estimate_request

    with session_scope() as session:
        est = estimate_request(session, goal)
    console.print("\n".join(est.lines()), markup=False)


def close_cmd(
    project: str | None = typer.Option(None, "--project", help="案件 ID（省略時は最新の進行中）"),
    reason: str = typer.Option("", "--reason", help="閉じる理由（記録に残る）"),
    yes: bool = typer.Option(False, "--yes", "-y", help="確認せずに閉じる"),
) -> None:
    """案件を閉じる（中止）。未着手の作業は取り消し、記録・成果物・報告書は残す."""
    from ai_company.secretary_console import latest_active_project
    from ai_company.services.stocktake import close_project

    pid = project or latest_active_project()
    if not pid:
        console.print("閉じられる進行中の案件がありません", markup=False)
        raise typer.Exit(code=2)
    if not yes and not typer.confirm(f"案件 {pid} を閉じます（中止）。よろしいですか？"):
        console.print("取りやめました", markup=False)
        return
    with session_scope() as session:
        try:
            proj = close_project(session, pid, reason=reason)
        except ValueError as exc:
            console.print(str(exc), markup=False)
            raise typer.Exit(code=2) from None
        name = proj.name
    console.print(f"案件「{name}」を閉じました（記録・成果物・完了報告書は案件フォルダに残っています）",
                  markup=False)


def directive_cmd(
    text: str = typer.Argument(..., help="社長の追加指示（追加・変更・手直し）"),
    project: str | None = typer.Option(None, "--project", help="案件 ID（省略時は最新の案件）"),
    as_directive: bool = typer.Option(
        False, "--as-directive", help="「やり直し」などの短い言葉でも手直し指示として出す"
    ),
) -> None:
    """進行中・完了済みの案件に指示を足す。担当者に作業を 1 件割り当て、検証を通す."""
    from ai_company.db.models import Project
    from ai_company.services.archive import looks_like_redo
    from ai_company.services.directives import add_directive

    if looks_like_redo(text) and not as_directive:
        console.print(
            f"「{text}」は案件そのもののやり直しのことですか？ 指示としては出していません。\n"
            "  案件をやり直す（閉じてアーカイブし、最初から受け直す）: ai-company やり直し\n"
            "  いまの成果物への手直し指示として出す: 内容を具体的に書くか --as-directive",
            markup=False,
        )
        raise typer.Exit(code=2)

    with session_scope() as session:
        proj = (
            session.get(Project, project) if project else _latest_visible(session)
        )
        if proj is None:
            console.print("案件がありません。依頼は: ai-company \"依頼文\"", markup=False)
            raise typer.Exit(code=2)
        try:
            result = add_directive(session, proj.id, text)
        except ValueError as exc:
            console.print(str(exc), markup=False)
            raise typer.Exit(code=2) from None
        name = proj.name
        number, reopened = result.number, result.reopened
    tail = "（完了済みの案件を進行中に戻しました）" if reopened else ""
    console.print(
        f"案件「{name}」に追加指示 #{number} を受けました{tail}。進めるには: ai-company 続き",
        markup=False,
    )


def accept_cmd(
    project: str | None = typer.Option(None, "--project", help="案件 ID（省略時は検収待ちの最古）"),
    note: str = typer.Option("", "--note", help="ひとこと（記録と完了報告書に残る）"),
    rating: int | None = typer.Option(
        None, "--rating", help="出来の評価 1〜5（組織の実績と次の組織設計の教訓に残る）"
    ),
) -> None:
    """リリース候補を検収する（社長が受け取る）。手直しは「指示」で."""
    from ai_company.services.acceptance import accept_project, awaiting_acceptance

    with session_scope() as session:
        pid = project
        if pid is None:
            waiting = awaiting_acceptance(session)
            if not waiting:
                console.print("検収を待っている案件はありません", markup=False)
                raise typer.Exit(code=0)
            pid = waiting[0].id
        try:
            proj = accept_project(session, pid, note=note, rating=rating)
        except ValueError as exc:
            console.print(str(exc), markup=False)
            raise typer.Exit(code=2) from None
        name = proj.name
    console.print(f"案件「{name}」を検収しました（完了報告書に記録しました）", markup=False)


def priority_cmd(
    level: str = typer.Argument(..., help="至急 / 通常 / 後回し（urgent / normal / later）"),
    project: str | None = typer.Option(None, "--project", help="案件 ID（省略時は最新の進行中）"),
) -> None:
    """案件の優先度を決める。「続き」「全案件を進める」「報告」の順番に効く."""
    from ai_company.secretary_console import latest_active_project
    from ai_company.services.priorities import LEVEL_JA, set_priority

    pid = project or latest_active_project()
    if not pid:
        console.print("進行中の案件がありません", markup=False)
        raise typer.Exit(code=2)
    with session_scope() as session:
        try:
            parsed = set_priority(session, pid, level)
        except ValueError as exc:
            console.print(str(exc), markup=False)
            raise typer.Exit(code=2) from None
    console.print(f"案件 {pid} を{LEVEL_JA[parsed]}にしました", markup=False)


def performance_cmd(
    days: int = typer.Option(30, "--days", help="直近 N 日に受けた案件（0 で全期間）"),
) -> None:
    """会社の業績（案件の行き先・納期・品質・差し戻し・稼働・教訓）。何も起動しません."""
    from ai_company.services.performance import build_performance

    with session_scope() as session:
        for line in build_performance(session, days=max(0, days)).lines():
            console.print(line, markup=False)


def rules_cmd(
    add: str | None = typer.Option(None, "--add", help="決まりを追加する（200 文字まで）"),
    remove: int | None = typer.Option(None, "--remove", help="決まり #番号 を外す"),
) -> None:
    """会社の決まり（全案件の Worker への指示に載る社長の方針）を見る・追加する・外す."""
    from ai_company.services.house_rules import add_rule, remove_rule, rule_lines

    with session_scope() as session:
        try:
            if add is not None:
                rule = add_rule(session, add)
                console.print(f"決まり #{rule.number} を追加しました", markup=False)
            if remove is not None:
                gone = remove_rule(session, remove)
                console.print(f"決まり #{gone.number} を外しました", markup=False)
        except ValueError as exc:
            console.print(str(exc), markup=False)
            raise typer.Exit(code=2) from None
        console.print("会社の決まり:", markup=False)
        for line in rule_lines(session):
            console.print(f"  {line}", markup=False)


def timeline_cmd(
    project: str | None = typer.Option(None, "--project", help="案件 ID（省略時は最新の進行中）"),
    limit: int = typer.Option(20, "--limit", help="表示する行数（古いものは省略）"),
) -> None:
    """案件の経緯（受付・会議・組織・回答・追加指示・差し戻し・点検・リリース・検収）."""
    from ai_company.db.models import Project
    from ai_company.secretary_console import latest_active_project
    from ai_company.services.timeline import timeline_lines

    with session_scope() as session:
        pid = project or latest_active_project()
        proj = session.get(Project, pid) if pid else _latest_visible(session)
        if proj is None:
            console.print("案件がありません", markup=False)
            raise typer.Exit(code=0)
        console.print(f"案件「{proj.name}」の経緯:", markup=False)
        for line in timeline_lines(session, proj.id, limit=max(1, limit)):
            console.print(f"  {line}", markup=False)


def catalog_cmd(
    keyword: str = typer.Argument("", help="キーワード（案件名・依頼文。省略で新しい順）"),
    limit: int = typer.Option(10, "--limit", help="表示する件数"),
    archived: bool = typer.Option(False, "--archived", help="アーカイブした案件も含める"),
) -> None:
    """成果物の台帳（これまでに作ったもの・場所・行き先・評価）。何も起動しません."""
    from ai_company.services.catalog import catalog_lines

    with session_scope() as session:
        for line in catalog_lines(
            session, keyword, limit=max(1, limit), include_archived=archived
        ):
            console.print(line, markup=False)


def guide_cmd() -> None:
    """秘書にできることの早見表（対話の「?」と同じ）と、よく使うコマンド."""
    from ai_company.secretary_console import GUIDE_LINES

    for line in GUIDE_LINES:
        console.print(line, markup=False)
    console.print("", markup=False)
    console.print("対話: ai-company（引数なし）。短いコマンドの例:", markup=False)
    for example in (
        'ai-company "社内向けの勤怠集計ツールを作って"',
        "ai-company 続き [--all]",
        'ai-company 回答 1 "社内向けです"',
        "ai-company 検収 --rating 4",
        'ai-company 指示 "CSV 出力も"',
        'ai-company "何が止まってる？"',
        "ai-company 報告 / 業績 / 台帳 / 経緯 / 決まり",
    ):
        console.print(f"  {example}", markup=False)
    console.print("すべてのコマンド: ai-company --help", markup=False)


def budget_cap_cmd(
    runs: int = typer.Argument(..., help="この案件の Worker 起動回数の上限（1〜1000）"),
    project: str | None = typer.Option(None, "--project", help="案件 ID（省略時は最新の進行中）"),
) -> None:
    """案件の予算（Worker 起動回数の上限）を決める。届いたら止めて社長に引き上げを聞く."""
    from ai_company.config import load_config
    from ai_company.secretary_console import latest_active_project
    from ai_company.services.cost_governor import (
        project_run_count,
        project_run_limit,
        set_project_budget,
    )

    pid = project or latest_active_project()
    if not pid:
        console.print("進行中の案件がありません", markup=False)
        raise typer.Exit(code=2)
    with session_scope() as session:
        try:
            set_project_budget(session, pid, runs)
        except ValueError as exc:
            console.print(str(exc), markup=False)
            raise typer.Exit(code=2) from None
        used = project_run_count(session, pid)
        limit = project_run_limit(session, pid, load_config())
    console.print(
        f"案件 {pid} の予算を Worker 起動 {limit} 回にしました（これまで {used} 回）", markup=False
    )
    if used >= limit:
        console.print(
            "すでに上限に達しています。続きを進めると引き上げの承認を求めます", markup=False
        )


def midpoint_cmd(
    switch: str = typer.Argument(..., help="on（あり）/ off（なし）。あり・なし でも可"),
    project: str | None = typer.Option(None, "--project", help="案件 ID（省略時は最新の進行中）"),
) -> None:
    """中間報告: 作業の半分が検証を通ったら、途中の成果物を社長が見るまで新しい作業を止める."""
    from ai_company.secretary_console import latest_active_project
    from ai_company.services.midpoint import set_midpoint

    value = switch.strip().lower()
    if value not in ("on", "off", "あり", "なし", "する", "しない"):
        console.print("on / off（あり / なし）で指定してください", markup=False)
        raise typer.Exit(code=2)
    enabled = value in ("on", "あり", "する")
    pid = project or latest_active_project()
    if not pid:
        console.print("進行中の案件がありません", markup=False)
        raise typer.Exit(code=2)
    with session_scope() as session:
        try:
            set_midpoint(session, pid, enabled)
        except ValueError as exc:
            console.print(str(exc), markup=False)
            raise typer.Exit(code=2) from None
    state = "あり（作業の半分で途中の成果物をお見せします）" if enabled else "なし"
    console.print(f"案件 {pid} の中間報告を{state}にしました", markup=False)


def archive_cmd(
    project: str | None = typer.Option(None, "--project", help="案件 ID（省略時は最新の案件）"),
    finished: bool = typer.Option(
        False, "--finished", help="終わった案件（リリース候補・中止）をまとめてアーカイブ"
    ),
) -> None:
    """終わった案件をアーカイブして、ふだんの一覧から外す（記録・フォルダは残り、戻せる）."""
    from ai_company.db.models import Project
    from ai_company.services.archive import archive_finished, archive_project

    with session_scope() as session:
        if finished:
            done = archive_finished(session)
            if not done:
                console.print("アーカイブできる終わった案件はありません", markup=False)
                return
            for p in done:
                console.print(f"アーカイブしました: {p.name}（{p.id}）", markup=False)
        else:
            proj = session.get(Project, project) if project else _latest_visible(session)
            if proj is None:
                console.print("案件が見つかりません", markup=False)
                raise typer.Exit(code=2)
            try:
                archive_project(session, proj.id)
            except ValueError as exc:
                console.print(str(exc), markup=False)
                raise typer.Exit(code=2) from None
            console.print(f"案件「{proj.name}」をアーカイブしました", markup=False)
    console.print("見る: ai-company アーカイブ一覧 ／ 戻す: ai-company 復活 <案件ID>", markup=False)


def archives_cmd() -> None:
    """アーカイブした案件の一覧（いつでも見られる。戻すときは「復活」）."""
    from ai_company.services.archive import archive_lines

    with session_scope() as session:
        for line in archive_lines(session):
            console.print(line, markup=False)


def unarchive_cmd(project: str = typer.Argument(..., help="戻す案件 ID")) -> None:
    """アーカイブした案件を、ふだんの一覧に戻す."""
    from ai_company.services.archive import unarchive_project

    with session_scope() as session:
        try:
            proj = unarchive_project(session, project)
        except ValueError as exc:
            console.print(str(exc), markup=False)
            raise typer.Exit(code=2) from None
        console.print(f"案件「{proj.name}」をアーカイブから戻しました", markup=False)


def delete_cmd(
    project: str = typer.Argument(..., help="削除する案件 ID（アーカイブ済みのもの）"),
    yes: bool = typer.Option(False, "--yes", "-y", help="確認せずに削除する"),
) -> None:
    """アーカイブした案件を削除する。案件フォルダはごみ箱（データ/trash）へ移し、記録は残す."""
    from ai_company.db.models import Project
    from ai_company.services.archive import delete_project, is_archived

    with session_scope() as session:
        proj = session.get(Project, project)
        if proj is None or not is_archived(session, project):
            console.print(
                "削除できるのはアーカイブした案件だけです"
                "（先に: ai-company アーカイブ --project ID）",
                markup=False,
            )
            raise typer.Exit(code=2)
        name = proj.name
    console.print(
        f"案件「{name}」を削除します。案件フォルダは {data_dir() / 'trash'} へ移し、"
        "どの一覧にも出さなくなります（会社の記録は残ります。フォルダはごみ箱から手で戻せます）。",
        markup=False,
    )
    if not yes and not typer.confirm("削除してよろしいですか？"):
        console.print("取りやめました", markup=False)
        return
    with session_scope() as session:
        moved = delete_project(session, project)
    where = f"（フォルダの移動先: {moved}）" if moved else ""
    console.print(f"案件「{name}」を削除しました{where}", markup=False)


def redo_cmd(
    project: str | None = typer.Option(None, "--project", help="案件 ID（省略時は最新の案件）"),
    goal: str | None = typer.Option(None, "--goal", help="直した依頼文（省略時は元の依頼文）"),
    yes: bool = typer.Option(False, "--yes", "-y", help="確認せずにやり直す"),
    runner: str = typer.Option("cursor", "--runner", help="cursor（既定）/ mock"),
) -> None:
    """案件をやり直す: いまの案件を閉じてアーカイブし、同じ（直した）依頼で最初から受け直す."""
    from ai_company.db.models import Project
    from ai_company.secretary_console import run_request
    from ai_company.services.archive import prepare_redo, redo_goal, set_pending_redo

    if runner not in ("cursor", "mock"):
        console.print("--runner は cursor か mock です", markup=False)
        raise typer.Exit(code=2)
    with session_scope() as session:
        proj = session.get(Project, project) if project else _latest_visible(session)
        if proj is None:
            console.print("やり直す案件がありません", markup=False)
            raise typer.Exit(code=2)
        old_id, name = proj.id, proj.name
        text = (goal or "").strip() or redo_goal(session, old_id)
    console.print(
        f"案件「{name}」を閉じてアーカイブし、次の依頼で最初からやり直します: {text}",
        markup=False,
    )
    if not yes and not typer.confirm("やり直してよろしいですか？"):
        console.print("取りやめました", markup=False)
        return
    with session_scope() as session:
        try:
            prepare_redo(session, old_id)
        except ValueError as exc:
            console.print(str(exc), markup=False)
            raise typer.Exit(code=2) from None
    set_pending_redo(old_id)
    try:
        new_id = run_request(text, runner=runner)
    finally:
        set_pending_redo(None)
    if new_id and new_id != old_id:
        console.print(f"やり直しの案件 {new_id} を始めました（元の案件はアーカイブにあります）",
                      markup=False)


for _name in ("アーカイブ", "archive"):
    app.command(_name)(archive_cmd)
for _name in ("アーカイブ一覧", "archives"):
    app.command(_name)(archives_cmd)
for _name in ("復活", "unarchive"):
    app.command(_name)(unarchive_cmd)
for _name in ("削除", "delete"):
    app.command(_name)(delete_cmd)
for _name in ("やり直し", "redo"):
    app.command(_name)(redo_cmd)
for _name in ("中間報告", "midpoint"):
    app.command(_name)(midpoint_cmd)
for _name in ("予算", "cap"):
    app.command(_name)(budget_cap_cmd)
for _name in ("使い方", "guide"):
    app.command(_name)(guide_cmd)
for _name in ("台帳", "catalog"):
    app.command(_name)(catalog_cmd)
for _name in ("経緯", "timeline"):
    app.command(_name)(timeline_cmd)
for _name in ("決まり", "rules"):
    app.command(_name)(rules_cmd)
for _name in ("業績", "performance"):
    app.command(_name)(performance_cmd)
def deadline_cmd(
    when: str = typer.Argument(..., help="2026-12-10 / 12/10 / 明日 / 3日後 / 1週間後 / なし"),
    project: str | None = typer.Option(None, "--project", help="案件 ID（省略時は最新の進行中）"),
) -> None:
    """案件の納期を決める（近づく・過ぎると秘書の報告で知らせる。同じ優先度なら納期順）."""
    from ai_company.secretary_console import latest_active_project
    from ai_company.services.deadlines import remaining_text, set_deadline

    pid = project or latest_active_project()
    if not pid:
        console.print("進行中の案件がありません", markup=False)
        raise typer.Exit(code=2)
    with session_scope() as session:
        try:
            due = set_deadline(session, pid, when)
        except ValueError as exc:
            console.print(str(exc), markup=False)
            raise typer.Exit(code=2) from None
    if due is None:
        console.print(f"案件 {pid} の納期を外しました", markup=False)
    else:
        console.print(f"案件 {pid} の納期を {remaining_text(due)} にしました", markup=False)


for _name in ("納期", "deadline"):
    app.command(_name)(deadline_cmd)
for _name in ("優先", "priority"):
    app.command(_name)(priority_cmd)
for _name in ("検収", "accept"):
    app.command(_name)(accept_cmd)
for _name in ("指示", "instruct"):
    app.command(_name)(directive_cmd)
for _name in ("閉じる", "close"):
    app.command(_name)(close_cmd)
for _name in ("見積り", "estimate"):
    app.command(_name)(estimate_cmd)
for _name in ("報告", "report"):
    app.command(_name)(report_cmd)
for _name in ("書き出し", "export"):
    app.command(_name)(export_cmd)
for _name in ("依頼", "request"):
    app.command(_name)(request_cmd)
for _name in ("続き", "resume"):
    app.command(_name)(resume_cmd)
for _name in ("回答", "answer"):
    app.command(_name)(answer_cmd)
app.command("状況")(status_cmd)
app.command("対話", help="秘書との対話（引数なしの ai-company と同じ）")(
    lambda: __import__("ai_company.secretary_console", fromlist=["run_console"]).run_console()
)


if __name__ == "__main__":
    app()
