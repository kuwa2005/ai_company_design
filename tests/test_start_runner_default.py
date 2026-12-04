"""`start` の既定ランナーは cursor、mock は明示時のみで警告を出す（2026-12-04 社長ログ）.

`start "…資料を作って" --autonomous --log` が --runner 省略で模擬実行になり、
4 秒で「リリース可」と表示されたが成果物が一つも無かった。
"""

from __future__ import annotations

import inspect
from pathlib import Path

from typer.testing import CliRunner

from ai_company.cli import MOCK_NOTICE, app, start_cmd


def test_start_runner_defaults_to_cursor() -> None:
    default = inspect.signature(start_cmd).parameters["runner"].default
    assert default.default == "cursor"


def test_mock_autonomous_run_warns_no_deliverables(tmp_env: Path) -> None:
    out = CliRunner().invoke(
        app,
        ["start", "小さなCLIツールを作る", "--autonomous", "--runner", "mock", "--quiet"],
    )
    assert out.exit_code == 0, out.output
    flat = out.output.replace("\n", "")
    assert "模擬実行" in flat and "成果物" in flat
    assert MOCK_NOTICE[:10] in flat


def test_plan_only_start_has_no_mock_notice(tmp_env: Path) -> None:
    out = CliRunner().invoke(app, ["start", "小さなCLIツールを作る"])
    assert out.exit_code == 0, out.output
    assert "模擬実行（--runner mock）" not in out.output.replace("\n", "")
