"""秘書に聞く（記録だけから答える。Worker も LLM も使わない）.

「いま何が止まってる？」「あとどれくらい？」「誰がやってる？」「何ができた？」
「差し戻しは？」「回数は？」「納期は？」「検収は？」「追加指示は？」のような案件の質問と、
「決まりは？」「どれから進める？」「業績は？」のような会社全体の質問に、
DB と案件フォルダの記録から短く答える。
依頼と質問を取り違えて Worker を起動しないよう、質問らしい文を見分ける規則もここに置く。
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import Approval, Project, Task, ValidationResult
from ai_company.enums import TaskKind, TaskStatus

_QUESTION_ENDINGS = ("？", "?", "か", "かな", "の", "ですか", "ますか")
_QUESTION_WORDS = (
    "どう", "なぜ", "なんで", "いつ", "何が", "なにが", "誰が", "だれが", "どれくらい",
    "どのくらい", "あとどれ", "教えて", "知りたい", "止まって", "進んでる", "進捗は",
)
_REQUEST_ENDINGS = ("作って", "作りたい", "ください", "してほしい", "して欲しい", "お願い")


def looks_like_question(text: str) -> bool:
    """依頼ではなく質問らしい文か（迷ったら依頼側に倒さない: 質問として答える）."""
    t = " ".join((text or "").split())
    if not t:
        return False
    if any(t.endswith(e) for e in _REQUEST_ENDINGS):
        return False
    if t.endswith(("？", "?")):
        return True
    return any(w in t for w in _QUESTION_WORDS) or t.endswith(_QUESTION_ENDINGS[2:])


def _project(session: Session, project_id: str | None) -> Project | None:
    if project_id:
        return session.get(Project, project_id)
    from ai_company.services.priorities import sort_projects

    ordered = sort_projects(
        session,
        list(session.scalars(select(Project).where(Project.status == "ACTIVE")).all()),
        newest_first=True,
    )
    active = ordered[0] if ordered else None
    from ai_company.services.archive import latest_project

    return active or latest_project(session)


def _tasks(session: Session, pid: str) -> list[Task]:
    return list(session.scalars(select(Task).where(Task.project_id == pid)).all())


def _who(task: Task) -> str:
    from ai_company.org import unit_label
    from ai_company.ui_ja import role_ja

    return f"{unit_label(task.department_id, task.section_id)} {role_ja(task.role_required)}"


# --- answers -------------------------------------------------------------------


def _stuck(session: Session, project: Project) -> list[str]:
    from ai_company.services.cost_governor import RAISE_LIMIT_ACTION
    from ai_company.services.delivery_state import _explain_block_reason
    from ai_company.services.meeting_questions import numbered_meeting_questions

    tasks = _tasks(session, project.id)
    out: list[str] = []
    pending = list(session.scalars(select(Approval).where(Approval.status == "PENDING")).all())
    for a in pending:
        if a.action == RAISE_LIMIT_ACTION:
            out.append("暴走止め（起動回数の上限）で止まっています。承認待ちに答えると再開できます")
        else:
            out.append(f"承認待ち: {_explain_block_reason(a.reason or '')}")
    for t in tasks:
        if t.status == TaskStatus.BLOCKED:
            out.append(f"停止中の作業「{t.title}」（{_who(t)}）")
        elif t.status == TaskStatus.DEFERRED_BUDGET:
            out.append(f"予算・上限で保留中の作業「{t.title}」")
    for n, q in numbered_meeting_questions(session, project.id):
        out.append(f"社長への確認事項 #{n} {q}（`回答 {n} \"…\"` で答えられます）")
    if not out:
        from ai_company.services.delivery_state import project_delivery_phase

        phase = str(project_delivery_phase(session, project) or "")
        running = [t for t in tasks if t.status == TaskStatus.RUNNING]
        now = f"いま {len(running)} 件を実行中です" if running else "実行中の作業はありません"
        return [f"止まっているものはありません（{phase or '-'}）。{now}。"]
    return ["止まっている理由です:"] + [f"- {x}" for x in out[:8]]


def _remaining(session: Session, project: Project) -> list[str]:
    from ai_company.config import load_config
    from ai_company.services.estimate import _minutes_per_run

    tasks = _tasks(session, project.id)
    work = [t for t in tasks if t.kind == TaskKind.IMPLEMENTATION]
    left = [t for t in work if t.status not in (TaskStatus.DONE, TaskStatus.CANCELLED)]
    if project.status == "DONE":
        return ["この案件は完了しています（完了報告書をご覧ください）。"]
    # 作業 1 件 ≒ 実装 1 + 検証 1〜2 + 判定 1、仕上げの点検に数回
    runs = len(left) * 3 + 4
    cfg = load_config()
    parallel = max(1, cfg.settings.scheduler.max_workers_per_project)
    hours = runs * _minutes_per_run(session) / parallel / 60
    return [
        f"残りの作業は {len(left)}/{len(work)} 件です。",
        f"目安: Worker の起動 あと約 {runs} 回、約 {hours:.1f} 時間"
        "（差し戻しや社長への確認があると延びます）。",
    ]


def _people(session: Session, project: Project) -> list[str]:
    from ai_company.services.org_design import org_brief_lines

    lines = org_brief_lines(session, project.id) or ["組織: 固定の型（開発部・品質保証部など）"]
    running = [t for t in _tasks(session, project.id) if t.status == TaskStatus.RUNNING]
    if running:
        lines.append("いま作業しているのは:")
        lines += [f"- {_who(t)}「{t.title}」" for t in running[:6]]
    else:
        lines.append("いま作業中の担当者はいません。")
    return lines


def _made(session: Session, project: Project) -> list[str]:
    from ai_company.services.completion_report import _deliverable_files, report_path
    from ai_company.services.project_dirs import work_dir

    wdir = work_dir(project.id)
    files = _deliverable_files(wdir)
    out = (
        [f"成果物は {len(files)} ファイルです（{wdir}）。"]
        if files
        else ["成果物のファイルはまだありません。"]
    )
    out += [f"- {f}" for f in files[:10]]
    if len(files) > 10:
        out.append(f"- …ほか {len(files) - 10} ファイル")
    report = report_path(project.id)
    if report is not None and report.exists():
        out.append(f"完了報告書: {report}")
    return out


def _quality(session: Session, project: Project) -> list[str]:
    tasks = _tasks(session, project.id)
    repairs = [t for t in tasks if t.kind == TaskKind.REPAIR]
    fails = list(
        session.scalars(
            select(ValidationResult)
            .join(Task, Task.id == ValidationResult.task_id)
            .where(Task.project_id == project.id, ValidationResult.verdict != "PASS")
            .order_by(ValidationResult.created_at.desc())
        ).all()
    )
    out = [f"差し戻しは {len(repairs)} 件、検証で合格しなかった結果は {len(fails)} 件です。"]
    for vr in fails[:3]:
        first = (vr.findings or [{}])[0]
        note = ""
        if isinstance(first, dict):
            note = str(first.get("message") or first.get("summary") or "")
        out.append(f"- {vr.review_type}: {vr.verdict} {str(note)[:80]}")
    return out


def _runs(session: Session, project: Project) -> list[str]:
    from ai_company.config import load_config
    from ai_company.services.cost_governor import (
        get_budget_snapshot,
        project_run_count,
        project_run_limit,
    )

    cfg = load_config()
    used = project_run_count(session, project.id)
    cap = project_run_limit(session, project.id, cfg)
    snap = get_budget_snapshot(session, cfg)
    cap_text = f"上限 {cap} 回" if cap else "上限なし"
    return [
        f"この案件の Worker 起動は {used} 回です（{cap_text}）。",
        f"直近 1 時間の起動は全体で {snap.hourly_runs} 回"
        f"（上限 {cfg.budget.budget.hourly.max_runs} 回）。",
    ]


def _deadline(session: Session, project: Project) -> list[str]:
    from ai_company.services.deadlines import deadline_of, remaining_text

    due = deadline_of(session, project.id)
    if due is None:
        return ["納期は決まっていません（「納期 12/10」のように決められます）。"]
    if project.status != "ACTIVE":
        return [f"納期は {due.month}/{due.day} でした（いまは進行中ではありません）。"]
    return [f"納期は {remaining_text(due)} です。", *_remaining(session, project)]


def _acceptance(session: Session, project: Project) -> list[str]:
    from ai_company.services.acceptance import accepted_at
    from ai_company.services.completion_report import report_path

    if project.status == "CANCELLED":
        return ["この案件は中止しました。検収はありません。"]
    if project.status != "DONE":
        return ["まだリリース候補になっていません。なったら検収をお願いします。"]
    when = accepted_at(session, project.id)
    if when is not None:
        from ai_company.services.acceptance import accepted_rating

        rating = accepted_rating(session, project.id)
        tail = f"（社長の評価 {rating}/5）" if rating else ""
        return [f"{when:%Y-%m-%d} に検収済みです{tail}。"]
    out = ["リリース候補で、社長の検収待ちです（「検収」で受け取る、「指示 …」で手直し）。"]
    report = report_path(project.id)
    if report is not None and report.exists():
        out.append(f"完了報告書: {report}")
    return out


def _directives(session: Session, project: Project) -> list[str]:
    from ai_company.services.directives import directives_of
    from ai_company.services.redact import single_line

    events = directives_of(session, project.id)
    if not events:
        return ["この案件への追加指示はまだありません（「指示 …」で足せます）。"]
    by_id = {t.id: t for t in _tasks(session, project.id)}
    out = [f"追加指示は {len(events)} 件です。"]
    for e in events:
        meta = e.metadata_json or {}
        job = by_id.get(str(meta.get("task_id") or ""))
        state = "反映済み" if job is not None and job.status == TaskStatus.DONE else "対応中"
        text = single_line(str(meta.get("answer") or ""))[:60]
        out.append(f"- {meta.get('question')}: {text}（{state}）")
    return out


# 会社全体の質問（案件を選ばずに答える）
def _rules_answer(session: Session) -> list[str]:
    from ai_company.services.house_rules import rule_lines

    return ["会社の決まりです。", *[f"- {x}" for x in rule_lines(session)]]


def _order_answer(session: Session) -> list[str]:
    from ai_company.services.deadlines import deadlines, remaining_text
    from ai_company.services.priorities import LEVEL_JA, priorities, sort_projects

    active = sort_projects(
        session, list(session.scalars(select(Project).where(Project.status == "ACTIVE")).all())
    )
    if not active:
        return ["進行中の案件はありません。"]
    levels = priorities(session, [p.id for p in active])
    due = deadlines(session, [p.id for p in active])
    out = ["進める順番です（優先度 → 納期 → 古い順）。"]
    for i, p in enumerate(active, start=1):
        name = " ".join(p.name.split())[:30]
        level = LEVEL_JA.get(levels.get(p.id, "normal"), "通常")
        tail = f"・納期 {remaining_text(due[p.id])}" if p.id in due else ""
        out.append(f"{i}. {name}（{level}{tail}）")
    return out


_CATALOG_ASK = (
    "どこにある", "どこだっけ", "どこに置", "前に作った", "以前作った", "台帳", "成果物一覧",
)
_CATALOG_NOISE = (
    "どこにある", "どこだっけ", "どこに置いた", "どこに置", "前に作った", "以前作った",
    "台帳", "成果物一覧", "どこ", "の", "は", "って", "？", "?", "。", "、",
)


def _catalog_answer(session: Session, question: str) -> list[str]:
    """「前に作った勤怠のツールどこ？」→ 問いの言葉で台帳を探す（無ければ新しい順）."""
    from ai_company.services.catalog import search_catalog

    key = question
    for noise in _CATALOG_NOISE:
        key = key.replace(noise, " ")
    key = " ".join(key.split())
    entries = search_catalog(session, key, limit=3) if key else []
    head = "これに当たりそうです。" if entries else "これまでに作ったもの（新しい順）です。"
    if not entries:
        entries = search_catalog(session, "", limit=5)
    out = [head]
    for e in entries:
        out += e.lines()
    return out if len(out) > 1 else ["まだ案件がありません"]


def _performance_answer(session: Session) -> list[str]:
    from ai_company.services.performance import build_performance

    return build_performance(session, days=30).lines()


_COMPANY_INTENTS: tuple[tuple[tuple[str, ...], Callable[[Session], list[str]]], ...] = (
    (("決まり", "ルール", "方針", "規程"), _rules_answer),
    (("優先", "順番", "どれから", "どの案件から"), _order_answer),
    (("業績", "成績", "実績", "今月", "経営"), _performance_answer),
)

def _timeline(session: Session, project: Project) -> list[str]:
    from ai_company.services.timeline import timeline_lines

    lines = timeline_lines(session, project.id, limit=10)
    return ["これまでの経緯です（新しいものが下）。", *lines]


_INTENTS: tuple[tuple[tuple[str, ...], Callable[[Session, Project], list[str]]], ...] = (
    (("経緯", "これまで", "いきさつ", "何があった"), _timeline),
    (("納期", "期限", "締め切り", "締切", "間に合"), _deadline),
    (("検収", "受け取", "受領", "納品"), _acceptance),
    (("追加指示", "指示"), _directives),
    (("止ま", "停止", "詰ま", "問題", "なぜ", "なんで", "進まない", "block"), _stuck),
    (("いつ", "どれくらい", "どのくらい", "あと", "終わ", "時間", "残り"), _remaining),
    (("誰", "だれ", "担当", "組織", "部署", "体制"), _people),
    (("成果", "でき", "作った", "ファイル", "何を"), _made),
    (("差し戻し", "品質", "検証", "不合格", "レビュー"), _quality),
    (("回数", "予算", "費用", "コスト", "上限"), _runs),
)


def answer(session: Session, question: str, *, project_id: str | None = None) -> str:
    from ai_company.services.status_report import human_summary

    q = question.strip().lower()
    if any(w in q for w in _CATALOG_ASK):
        return "\n".join(_catalog_answer(session, question.strip()))
    for words, company_fn in _COMPANY_INTENTS:
        if any(w in q for w in words):
            return "\n".join(company_fn(session))
    project = _project(session, project_id)
    if project is None:
        return "まだ案件がありません。依頼をどうぞ。"
    head = f"（案件「{' '.join(project.name.split())[:30]}」について）"
    for words, fn in _INTENTS:
        if any(w in q for w in words):
            return "\n".join([head, *fn(session, project)])
    return "\n".join(
        [
            head,
            human_summary(session, project_id=project.id),
            "",
            "（「何が止まってる？」「あとどれくらい？」「誰がやってる？」「何ができた？」"
            "「差し戻しは？」「回数は？」「納期は？」「検収は？」「追加指示は？」"
            "「決まりは？」「どれから進める？」「業績は？」のように聞いていただくと、"
            "要点だけお答えします）",
        ]
    )
