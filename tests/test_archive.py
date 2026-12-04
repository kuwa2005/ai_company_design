"""案件のアーカイブ・復活・削除・やり直し."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.db.models import Project
from ai_company.enums import ProjectStatus
from ai_company.services import archive as ar
from ai_company.services import briefing as br
from ai_company.services.catalog import search_catalog
from ai_company.services.project_dirs import find_project_dir
from ai_company.services.secretary import start_goal
from ai_company.services.stocktake import close_project
from ai_company.services.timeline import timeline_lines
from tests.conftest import stagger_created

GOAL = "社内向けの勤怠集計CLIツールを作る"
GOAL2 = "社内向けの在庫管理Webアプリを作る"


def _two(session: Session) -> tuple[str, str]:
    a = start_goal(session, GOAL).project.id
    b = start_goal(session, GOAL2).project.id
    session.commit()
    stagger_created(session, [a, b])
    return a, b


def test_archive_hides_and_restore_brings_back(db_session: Session, tmp_env: Path) -> None:
    a, b = _two(db_session)
    with pytest.raises(ValueError, match="進行中"):
        ar.archive_project(db_session, b)
    close_project(db_session, b, reason="テスト")
    ar.archive_project(db_session, b)
    assert ar.is_archived(db_session, b)
    assert ar.latest_project(db_session).id == a  # type: ignore[union-attr]
    assert b not in {e.project_id for e in search_catalog(db_session)}
    assert b in {e.project_id for e in search_catalog(db_session, include_archived=True)}
    assert not any(GOAL2[:10] in x for x in br.build_briefing(db_session).lines())
    assert "在庫管理" in "\n".join(ar.archive_lines(db_session))
    assert "アーカイブしました" in "\n".join(timeline_lines(db_session, b))

    ar.unarchive_project(db_session, b)
    assert not ar.is_archived(db_session, b)
    assert ar.latest_project(db_session).id == b  # type: ignore[union-attr]
    assert ar.archive_lines(db_session) == ["アーカイブした案件はありません。"]


def test_delete_moves_folder_to_trash_and_keeps_records(
    db_session: Session, tmp_env: Path
) -> None:
    _a, b = _two(db_session)
    folder = find_project_dir(b)
    assert folder is not None and folder.is_dir()
    close_project(db_session, b)
    with pytest.raises(ValueError, match="アーカイブ"):
        ar.delete_project(db_session, b)
    ar.archive_project(db_session, b)
    moved = ar.delete_project(db_session, b)
    assert moved is not None and moved.is_dir() and moved.parent.name == "trash"
    assert not folder.exists()
    assert b in ar.deleted_project_ids(db_session)
    assert not ar.archived_projects(db_session)
    assert db_session.get(Project, b) is not None  # 記録は残る
    assert b not in {e.project_id for e in search_catalog(db_session, include_archived=True)}


def test_archive_finished_and_cli(tmp_env: Path, db_session: Session) -> None:
    a, b = _two(db_session)
    close_project(db_session, a)
    db_session.commit()
    cli = CliRunner()
    out = cli.invoke(app, ["アーカイブ", "--finished"])
    assert out.exit_code == 0, out.output
    assert a in out.output and b not in out.output
    out = cli.invoke(app, ["アーカイブ一覧"])
    assert a in out.output
    out = cli.invoke(app, ["削除", b, "--yes"])
    assert out.exit_code == 2  # 進行中・未アーカイブは削除できない
    out = cli.invoke(app, ["削除", a], input="n\n")
    assert "取りやめました" in out.output
    out = cli.invoke(app, ["復活", a])
    assert out.exit_code == 0 and "戻しました" in out.output
    db_session.expire_all()
    assert not ar.is_archived(db_session, a)


def test_redo_closes_archives_and_restarts(tmp_env: Path, db_session: Session) -> None:
    a = start_goal(db_session, GOAL).project.id
    db_session.commit()
    out = CliRunner().invoke(
        app, ["やり直し", "--project", a, "--goal", GOAL + "（CSV 出力つき）", "--yes",
              "--runner", "mock"],
    )
    assert out.exit_code == 0, out.output
    db_session.expire_all()
    old = db_session.get(Project, a)
    assert old is not None and old.status == ProjectStatus.CANCELLED
    assert ar.is_archived(db_session, a)
    new = ar.latest_project(db_session)
    assert new is not None and new.id != a and "CSV 出力つき" in (new.goal or new.name)
    assert any("やり直しとして" in x for x in timeline_lines(db_session, new.id))


def test_console_archive_and_restore(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    a, b = _two(db_session)
    close_project(db_session, b)
    db_session.commit()
    # 選択中は進行中の案件なので、終わった案件をまとめてアーカイブ → 一覧から戻す
    answers = iter(["アーカイブ", "y", "アーカイブを見る", "1", "1", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    out = "".join(capsys.readouterr().out.split())
    assert "進行中の案件はアーカイブできません" in out
    assert "1件をアーカイブしました" in out
    assert "アーカイブした案件です" in out and "を戻しました" in out
    db_session.expire_all()
    assert not ar.is_archived(db_session, b)


def test_console_delete_needs_explicit_yes(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    _a, b = _two(db_session)
    close_project(db_session, b)
    ar.archive_project(db_session, b)
    db_session.commit()
    answers = iter(["アーカイブを見る", "1", "2", "", "終了"])  # 空 Enter は削除しない
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    assert "削除しませんでした" in capsys.readouterr().out
    db_session.expire_all()
    assert b not in ar.deleted_project_ids(db_session)


def test_looks_like_redo() -> None:
    assert ar.looks_like_redo("やり直し") and ar.looks_like_redo("最初からやり直して。")
    assert ar.looks_like_redo("作り直し") and ar.looks_like_redo(" redo ")
    assert not ar.looks_like_redo("ログイン画面のボタン配置を全部やり直してほしい")
    assert not ar.looks_like_redo("CSV 出力も") and not ar.looks_like_redo("")


def test_cli_directive_refuses_bare_redo_word(tmp_env: Path, db_session: Session) -> None:
    pid = start_goal(db_session, GOAL).project.id
    db_session.commit()
    cli = CliRunner()
    out = cli.invoke(app, ["指示", "やり直し", "--project", pid])
    assert out.exit_code == 2 and "ai-company やり直し" in out.output
    from ai_company.services.directives import directives_of

    db_session.expire_all()
    assert not directives_of(db_session, pid)
    out = cli.invoke(app, ["指示", "やり直し", "--project", pid, "--as-directive"])
    assert out.exit_code == 0, out.output


def test_console_directive_redo_word_asks_first(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    pid = start_goal(db_session, GOAL).project.id
    db_session.commit()
    ran: list[str] = []
    original = sc.run_request
    sc.run_request = lambda goal, **_kw: ran.append(goal) or None  # type: ignore[assignment]
    try:
        # 指示の欄に「やり直し」→ 確かめる → 1) 案件をやり直す → 依頼文はそのまま → はい
        answers = iter(["指示", "やり直し", "1", "", "y", "終了"])
        sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    finally:
        sc.run_request = original
    out = "".join(capsys.readouterr().out.split())
    assert "案件そのもののやり直し" in out
    assert ran == [GOAL]
    db_session.expire_all()
    assert ar.is_archived(db_session, pid)
    from ai_company.services.directives import directives_of

    assert not directives_of(db_session, pid)


def test_redo_link_is_recorded_when_the_new_project_is_created(
    db_session: Session, tmp_env: Path
) -> None:
    a = start_goal(db_session, GOAL).project.id
    ar.prepare_redo(db_session, a)
    ar.set_pending_redo(a)
    try:
        b = start_goal(db_session, GOAL).project.id
    finally:
        ar.set_pending_redo(None)
    assert any("やり直しとして" in x for x in timeline_lines(db_session, b))
    assert any("やり直しました" in x for x in timeline_lines(db_session, a))
