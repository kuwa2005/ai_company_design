"""Cursor CLI Runner — config-driven subprocess adapter (no shell=True)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from ai_company.config import AppConfig, CursorRunnerConfig, load_config
from ai_company.db.models import Task
from ai_company.paths import project_root
from ai_company.services.policy_engine import is_read_only_kind
from ai_company.services.prompt_builder import build_task_prompt

# Messages the Cursor Agent CLI prints when it cannot authenticate (observed with
# agent 2026.11.x): an invalid CURSOR_API_KEY, a stale stored login, or none at all.
# `agent whoami` may still exit 0 and say "Login successful" in the first case.
_AUTH_ERROR_MARKERS = (
    "api key is invalid",
    "stored authentication is invalid",
    "authentication required",
    "please run 'agent login'",
    "unable to fetch user details",
    "not logged in",
)


CURSOR_AUTH_ERROR = "cursor_auth"
"""``Execution.result_json["error_kind"]`` of a run that failed to authenticate."""


def is_cursor_auth_error(text: str) -> bool:
    """True when Cursor CLI output says it is not (validly) authenticated."""
    lower = (text or "").lower()
    return any(m in lower for m in _AUTH_ERROR_MARKERS)


CURSOR_SANDBOX_ERROR = "cursor_sandbox"
"""``error_kind`` of a run that failed because Cursor's sandbox cannot start."""

# agent 2026.12.02 on Ubuntu (owner's PC, 2026-12-04):
# "Error: Sandbox mode is enabled but not available on this system. Sandbox
#  failed to start, possibly due to AppArmor configuration. …"
_SANDBOX_ERROR_MARKERS = (
    "sandbox mode is enabled but not available",
    "sandbox failed to start",
)


def is_cursor_sandbox_error(text: str) -> bool:
    lower = (text or "").lower()
    return any(m in lower for m in _SANDBOX_ERROR_MARKERS)


def cursor_environment_error(text: str) -> str | None:
    """``error_kind`` when a failure comes from this machine's Cursor setup.

    Such a failure is the same for every task (login, sandbox), so the
    autonomous loop stops on the first one instead of failing them all.
    """
    if is_cursor_sandbox_error(text):
        return CURSOR_SANDBOX_ERROR
    if is_cursor_auth_error(text):
        return CURSOR_AUTH_ERROR
    return None


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def cursor_error_excerpt(stderr: str, *, limit: int = 300) -> str:
    """First lines of Cursor's error output, one line, redacted, for humans.

    Shown when ``agent`` exits non-zero so the person sees *why* (an expired
    plan, an unknown model, a bad flag…) instead of only "unparseable JSON".
    """
    from ai_company.services.redact import redact_text

    text = _ANSI_RE.sub("", stderr or "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    one = " / ".join(lines)
    one = redact_text(one)
    return one if len(one) <= limit else one[: limit - 1] + "…"


@dataclass(frozen=True)
class RunnerCapture:
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    command: list[str]
    pid: int | None = None


def build_cursor_command(
    prompt: str,
    *,
    config: CursorRunnerConfig | None = None,
    role: str | None = None,
    task_kind: str | None = None,
    workspace: str | Path | None = None,
) -> list[str]:
    cfg = config or load_config().cursor_runner
    executable = cfg.executable
    resolved = shutil.which(executable) or executable
    cmd: list[str] = [resolved]
    if cfg.print_mode_flag:
        cmd.append(cfg.print_mode_flag)
    output_format_flag = getattr(cfg, "output_format_flag", "--output-format")
    if cfg.output_format:
        cmd.extend([output_format_flag, cfg.output_format])
    if task_kind == "replan":
        cmd.extend(["--mode", cfg.supervisor_mode])
    elif is_read_only_kind(task_kind):
        # validation / judge / closure audits / department_work: enforce read-only
        # at the runner, not only via the prompt (evidence only detects after the fact).
        cmd.extend(["--mode", cfg.read_only_mode])
    elif cfg.auto_review:
        cmd.append("--auto-review")
    if cfg.sandbox:
        cmd.extend(["--sandbox", cfg.sandbox])
    if getattr(cfg, "trust_workspace", True):
        cmd.append("--trust")
    model = cfg.model_by_role.get(role or "")
    if model:
        cmd.extend(["--model", model])
    ws = workspace or getattr(cfg, "workspace", None) or str(project_root())
    if ws:
        cmd.extend(["--workspace", str(ws)])
    cmd.append(prompt)
    return cmd


def run_cursor_cli(
    task: Task,
    *,
    stdout_path: Path,
    stderr_path: Path,
    config: AppConfig | None = None,
    timeout_seconds: float | None = None,
    cwd: str | Path | None = None,
    env: dict[str, str] | None = None,
    session: Session | None = None,
    on_heartbeat: Callable[[int], None] | None = None,
) -> RunnerCapture:
    """
    Invoke Cursor agent CLI via Popen (parallel-capable). Never uses shell=True.
    Writes full stdout/stderr to paths even on timeout.
    """
    cfg = config or load_config()
    prompt = build_task_prompt(task, session=session)
    cmd = build_cursor_command(
        prompt,
        config=cfg.cursor_runner,
        role=task.role_required,
        task_kind=str(task.kind),
        workspace=cwd,
    )
    timeout = timeout_seconds
    if timeout is None:
        timeout = float(cfg.cursor_runner.timeout_minutes) * 60.0

    run_env = os.environ.copy()
    if env:
        run_env.update(env)

    try:
        proc = subprocess.Popen(  # noqa: S603 — argv list, shell=False
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=False,
            cwd=str(cwd) if cwd else None,
            env=run_env,
            stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        msg = f"cursor executable not found: {cmd[0]} ({exc})"
        stdout_path.write_text("", encoding="utf-8")
        stderr_path.write_text(msg + "\n", encoding="utf-8")
        return RunnerCapture(
            exit_code=127,
            stdout="",
            stderr=msg,
            timed_out=False,
            command=cmd,
            pid=None,
        )

    pid = proc.pid
    if on_heartbeat is not None:
        try:
            on_heartbeat(pid)
        except Exception:
            pass

    heartbeat_every = max(5.0, float(getattr(cfg.settings.worker, "heartbeat_seconds", 30) or 30))
    deadline = time.monotonic() + float(timeout)
    next_beat = time.monotonic() + heartbeat_every
    timed_out = False

    while True:
        rc = proc.poll()
        if rc is not None:
            break
        now = time.monotonic()
        if now >= deadline:
            timed_out = True
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
            break
        if on_heartbeat is not None and now >= next_beat:
            try:
                on_heartbeat(pid)
            except Exception:
                pass
            next_beat = now + heartbeat_every
        time.sleep(0.2)

    stdout, stderr = proc.communicate() if proc.stdout else ("", "")
    stdout = stdout or ""
    stderr = stderr or ""
    if timed_out:
        stderr = (stderr + "\n[ai-company] hard timeout\n").lstrip("\n")
    stdout_path.write_text(stdout, encoding="utf-8")
    stderr_path.write_text(stderr, encoding="utf-8")
    return RunnerCapture(
        exit_code=None if timed_out else proc.returncode,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        command=cmd,
        pid=pid,
    )
