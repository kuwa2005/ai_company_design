"""完了報告書（社長向け・1 枚）.

リリース候補（``release/<案件ID>.md``）は検証の証跡を並べた技術資料。社長が最初に読むのは
こちら: 依頼・結論・成果物の場所・体制・品質・社長の判断・残っていること・教訓を
案件フォルダ直下の ``完了報告書.md`` に書く。DB と案件フォルダから作る（LLM は使わない）。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import OrgHistory, Project, Task
from ai_company.enums import TaskKind, TaskStatus

REPORT_NAME = "完了報告書.md"
_MAX_FILES = 40


def _constraints(task: Task) -> dict[str, Any]:
    raw = task.constraints
    if isinstance(raw, str) and raw.strip().startswith("{"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}
    return raw if isinstance(raw, dict) else {}


def _md(text: Any) -> str:
    from ai_company.services.redact import redact_text, single_line

    return single_line(redact_text(str(text or ""))).replace("|", "／")


def _deliverable_files(work: Path | None) -> list[str]:
    if work is None or not work.is_dir():
        return []
    files = sorted(
        str(p.relative_to(work))
        for p in work.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(work).parts
    )
    return files


def report_path(project_id: str) -> Path | None:
    from ai_company.services.project_dirs import project_dir

    folder = project_dir(project_id)
    return folder / REPORT_NAME if folder is not None else None


def write_completion_report(session: Session, project_id: str) -> Path | None:
    from ai_company.services.closure_loops import CLOSURE_KINDS
    from ai_company.services.meeting_questions import (
        numbered_meeting_questions,
        resolved_meeting_questions,
    )
    from ai_company.services.org_design import (
        CLOSURE_CHECK_JA,
        org_brief_lines,
        project_deliverables,
    )
    from ai_company.services.project_dirs import project_dir, work_dir

    project = session.get(Project, project_id)
    folder = project_dir(project_id)
    if project is None or folder is None:
        return None
    tasks = list(session.scalars(select(Task).where(Task.project_id == project_id)).all())
    work = [t for t in tasks if t.kind == TaskKind.IMPLEMENTATION]
    done = [t for t in work if t.status == TaskStatus.DONE]
    repairs = [t for t in tasks if t.kind == TaskKind.REPAIR]
    open_q = numbered_meeting_questions(session, project_id)
    answers = resolved_meeting_questions(session, project_id)

    lines: list[str] = [f"# 完了報告書 — {_md(project.name)}", ""]
    lines.append(f"作成: {datetime.now():%Y-%m-%d %H:%M}（秘書）　案件ID: {project.id}")
    lines += ["", "## ご依頼", ""]
    lines += [f"> {_md(line)}" for line in (project.goal or "").splitlines() if line.strip()]

    lines += ["", "## 結論", ""]
    all_done = bool(work) and len(done) == len(work)
    if str(project.status) == "CANCELLED":
        lines.append(
            f"この案件は社長の判断で**中止**しました（作業 {len(done)}/{len(work)} 件まで完了）。"
            "できている成果物と記録はこのフォルダに残しています。"
        )
    elif all_done and not open_q:
        lines.append(
            "作業はすべて品質保証部の独立検証を通り、出荷前の点検も終わりました。"
            "**リリース可**です。"
        )
    elif all_done:
        lines.append(
            f"作業と点検は終わりましたが、社長への確認事項が {len(open_q)} 件残っています。"
            "回答をいただくまで、リリースは保留です。"
        )
    else:
        lines.append(f"作業 {len(done)}/{len(work)} 件が完了しています（未完了あり）。")

    if str(project.status) == "DONE":
        from ai_company.services.acceptance import (
            accepted_at,
            accepted_note,
            accepted_rating,
        )

        when = accepted_at(session, project_id)
        if when is not None:
            note = accepted_note(session, project_id)
            rating = accepted_rating(session, project_id)
            bits = ([f"評価 {rating}/5"] if rating else []) + ([_md(note)] if note else [])
            memo = f"（{'・'.join(bits)}）" if bits else ""
            lines.append(f"\n社長が {when:%Y-%m-%d %H:%M}（UTC）に**検収**しました{memo}。")
        else:
            lines.append(
                "\n社長の**検収**をお待ちしています。受け取るなら `ai-company 検収`、"
                "手直しは `ai-company 指示 \"…\"` でお知らせください。"
            )

    from ai_company.services.deadlines import deadline_of, fmt

    due = deadline_of(session, project_id)
    if due is not None:
        from ai_company.db.models import Artifact

        first_rc = session.scalar(
            select(Artifact.created_at)
            .where(Artifact.project_id == project_id, Artifact.kind == "release_candidate")
            .order_by(Artifact.created_at.asc())
            .limit(1)
        )
        if first_rc is not None:
            from datetime import UTC

            rc_day = first_rc.replace(tzinfo=UTC).astimezone().date()
            diff = (due - rc_day).days
            verdict = (
                f"納期内（{diff} 日前）"
                if diff > 0
                else "納期当日" if diff == 0 else f"**納期を {-diff} 日超過**"
            )
            lines.append(
                f"\n納期 {fmt(due)} に対し、リリース候補になったのは {fmt(rc_day)}（{verdict}）。"
            )
        else:
            lines.append(f"\n納期: {fmt(due)}")

    lines += ["", "## 成果物", ""]
    wdir = work_dir(project_id)
    files = _deliverable_files(wdir)
    planned = project_deliverables(session, project_id)
    if planned:
        for rel in planned:
            mark = "✓" if rel in files else "✗（見つかりません）"
            lines.append(f"- {mark} `{rel}`")
        others = [f for f in files if f not in planned]
        if others:
            lines.append(f"- そのほか {len(others)} ファイル（`work/` 配下）")
    elif files:
        lines += [f"- `{f}`" for f in files[:_MAX_FILES]]
        if len(files) > _MAX_FILES:
            lines.append(f"- …ほか {len(files) - _MAX_FILES} ファイル")
    else:
        lines.append("- `work/` に成果物のファイルはありません（模擬実行、または作業場所が別）")
    if wdir is not None:
        lines.append(f"\n場所: `{wdir}`")

    lines += ["", "## 体制", ""]
    org = org_brief_lines(session, project_id)
    lines += [f"- {_md(x)}" for x in org] or ["- 固定の型（開発部・品質保証部など）で進めました"]

    lines += ["", "## 品質", ""]
    lines.append(f"- 作業 {len(done)}/{len(work)} 件が品質保証部の独立検証・判定を通過")
    lines.append(f"- 差し戻し（修正のやり直し）: {len(repairs)} 件")
    checks: dict[str, list[str]] = {}
    for t in tasks:
        if t.kind not in CLOSURE_KINDS or t.status != TaskStatus.DONE:
            continue
        data = _constraints(t)
        phase = str(data.get("closure_phase") or t.kind)
        verdict = str(data.get("closure_verdict") or "")
        checks.setdefault(phase, []).append(verdict)
    for phase, verdicts in checks.items():
        gaps = verdicts.count("GAPS")
        tail = f"（残件を見つけて対応 {gaps} 回）" if gaps else "（問題なし）"
        lines.append(f"- 出荷前の点検「{CLOSURE_CHECK_JA.get(phase, phase)}」{tail}")

    lines += ["", "## 社長のご判断", ""]
    from ai_company.services.directives import directives_of

    by_id = {t.id: t for t in tasks}
    directive_lines = []
    for event in directives_of(session, project_id):
        meta = event.metadata_json or {}
        job = by_id.get(str(meta.get("task_id") or ""))
        state = "反映済み" if job is not None and job.status == TaskStatus.DONE else "対応中"
        text = " ".join(str(meta.get("answer") or "").split())
        directive_lines.append(f"- {_md(str(meta.get('question') or ''))}: {_md(text)}（{state}）")
    if answers:
        lines += [f"- {_md(q)} → {_md(a)}" for q, a in answers.items()]
    lines += directive_lines
    if not answers and not directive_lines:
        lines.append("- ありません")

    lines += ["", "## 残っていること・ご注意", ""]
    leftover: list[str] = [
        f"確認事項 #{n} {_md(q)}（`ai-company 回答 {n} \"…\"`）" for n, q in open_q
    ]
    stopped = [t for t in work if t.status in (TaskStatus.CANCELLED, TaskStatus.BLOCKED)]
    if stopped:
        leftover.append(f"取り消し・停止した作業 {len(stopped)} 件（`ai-company 状況` で確認）")
    leftover.append(
        "成果物は伏せ字化の規則に当たらない機密（顧客名など）を含む場合があります。"
        "社外に出す前にご確認ください"
    )
    lines += [f"- {x}" for x in leftover]

    history = session.scalars(
        select(OrgHistory)
        .where(OrgHistory.project_id == project_id)
        .order_by(OrgHistory.created_at.desc())
    ).first()
    lessons = ((history.outcome or {}).get("lessons") or []) if history else []
    if lessons:
        lines += ["", "## 教訓（次の組織設計で参考にします）", ""]
        lines += [f"- {_md(x)}" for x in lessons]

    lines += [
        "",
        "## 資料の場所（このフォルダ）",
        "",
        "- `work/` 成果物 / `minutes/` 議事録 / `release/` リリース候補（検証の証跡）",
        "- `logs/` 実行ログ / `executions/` 実行記録 / `project.json` 記録一式",
        "- 書き出し（エクスポート）は、このフォルダをコピーするだけです",
        "",
    ]
    path = folder / REPORT_NAME
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
