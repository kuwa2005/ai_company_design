"""Human-visible progress lines for long-running CLI loops."""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TextIO

_enabled: bool = False
# 秘書の節目の報告（milestones）。技術的な進捗を止めても（--quiet）、対話では出す
_announce: bool = False
_stream: TextIO = sys.stderr
_printer: Callable[[str], None] | None = None


def set_progress(
    enabled: bool,
    *,
    stream: TextIO | None = None,
    printer: Callable[[str], None] | None = None,
) -> None:
    global _enabled, _stream, _printer
    _enabled = enabled
    if stream is not None:
        _stream = stream
    _printer = printer


def set_announce(enabled: bool) -> None:
    global _announce
    _announce = enabled


def announce(message: str) -> None:
    """節目の報告: 進捗表示がオン、または対話で announce がオンのときに出す."""
    from ai_company.services import runlog

    runlog.log(message)
    if not (_enabled or _announce):
        return
    ts = datetime.now(UTC).strftime("%H:%M:%S")
    line = f"[{ts}] {message}"
    if _printer is not None:
        _printer(line)
        return
    print(line, file=_stream, flush=True)


def progress_enabled() -> bool:
    return _enabled


def emit(message: str) -> None:
    from ai_company.services import runlog

    runlog.log(message)  # the run log keeps every line, even with --quiet
    if not _enabled:
        return
    ts = datetime.now(UTC).strftime("%H:%M:%S")
    line = f"[{ts}] {message}"
    if _printer is not None:
        _printer(line)
        return
    print(line, file=_stream, flush=True)
