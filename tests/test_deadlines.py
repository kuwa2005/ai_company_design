"""案件の納期."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ai_company import secretary_console as sc
from ai_company.cli import app
from ai_company.services import briefing as br
from ai_company.services import deadlines as dl
from ai_company.services.completion_report import report_path
from ai_company.services.secretary import start_goal
from tests.conftest import run_until_released, stagger_created

BASE = date(2026, 12, 5)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-12-10", date(2026, 12, 10)),
        ("2027/1/3", date(2027, 1, 3)),
        ("12/10", date(2026, 12, 10)),
        ("12月20日", date(2026, 12, 20)),
        ("1/5", date(2027, 1, 5)),  # 過ぎた月日は来年
        ("今日", BASE),
        ("明日", BASE + timedelta(days=1)),
        ("3日後", BASE + timedelta(days=3)),
        ("1週間後", BASE + timedelta(days=7)),
        ("なし", None),
    ],
)
def test_parse(text: str, expected: date | None) -> None:
    assert dl.parse_deadline(text, base=BASE) == expected


def test_parse_rejects() -> None:
    for bad in ("そのうち", "2/30", "13/1"):
        with pytest.raises(ValueError):
            dl.parse_deadline(bad, base=BASE)


def test_remaining_text() -> None:
    assert dl.remaining_text(BASE + timedelta(days=3), ref=BASE) == "12/8（あと 3 日）"
    assert dl.remaining_text(BASE, ref=BASE) == "12/5（今日）"
    assert dl.remaining_text(BASE - timedelta(days=2), ref=BASE) == "12/3（2 日超過）"


def test_set_clear_and_order(db_session: Session, tmp_env: Path) -> None:
    a = start_goal(db_session, "社内向けの勤怠集計CLIツールを作る").project.id
    b = start_goal(db_session, "社内向けの備品管理CLIツールを作る").project.id
    db_session.commit()
    stagger_created(db_session, [a, b])
    assert sc.latest_active_project() == b
    dl.set_deadline(db_session, a, "3日後")
    db_session.commit()
    assert sc.latest_active_project() == a  # 同じ優先度なら納期のある・早い案件から
    dl.set_deadline(db_session, a, "なし")
    db_session.commit()
    assert dl.deadline_of(db_session, a) is None
    assert sc.latest_active_project() == b


def test_briefing_warns_when_due(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, "社内向けの勤怠集計CLIツールを作る").project.id
    dl.set_deadline(db_session, pid, "1週間後")
    b = br.build_briefing(db_session)
    assert not any("納期" in a for a in b.asks)
    assert "（納期 " in b.active[0] and "あと 7 日" in b.active[0]
    dl.set_deadline(db_session, pid, "明日")
    asks = br.build_briefing(db_session).asks
    assert any("納期" in a and "あと 1 日" in a for a in asks), asks


def test_completion_report_compares(db_session: Session, tmp_env: Path) -> None:
    pid = start_goal(db_session, "社内向けの勤怠集計CLIツールを作る").project.id
    dl.set_deadline(db_session, pid, "3日後")
    run_until_released(db_session, pid, max_cycles=300, runner="mock")
    path = report_path(pid)
    assert path is not None
    text = path.read_text(encoding="utf-8")
    assert "納期内（3 日前）" in text


def test_deadline_command_and_console(
    tmp_env: Path, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    pid = start_goal(db_session, "社内向けの勤怠集計CLIツールを作る").project.id
    db_session.commit()
    out = CliRunner().invoke(app, ["納期", "3日後"])
    assert out.exit_code == 0, out.output
    assert "あと 3 日" in out.output
    out = CliRunner().invoke(app, ["deadline", "そのうち"])
    assert out.exit_code == 2
    answers = iter(["納期", "そのうち", "納期", "なし", "終了"])
    sc.run_console(runner="mock", input_fn=lambda _p: next(answers))
    text = capsys.readouterr().out
    assert "（作業中、納期 " in text or "納期 " in text
    assert "納期は「2026-12-10」" in text
    assert "納期を外しました" in text
    db_session.expire_all()
    assert dl.deadline_of(db_session, pid) is None
