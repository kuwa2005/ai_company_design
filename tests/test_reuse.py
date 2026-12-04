"""社内資産の再利用（過去の成果物を土台にして始める）."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.db.models import AuditEvent, Project
from ai_company.services import reuse
from ai_company.services.acceptance import accept_project
from ai_company.services.project_dirs import work_dir
from ai_company.services.secretary import start_goal
from ai_company.services.timeline import timeline_lines
from tests.conftest import run_until_released

OLD = "社内向けの勤怠集計CLIツールを作る"
NEW = "社内向けの勤怠集計CLIツールを作る（部署別の小計つき）"


def _past(session: Session, *, rating: int | None = 4) -> str:
    pid = start_goal(session, OLD).project.id
    run_until_released(session, pid, max_cycles=300, runner="mock")
    work = work_dir(pid)
    assert work is not None
    (work / "src").mkdir(exist_ok=True)
    (work / "src" / "tally.py").write_text("print('tally')\n", encoding="utf-8")
    (work / "README.md").write_text("# 勤怠集計\n", encoding="utf-8")
    (work / "node_modules").mkdir(exist_ok=True)
    (work / "node_modules" / "junk.js").write_text("x", encoding="utf-8")
    if rating is not None:
        accept_project(session, pid, rating=rating)
    session.commit()
    return pid


def test_suggest_base(db_session: Session, tmp_env: Path) -> None:
    assert reuse.suggest_base(db_session, NEW) is None
    pid = _past(db_session)
    cand = reuse.suggest_base(db_session, NEW)
    assert cand is not None and cand.project_id == pid
    expected = len(reuse._files(work_dir(pid)))  # tally.py・README（node_modules は除く）ほか
    assert cand.state == "検収済み" and cand.rating == 4 and cand.files == expected >= 2
    assert reuse.suggest_base(db_session, "新人研修の資料を作る") is None


def test_low_rated_work_is_not_suggested(db_session: Session, tmp_env: Path) -> None:
    _past(db_session, rating=2)
    assert reuse.suggest_base(db_session, NEW) is None


def test_new_project_starts_from_the_base(db_session: Session, tmp_env: Path) -> None:
    base = _past(db_session)
    reuse.set_pending_base(base)
    new = start_goal(db_session, NEW).project.id
    assert reuse.take_pending_base() is None  # consumed
    work = work_dir(new)
    assert work is not None
    assert (work / "src" / "tally.py").read_text(encoding="utf-8") == "print('tally')\n"
    assert not (work / "node_modules").exists()
    event = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "project_based_on")
    ).one()
    n = len(reuse._files(work_dir(base)))
    assert event.metadata_json == {"base_project_id": base, "copied_files": n}
    assert any(f"土台に複製（{n} ファイル）" in x for x in timeline_lines(db_session, new))
    # the copied files are in git's first commit, so later diffs show only new work
    if (work / ".git").exists():
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=work, capture_output=True, text=True
        )
        assert status.stdout.strip() == ""


def test_console_offers_the_base(
    tmp_env: Path,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    base = _past(db_session)
    seen: dict[str, object] = {}

    def fake_run_request(goal: str, *, runner: str = "cursor") -> str | None:
        seen["goal"] = goal
        seen["pending"] = reuse.take_pending_base()
        return None

    monkeypatch.setattr(sc, "run_request", fake_run_request)
    # 依頼 → 完成の目安（省略）→ 土台にする → 始める → 終了
    answers = iter([f"依頼 {NEW}", "", "y", "", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    out = capsys.readouterr().out
    assert "が似ています" in out and "土台にします" in out
    assert seen["pending"] == base
    assert "土台（社長の指定）" in str(seen["goal"])


def test_request_command_base_option(tmp_env: Path, db_session: Session) -> None:
    base = _past(db_session)
    out = CliRunner().invoke(app, ["依頼", NEW, "--runner", "mock", "--base", "NOPE"])
    assert out.exit_code == 2 and "見つかりません" in out.output
    out = CliRunner().invoke(app, ["依頼", NEW, "--runner", "mock", "--base", base])
    assert out.exit_code == 0, out.output
    db_session.expire_all()
    newest = db_session.scalars(select(Project).order_by(Project.created_at.desc())).first()
    assert newest is not None and newest.id != base
    assert "土台（社長の指定）" in (newest.goal or "")
    work = work_dir(newest.id)
    assert work is not None and (work / "README.md").exists()
