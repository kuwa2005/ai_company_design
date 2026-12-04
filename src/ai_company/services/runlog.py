"""Run log (``--log`` / ``--log-file``): everything needed to debug a run, in one file.

The console shows short progress lines; the run log keeps, in addition:

- an environment header (versions, paths, runner config, whether CURSOR_API_KEY is
  set — never its value);
- every progress line, even with ``--quiet``;
- each Cursor run: the command (prompt replaced by its length), working
  directory, exit code, duration, full stderr and the head of stdout;
- each scheduler cycle's per-task decisions (started / denied / deferred and why);
- the final stop reason and the guidance shown to the person.

Every line is passed through ``redact_text`` (known secret formats, e-mail
addresses, phone numbers and the owner's redact_terms) before it is written.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

_lock = threading.Lock()
_fh: TextIO | None = None
_path: Path | None = None
_project_ids: list[str] = []

STDOUT_HEAD_CHARS = 4_000
STDERR_MAX_CHARS = 20_000


def _now() -> str:
    return datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def default_log_path(command: str) -> Path:
    from ai_company.paths import data_dir

    stamp = datetime.now(UTC).astimezone().strftime("%Y%m%d-%H%M%S")
    return data_dir() / "logs" / f"{stamp}-{command}.log"


def is_active() -> bool:
    return _fh is not None


def current_path() -> Path | None:
    return _path


def _redact(text: str) -> str:
    from ai_company.services.redact import redact_text

    return redact_text(text)


def _write(text: str) -> None:
    if _fh is None:
        return
    with _lock:
        _fh.write(_redact(text))
        if not text.endswith("\n"):
            _fh.write("\n")
        _fh.flush()


def log(message: str) -> None:
    """One line, timestamped."""
    if _fh is None:
        return
    _write(f"[{_now()}] {message}")


def block(title: str, body: str, *, limit: int | None = None) -> None:
    """A titled multi-line block (stderr, guidance…)."""
    if _fh is None:
        return
    text = body or ""
    cut = ""
    if limit is not None and len(text) > limit:
        cut = f"\n…（{len(text) - limit} 文字省略）"
        text = text[:limit]
    _write(f"[{_now()}] ----- {title} -----\n{text.rstrip()}{cut}\n----- /{title} -----")


def data(title: str, value: Any) -> None:
    """A JSON-serialisable value, pretty-printed."""
    if _fh is None:
        return
    try:
        text = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except (TypeError, ValueError):
        text = repr(value)
    block(title, text)


def _agent_version(executable: str) -> str:
    exe = shutil.which(executable)
    if exe is None:
        return f"{executable}: not on PATH"
    try:
        proc = subprocess.run(  # noqa: S603 — argv list, shell=False
            [exe, "--version"], capture_output=True, text=True, timeout=15, check=False
        )
        return f"{exe} ({(proc.stdout or proc.stderr).strip() or 'unknown'})"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"{exe} (version check failed: {exc})"


def open_log(path: Path, *, command: str, argv: list[str] | None = None) -> Path:
    """Start writing the run log and its environment header."""
    global _fh, _path
    close_log()
    path = path.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    _fh = path.open("a", encoding="utf-8")
    _path = path

    from ai_company import __version__
    from ai_company.paths import config_dir, data_dir, project_root

    lines = [
        "=" * 78,
        f"ai-company run log  {_now()}  command={command}",
        "=" * 78,
        f"ai-company: {__version__}",
        f"python: {sys.version.split()[0]} ({sys.executable})",
        f"platform: {platform.platform()}",
        f"cwd: {Path.cwd()}",
        f"project_root: {project_root()}",
        f"data_dir: {data_dir()}",
        f"config_dir: {config_dir()}",
        f"argv: {' '.join(argv if argv is not None else sys.argv)}",
        "Cursor APIキー環境変数: " + ("設定あり" if os.environ.get("CURSOR_API_KEY") else "なし"),
    ]
    try:
        from ai_company.config import load_config

        cfg = load_config()
        lines.append(f"agent: {_agent_version(cfg.cursor_runner.executable)}")
        lines.append(
            "cursor_runner: "
            + json.dumps(cfg.cursor_runner.model_dump(), ensure_ascii=False, default=str)
        )
        cb = cfg.settings.circuit_breaker
        lines.append(
            f"circuit_breaker: failure_threshold={cb.failure_threshold} "
            f"window_minutes={cb.window_minutes} cooldown_minutes={cb.cooldown_minutes}"
        )
        lines.append(f"delivery_mode: {cfg.judge.delivery_mode}")
    except Exception as exc:  # the header must never stop the run
        lines.append(f"config: failed to load ({exc})")
    _write("\n".join(lines))
    return path


def set_project(project_id: str | None) -> None:
    """The run belongs to this project: a copy goes to its folder's logs/ on close."""
    if project_id and _fh is not None and project_id not in _project_ids:
        _project_ids.append(project_id)


def close_log() -> None:
    global _fh, _path
    if _fh is not None:
        with _lock:
            _fh.close()
    path = _path
    _fh = None
    _path = None
    projects = list(_project_ids)
    _project_ids.clear()
    if path is None or not path.exists():
        return
    for project_id in projects:
        try:
            from ai_company.services.project_dirs import project_dir

            base = project_dir(project_id)
            if base is not None and (base / "logs").resolve() != path.parent.resolve():
                (base / "logs").mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, base / "logs" / path.name)
        except Exception:  # a copy failure must never break the command
            pass


def log_cursor_run(
    *,
    task_id: str,
    command: list[str],
    cwd: str | None,
    exit_code: int | None,
    timed_out: bool,
    seconds: float,
    stdout: str,
    stderr: str,
    parse_error: str | None,
) -> None:
    """Everything about one ``agent`` invocation (the prompt only by size)."""
    if _fh is None:
        return
    shown = list(command)
    if shown:
        shown[-1] = f"<prompt {len(command[-1])} chars>"
    log(
        f"Cursor実行  {task_id}  終了コード={exit_code}  タイムアウト={timed_out}  "
        f"所要={seconds:.1f}秒  解析エラー={parse_error}"
    )
    block("command", " ".join(shown) + f"\n(cwd: {cwd})")
    import re

    plain = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", stderr or "")
    block("stderr", plain or "(空)", limit=STDERR_MAX_CHARS)
    block("stdout (先頭)", stdout or "(空)", limit=STDOUT_HEAD_CHARS)


def log_cycle(label: str, details: list[dict[str, str]]) -> None:
    """Per-task scheduler decisions of one cycle (why something was denied/deferred)."""
    if _fh is None or not details:
        return
    data(f"{label} の判断（タスクごと）", details)
