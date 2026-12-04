"""完了報告書（社長向け・1 枚）: 案件フォルダ直下の 完了報告書.md."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from ai_company.services import org_design as od
from ai_company.services import progress
from ai_company.services.completion_report import REPORT_NAME, report_path
from ai_company.services.project_dirs import project_dir
from ai_company.services.secretary import start_goal
from tests.conftest import run_until_released
from tests.test_org_design import _plan, _start, org_on  # noqa: F401


def test_template_run_writes_the_report(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, "社内向けの勤怠集計CLIツールを作る").project.id
    auto = run_until_released(db_session, pid, max_cycles=300, runner="mock")
    assert auto.release_candidate_id is not None
    path = report_path(pid)
    assert path is not None and path == project_dir(pid) / REPORT_NAME  # type: ignore[operator]
    text = path.read_text(encoding="utf-8")
    for heading in ("## ご依頼", "## 結論", "## 成果物", "## 体制", "## 品質",
                    "## 社長のご判断", "## 残っていること・ご注意", "## 資料の場所"):
        assert heading in text
    assert "**リリース可**" in text
    assert "テスト回答" in text  # the president's answers are listed
    assert "固定の型" in text


def test_designed_org_report_checks_planned_deliverables(
    db_session: Session, org_on: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    monkeypatch.setattr(
        od, "build_mock_org_design", lambda task: _plan(closure_checks=["usability"])
    )
    task = _start(db_session)
    pid = task.project_id
    lines: list[str] = []
    progress.set_progress(False, printer=lines.append)
    progress.set_announce(True)
    try:
        auto = run_until_released(db_session, pid, max_cycles=200, runner="mock")
    finally:
        progress.set_announce(False)
        progress.set_progress(False, printer=None)
    assert auto.release_candidate_id is not None
    path = report_path(pid)
    assert path is not None
    text = path.read_text(encoding="utf-8")
    # the mock writes no files: planned deliverables are flagged, not hidden
    assert "✗（見つかりません） `docs/training/outline.md`" in text
    assert "組織: 研修企画部" in text
    assert "使い勝手（読みやすさ）" in text
    assert any("完了報告書をまとめました" in line for line in lines)
