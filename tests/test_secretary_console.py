"""秘書との対話（引数なしの ``ai-company``）と短いコマンド."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app

GOAL = "社内向けの勤怠集計CLIツールを作る"


def _inputs(*answers: str) -> Any:
    it: Iterator[str] = iter(answers)
    prompts: list[str] = []

    def fn(prompt: str) -> str:
        prompts.append(prompt)
        try:
            return next(it)
        except StopIteration:
            raise EOFError from None

    fn.prompts = prompts  # type: ignore[attr-defined]
    return fn


def test_greets_and_asks_what_to_do(tmp_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sc.run_console(runner="mock", input_fn=_inputs("終了"))
    out = capsys.readouterr().out
    assert "秘書です" in out
    assert "今日は何をしましょうか？" in out
    assert "進行中の案件はありません" in out
    assert "1) 会社の決まりを見る・決める" in out and "2) 終了" in out


def test_free_text_becomes_a_request_after_confirmation(
    tmp_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sc.run_console(runner="mock", input_fn=_inputs(GOAL, "", "", "q"))
    out = capsys.readouterr().out
    assert f"「{GOAL}」を新しい依頼として承ります" in out
    assert "ほかに何をしましょうか？" in out
    folders = list((tmp_env / "projects").iterdir())
    assert len(folders) == 1
    assert list((folders[0] / "logs").iterdir()), "a run log is always kept"


def test_declined_request_starts_nothing(
    tmp_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sc.run_console(runner="mock", input_fn=_inputs(GOAL, "", "n", "終了"))
    assert "取りやめました" in capsys.readouterr().out
    assert not (tmp_env / "projects").exists() or not any((tmp_env / "projects").iterdir())


def _fake_state(**kw: Any) -> sc._State:
    base: dict[str, Any] = {
        "project_id": "p-1",
        "project_name": "とても長い依頼文" * 10,
        "project_status": "ACTIVE",
        "phase": "awaiting_decision",
        "open_questions": [(1, "対象部署は？")],
        "active_projects": [("p-1", "x")],
    }
    base.update(kw)
    return sc._State(**base)


def test_answering_the_last_question_offers_to_continue(
    tmp_env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    states = [_fake_state(), _fake_state(open_questions=[]), _fake_state(open_questions=[])]
    monkeypatch.setattr(sc.SecretaryConsole, "_state", lambda self: states.pop(0))
    calls: list[tuple[str, Any]] = []
    monkeypatch.setattr(
        sc, "run_answer", lambda n, a, project_id: calls.append(("answer", (n, a, project_id)))
    )
    monkeypatch.setattr(sc, "run_resume", lambda pid, **_kw: calls.append(("resume", pid)))

    sc.SecretaryConsole(input_fn=_inputs("1", "総務部", "はい"), runner="mock").run()
    out = capsys.readouterr().out
    assert calls == [("answer", (1, "総務部", "p-1")), ("resume", "p-1")]
    assert "確認事項はすべて回答済みです" in out
    assert "とても長い依頼文" in out and "…" in out  # long names are shortened


def test_words_map_to_menu_actions(
    tmp_env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        sc.SecretaryConsole, "_state", lambda self: _fake_state(open_questions=[])
    )
    resumed: list[str] = []
    monkeypatch.setattr(sc, "run_resume", lambda pid, **_kw: resumed.append(pid))
    requested: list[str] = []
    monkeypatch.setattr(sc, "run_request", lambda goal, runner: requested.append(goal))

    sc.SecretaryConsole(input_fn=_inputs("続き", "9", "おわり"), runner="mock").run()
    out = capsys.readouterr().out
    assert resumed == ["p-1"]
    assert requested == []
    assert "その番号はありません" in out


def test_ctrl_d_ends_politely(tmp_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sc.run_console(runner="mock", input_fn=_inputs())
    assert "また声をかけてください" in capsys.readouterr().out


def test_bare_request_text_routes_to_the_request_command(
    tmp_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(sc, "run_request", lambda goal, runner="cursor": seen.append(goal))
    out = CliRunner().invoke(app, [GOAL])
    assert out.exit_code == 0, out.output
    assert seen == [GOAL]


def test_mistyped_command_still_errors(tmp_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr(sc, "run_request", lambda goal, runner="cursor": seen.append(goal))
    out = CliRunner().invoke(app, ["statsu"])
    assert out.exit_code != 0
    assert seen == []


def test_no_args_opens_the_console(tmp_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[bool] = []
    monkeypatch.setattr(sc, "run_console", lambda **_: opened.append(True))
    out = CliRunner().invoke(app, [])
    assert out.exit_code == 0, out.output
    assert opened == [True]


def test_more_menu_groups_secondary_items(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    from ai_company.services.secretary import start_goal

    start_goal(db_session, GOAL)
    db_session.commit()
    console = sc.SecretaryConsole(runner="mock", input_fn=lambda _p: "終了")
    menu = console._menu(console._state())
    actions = [a for a, _ in menu.items]
    assert "more" in actions and "rules" not in actions and "report" not in actions
    more = [a for a, _ in menu.more]
    assert {"report", "rules", "performance"} <= set(more)
    number = actions.index("more") + 1
    rules_at = more.index("rules") + 1
    answers = iter([str(number), str(rules_at), "3", str(number), "", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    out = capsys.readouterr().out
    assert "会社の決まりです" in out  # その他 → 決まり


def test_help_shows_what_the_secretary_can_do(
    tmp_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sc.run_console(runner="mock", input_fn=_inputs("?", "何ができる？", "メニュー", "終了"))
    out = capsys.readouterr().out
    assert "（「?」で使い方）" in out
    assert out.count("秘書にできること") == 2  # 「?」と「何ができる？」
    assert "「検収」（評価 1〜5 とひとこと）" in out
    assert "新しい依頼として承ります" not in out  # どれも依頼にはならない


def test_guide_command() -> None:
    out = CliRunner().invoke(app, ["使い方"])
    assert out.exit_code == 0, out.output
    assert "秘書にできること" in out.output and "ai-company --help" in out.output
