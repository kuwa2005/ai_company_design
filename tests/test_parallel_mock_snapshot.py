"""並列 mock 実行のあと、メインセッションが古いスナップショットを読まないこと.

再現: 法務部だけが呼ばれる依頼では、招集見直しと部長所見（法務）が並列で走り、
部長所見が起票した法務の部門作業はメインセッションで単独実行される。以前は
並列実行前に始まった読み取りトランザクション（SQLite WAL）が残り、メイン側から
部長所見が READY のまま見えたため、設計タスクの依存が解けず WAITING で止まっていた。
"""

from __future__ import annotations

import shutil
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.config import clear_config_cache
from ai_company.db.models import Task
from ai_company.enums import TaskKind, TaskStatus
from ai_company.services.autonomous import run_autonomous
from ai_company.services.secretary import start_goal

REPO = Path(__file__).resolve().parents[1]
LEGAL_ONLY_GOAL = "社内向けの勤怠集計CLIツールを作る"


def _use_shipped_config(tmp_env: Path) -> None:
    for name in ("settings.yaml", "budget.yaml", "permissions.yaml"):
        shutil.copy(REPO / "config" / name, tmp_env / "config" / name)
    clear_config_cache()


def test_design_starts_after_parallel_head_brief(db_session: Session, tmp_env: Path) -> None:
    _use_shipped_config(tmp_env)
    # 固定テンプレートの並列実行の再現（組織設計を経由しない）
    started = start_goal(db_session, LEGAL_ONLY_GOAL, org_design=False)
    pid = started.project.id

    briefs = db_session.scalars(
        select(Task).where(Task.project_id == pid, Task.kind == TaskKind.HEAD_BRIEF.value)
    ).all()
    assert briefs, "前提: 部長所見（法務）が起票されること"

    auto = run_autonomous(db_session, project_id=pid, max_cycles=40, runner="mock")

    assert auto.stopped_reason != "max_cycles", auto.stopped_reason
    impl = db_session.scalars(
        select(Task).where(
            Task.project_id == pid, Task.kind == TaskKind.IMPLEMENTATION.value
        )
    ).all()
    assert impl and all(t.status == TaskStatus.DONE for t in impl), [
        (t.title, t.status) for t in impl
    ]
