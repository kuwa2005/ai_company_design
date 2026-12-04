"""秘書との対話（引数なしの ``ai-company``）.

社長はパラメーターを覚えなくてよい。秘書がまず「何をしましょうか？」と聴き、
いまの状況（進行中の案件・社長への確認事項・承認待ち）から選択肢を出す。
番号でも日本語でも答えられ、それ以外の文章は新しい依頼として（確認のうえ）受け付ける。

実際の処理は既存のコマンド（start / scheduler continue / decide / status /
approval / org）をそのまま呼ぶ。案件 ID・ランナー・自動実行・ログは秘書が決める。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import typer
from sqlalchemy import select

InputFn = Callable[[str], str]

_RESUME_WORDS: tuple[str, ...] = ("続き", "続けて", "進めて", "再開", "続行", "resume", "continue")
_STATUS_WORDS: tuple[str, ...] = ("状況", "進捗", "どう", "status")
_ANSWER_WORDS: tuple[str, ...] = ("回答", "答え", "確認事項", "answer")
_APPROVAL_WORDS: tuple[str, ...] = ("承認", "approval")
_ORG_WORDS: tuple[str, ...] = ("組織", "org")
_DIRECTIVE_PREFIXES: tuple[str, ...] = ("指示 ", "指示　", "指示:", "指示：", "追加指示")
_DIRECTIVE_WORDS: tuple[str, ...] = ("指示", "instruct")
# 「その他」にまとめる用件と、その短い名前（言葉での指定はメニューに無くても効く）
_SECONDARY: dict[str, str] = {
    "org": "組織",
    "report": "報告",
    "history": "過去の教訓",
    "performance": "業績",
    "rules": "決まり",
    "priority": "優先度",
    "deadline": "納期",
    "budget": "予算",
    "midpoint": "中間報告",
    "timeline": "経緯",
    "catalog": "成果物の台帳",
    "switch": "切り替え",
    "redo": "やり直し",
    "archives": "アーカイブ",
}
_ARCHIVES_WORDS: tuple[str, ...] = (
    "アーカイブ一覧", "アーカイブを見", "アーカイブを開", "復活", "保管庫", "削除", "archives"
)
_ARCHIVE_WORDS: tuple[str, ...] = ("アーカイブ", "片付け", "片づけ", "archive")
_REDO_WORDS: tuple[str, ...] = ("やり直", "最初から", "作り直", "redo")
_RESUME_ALL_WORDS: tuple[str, ...] = ("全部", "全案件を進", "まとめて", "すべて進", "resume all")
_CATALOG_WORDS: tuple[str, ...] = ("台帳", "成果物一覧", "作ったもの", "catalog")
_TIMELINE_WORDS: tuple[str, ...] = ("経緯", "これまで", "いきさつ", "履歴を", "timeline")
_MIDPOINT_WORDS: tuple[str, ...] = ("中間報告", "中間確認", "途中で見", "midpoint")
_BUDGET_WORDS: tuple[str, ...] = ("予算", "上限", "budget")
_DEADLINE_WORDS: tuple[str, ...] = ("納期", "期限", "締め切り", "締切", "deadline")
_PRIORITY_WORDS: tuple[str, ...] = ("優先", "至急", "後回し", "priority")
_RULES_WORDS: tuple[str, ...] = ("決まり", "ルール", "方針", "規程", "rules")
_PERFORMANCE_WORDS: tuple[str, ...] = ("業績", "成績", "経営", "performance")
_ACCEPT_WORDS: tuple[str, ...] = ("検収", "受け取", "受領", "accept")
_CLOSE_WORDS: tuple[str, ...] = ("閉じる", "中止", "棚卸", "整理", "close")
_REPORT_WORDS: tuple[str, ...] = ("報告", "日報", "全案件", "まとめ", "report")
_HISTORY_WORDS: tuple[str, ...] = ("教訓", "実績", "過去の組織", "履歴", "history")
_SWITCH_WORDS: tuple[str, ...] = ("切り替え", "切替", "案件を選", "switch")
_QUIT_WORDS: tuple[str, ...] = ("終了", "おわり", "終わり", "やめる", "q", "quit", "exit", "bye")
_HELP_WORDS: tuple[str, ...] = (
    "?", "？", "help", "ヘルプ", "使い方", "できること", "何ができる", "なにができる",
)
_MENU_WORDS: tuple[str, ...] = ("メニュー", "menu")

# 「?」「使い方」で出す、秘書にできることの早見表（言葉の例つき）
GUIDE_LINES: tuple[str, ...] = (
    "秘書にできること（番号のほか、「」内の言葉でも頼めます）:",
    "  依頼する   作ってほしいものをそのまま入力（例: 社内向けの勤怠集計ツールを作って）",
    "             質問と間違えそうなときは「依頼 ○○」。似た過去の成果物があれば土台にできます",
    "  進める     「続き」「全部進めて」　優先度「優先」・納期「納期」",
    "  答える     「回答」（確認事項）・「承認」（承認待ち）",
    "  受け取る   「検収」（評価 1〜5 とひとこと）・手直しは「指示 ○○も入れて」",
    "  見る       「状況」「経緯」「組織」「報告」「台帳」（これまでに作ったもの）",
    "  聞く       「何が止まってる？」「納期は？」「業績は？」など ？ で終わる文",
    "  会社       「決まり」（全案件に効く方針）・「業績」・「閉じる」（案件の中止）",
    "  片付ける   「やり直し」（最初から受け直す）・「アーカイブ」（終わった案件を一覧から外す）",
    "             「アーカイブを見る」（いつでも見られ、戻す・削除もここから）",
    "  終わる     「終了」",
)
_YES: tuple[str, ...] = ("", "y", "yes", "はい", "うん", "ok", "お願い", "おねがい")


@dataclass
class _State:
    project_id: str | None = None
    project_name: str = ""
    project_status: str = ""
    phase: str = ""
    open_questions: list[tuple[int, str]] = field(default_factory=list)
    pending_approvals: int = 0
    active_projects: list[tuple[str, str]] = field(default_factory=list)
    dynamic_org: bool = False
    org_lines: list[str] = field(default_factory=list)
    has_history: bool = False
    stale: list[tuple[str, str, int]] = field(default_factory=list)  # (id, name, days)
    priorities: dict[str, str] = field(default_factory=dict)  # 案件 ID → urgent/later（通常は無し）
    awaiting_acceptance: bool = False  # 選択中の案件がリリース候補で、まだ検収していない
    deadline: str = ""  # 選択中の案件の納期（「12/10（あと 3 日）」）
    archived: bool = False  # 選択中の案件がアーカイブにある
    archive_count: int = 0  # アーカイブにある案件の数


@dataclass
class _Menu:
    items: list[tuple[str, str]] = field(default_factory=list)  # (action, label)
    more: list[tuple[str, str]] = field(default_factory=list)  # 「その他」の中身

    def add(self, action: str, label: str) -> None:
        self.items.append((action, label))

    def action_for(self, number: int) -> str | None:
        if 1 <= number <= len(self.items):
            return self.items[number - 1][0]
        return None


class SecretaryConsole:
    def __init__(
        self,
        *,
        input_fn: InputFn = input,
        runner: str = "cursor",
        project_id: str | None = None,
    ) -> None:
        self.input_fn = input_fn
        self.runner = runner  # 新しい依頼に使うランナー（続きは案件の直近のランナー）
        self.selected = project_id

    # --- io ------------------------------------------------------------

    def say(self, text: str) -> None:
        from ai_company.cli import console

        console.print(text, markup=False)

    def ask(self, prompt: str = "社長> ") -> str:
        return self.input_fn(prompt).strip()

    def confirm(self, question: str) -> bool:
        return self.ask(f"{question} [Y/n] ").lower() in _YES

    def confirm_strict(self, question: str) -> bool:
        """取り返しにくい操作の確認（空 Enter は「いいえ」）."""
        return self.ask(f"{question} [y/N] ").strip().lower() in _YES[1:]

    # --- state ---------------------------------------------------------

    def _state(self) -> _State:
        from ai_company.db import session_scope
        from ai_company.db.models import Project
        from ai_company.enums import ProjectStatus
        from ai_company.services.delivery_state import project_delivery_phase
        from ai_company.services.dynamic_org import project_has_dynamic_org
        from ai_company.services.escalation import list_approvals
        from ai_company.services.meeting_questions import numbered_meeting_questions
        from ai_company.services.org_design import org_brief_lines

        st = _State()
        with session_scope() as session:
            active = list(
                session.scalars(
                    select(Project)
                    .where(Project.status == ProjectStatus.ACTIVE)
                    .order_by(Project.created_at.desc())
                ).all()
            )
            from ai_company.services.priorities import priorities, sort_projects

            active = sort_projects(session, active, newest_first=True)
            st.active_projects = [(p.id, p.name) for p in active]
            st.priorities = priorities(session, [p.id for p in active])
            from ai_company.services.archive import _states, latest_project

            archived_ids, deleted_ids = _states(session)
            st.archive_count = len(archived_ids)
            project = session.get(Project, self.selected) if self.selected else None
            if project is not None and project.id in deleted_ids:
                project = None
            if project is None:
                project = active[0] if active else latest_project(session)
            if project is not None:
                st.archived = project.id in archived_ids
                st.project_id = project.id
                st.project_name = project.name
                st.project_status = str(project.status)
                st.phase = str(project_delivery_phase(session, project) or "")
                st.open_questions = numbered_meeting_questions(session, project.id)
                st.dynamic_org = project_has_dynamic_org(session, project.id)
                st.org_lines = org_brief_lines(session, project.id)
                if project.status == ProjectStatus.ACTIVE:
                    from ai_company.services.deadlines import deadline_of, remaining_text

                    due = deadline_of(session, project.id)
                    st.deadline = remaining_text(due) if due else ""
                if project.status == ProjectStatus.DONE:
                    from ai_company.services.acceptance import accepted_at

                    st.awaiting_acceptance = accepted_at(session, project.id) is None
            st.pending_approvals = len(list_approvals(session, status="PENDING"))
            from ai_company.services.stocktake import stale_projects

            st.stale = [(p.id, p.name, d) for p, d in stale_projects(session)]
            from ai_company.db.models import OrgHistory

            st.has_history = session.scalar(select(OrgHistory.id).limit(1)) is not None
        return st

    def _menu(self, st: _State) -> _Menu:
        menu = _Menu()
        active = st.project_status == "ACTIVE"
        if st.pending_approvals:
            menu.add("approval", f"承認待ちに答える（{st.pending_approvals} 件）")
        if st.awaiting_acceptance:
            menu.add("accept", "成果物を検収する（受け取る／手直しを指示）")
        if st.stale:
            menu.add("stocktake", f"長く動いていない案件を整理する（{len(st.stale)} 件）")
        if st.open_questions:
            menu.add("answer", f"確認事項に答える（{len(st.open_questions)} 件）")
        if active:
            menu.add("resume", "続きを進める")
        if st.project_id:
            menu.add("status", "状況を見る")
            menu.add("timeline", "この案件の経緯を見る")
        if st.project_status in ("ACTIVE", "DONE"):
            menu.add("directive", "この案件に指示を追加する（追加・変更・手直し）")
        if st.dynamic_org:
            menu.add("org", "この案件の組織を見る")
        if st.project_id:
            menu.add("report", "全案件の報告を聞く")
        if st.has_history:
            menu.add("history", "過去の組織と教訓を見る")
        if st.project_id:
            menu.add("performance", "会社の業績を見る（直近 30 日）")
            menu.add("catalog", "成果物の台帳（これまでに作ったもの）を見る")
        menu.add("rules", "会社の決まりを見る・決める")
        if len(st.active_projects) > 1:
            menu.add("switch", f"案件を切り替える（進行中 {len(st.active_projects)} 件）")
            menu.add("resume_all", f"進行中の全案件を順に進める（{len(st.active_projects)} 件）")
            menu.add("priority", "案件の優先度を決める（至急・通常・後回し）")
        if st.project_status in ("DONE", "CANCELLED") and not st.archived:
            menu.add("archive", "この案件をアーカイブする（ふだんの一覧から外す・いつでも戻せる）")
        if st.project_id and not st.archived:
            menu.add("redo", "この案件をやり直す（閉じてアーカイブし、最初から受け直す）")
        if st.archive_count:
            menu.add("archives", f"アーカイブを見る（戻す・削除する。{st.archive_count} 件）")
        if active:
            menu.add("deadline", "この案件の納期を決める")
            menu.add("budget", "この案件の予算（Worker 起動回数の上限）を決める")
            menu.add("midpoint", "中間報告（作業の半分で途中の成果物を見る）を切り替える")
        # 日々の用件（進める・答える・受け取る）以外が多いときは「その他」にまとめる
        secondary = [item for item in menu.items if item[0] in _SECONDARY]
        if len(secondary) > 2:
            menu.items = [item for item in menu.items if item[0] not in _SECONDARY]
            menu.more = secondary
            names = "・".join(_SECONDARY[a] for a, _ in secondary[:4])
            tail = " など" if len(secondary) > 4 else ""
            menu.add("more", f"その他（{names}{tail}）")
        menu.add("quit", "終了")
        return menu

    def _describe(self, st: _State) -> str:
        from ai_company.ui_ja import status_ja

        if st.project_id is None:
            return "いま進行中の案件はありません。"
        state = "進行中" if st.project_status == "ACTIVE" else status_ja(st.project_status)
        extra = []
        if st.awaiting_acceptance:
            extra.append("社長の検収待ち")
        if st.deadline:
            extra.insert(0, f"納期 {st.deadline}")
        level = st.priorities.get(st.project_id, "")
        if level in ("urgent", "later"):
            extra.insert(0, "至急" if level == "urgent" else "後回し")
        if st.open_questions:
            extra.append(f"確認事項 {len(st.open_questions)} 件")
        if st.pending_approvals:
            extra.append(f"承認待ち {st.pending_approvals} 件")
        tail = f"、{'・'.join(extra)}" if extra else ""
        return f"案件「{_short(st.project_name)}」は{state}です（{_phase_ja(st.phase)}{tail}）。"

    # --- loop ----------------------------------------------------------

    def run(self) -> None:
        self.say("秘書: お疲れさまです。秘書です。")
        self._brief()
        first = True
        while True:
            st = self._state()
            menu = self._menu(st)
            self.say("")
            self.say(f"秘書: {self._describe(st)}")
            for line in st.org_lines:
                self.say(f"      {line}")
            self.say(
                "秘書: 今日は何をしましょうか？"
                if first
                else "秘書: ほかに何をしましょうか？"
            )
            first = False
            for i, (_, label) in enumerate(menu.items, start=1):
                self.say(f"  {i}) {label}")
            self.say("  または、新しい依頼をそのまま入力してください。（「?」で使い方）")
            try:
                text = self.ask()
            except (EOFError, KeyboardInterrupt):
                self.say("")
                self.say("秘書: 承知しました。また声をかけてください。")
                return
            action = self._interpret(text, menu)
            if action == "more":
                action = self._more(menu)
                text = ""
            if action is None:
                continue
            if action == "quit":
                self.say("秘書: 承知しました。また声をかけてください。")
                return
            try:
                self._do(action, text, st)
            except KeyboardInterrupt:
                self.say("")
                self.say("秘書: 中断しました（途中までの結果は保存されています）。")
            except typer.Exit:
                pass

    def _more(self, menu: _Menu) -> str | None:
        for i, (_, label) in enumerate(menu.more, start=1):
            self.say(f"  {i}) {label}")
        raw = self.ask("秘書: どれにしますか？（番号、空のまま Enter で戻る） ").strip()
        if not raw:
            return None
        if raw.isdigit() and 1 <= int(raw) <= len(menu.more):
            return menu.more[int(raw) - 1][0]
        for action, label in menu.more:
            if raw in label or raw == _SECONDARY.get(action):
                return action
        self.say("秘書: その番号はありません。")
        return None

    def _interpret(self, text: str, menu: _Menu) -> str | None:
        if not text:
            return None
        if text.startswith(("依頼 ", "依頼　", "依頼:", "依頼：")):
            return "request"
        if text.startswith(_DIRECTIVE_PREFIXES):
            return "directive"
        if text.isdigit():
            action = menu.action_for(int(text))
            if action is None:
                self.say("秘書: その番号はありません。")
            return action
        lower = text.lower()
        if lower.rstrip("？?") in _HELP_WORDS[3:]:  # 「何ができる？」「使い方？」も使い方
            return "help"
        for words, action in (
            (_QUIT_WORDS, "quit"),
            (_HELP_WORDS, "help"),
            (_MENU_WORDS, "menu"),
        ):
            if lower in words:
                return action
        if text.endswith(("？", "?")) and len(text) > 1:
            # 「納期は？」「指示は？」は操作ではなく質問（記録から答える）
            return "ask"
        if len(text) <= 12:
            # 短い言葉はメニューの言い換えとして読む（長い文章は依頼）
            for words, action in (
                (_ARCHIVES_WORDS, "archives"),
                (_ARCHIVE_WORDS, "archive"),
                (_REDO_WORDS, "redo"),
                (_RESUME_ALL_WORDS, "resume_all"),
                (_RESUME_WORDS, "resume"),
                (_ANSWER_WORDS, "answer"),
                (_APPROVAL_WORDS, "approval"),
                (_STATUS_WORDS, "status"),
                (_RULES_WORDS, "rules"),
                (_PERFORMANCE_WORDS, "performance"),
                (_CATALOG_WORDS, "catalog"),
                (_TIMELINE_WORDS, "timeline"),
                (_MIDPOINT_WORDS, "midpoint"),
                (_BUDGET_WORDS, "budget"),
                (_DEADLINE_WORDS, "deadline"),
                (_PRIORITY_WORDS, "priority"),
                (_ACCEPT_WORDS, "accept"),
                (_CLOSE_WORDS, "stocktake"),
                (_DIRECTIVE_WORDS, "directive"),
                (_REPORT_WORDS, "report"),
                (_HISTORY_WORDS, "history"),
                (_ORG_WORDS, "org"),
                (_SWITCH_WORDS, "switch"),
            ):
                if any(w in lower for w in words):
                    return action
        from ai_company.services.secretary_answers import looks_like_question

        if looks_like_question(text):
            return "ask"
        return "request"

    def _do(self, action: str, text: str, st: _State) -> None:
        if action == "help":
            for line in GUIDE_LINES:
                self.say(line)
            return
        if action == "menu":
            return
        if action == "request":
            self._request(text)
        elif action == "resume":
            self._resume(st)
        elif action == "answer":
            self._answer(st)
        elif action == "approval":
            self._approval()
        elif action == "status":
            self._status(st)
        elif action == "org":
            self._org(st)
        elif action == "history":
            self._history()
        elif action == "stocktake":
            self._stocktake(st)
        elif action == "rules":
            self._rules()
        elif action == "performance":
            from ai_company.db import session_scope
            from ai_company.services.performance import build_performance

            with session_scope() as session:
                lines = build_performance(session, days=30).lines()
            self.say(f"秘書: {lines[0]}です。")
            for line in lines[1:]:
                self.say(line)
        elif action == "catalog":
            self._catalog()
        elif action == "timeline":
            self._timeline(st)
        elif action == "midpoint":
            self._midpoint(st)
        elif action == "budget":
            self._budget(st)
        elif action == "deadline":
            self._deadline(st)
        elif action == "priority":
            self._priority(st)
        elif action == "resume_all":
            self._resume_all()
        elif action == "accept":
            self._accept(st)
        elif action == "directive":
            self._directive(text, st)
        elif action == "ask":
            self._ask(text, st)
        elif action == "report":
            self._brief(always=True)
        elif action == "switch":
            self._switch(st)
        elif action == "archive":
            self._archive(st)
        elif action == "archives":
            self._archives()
        elif action == "redo":
            self._redo(st)

    # --- actions -------------------------------------------------------

    def _request(self, goal: str) -> None:
        for prefix in ("依頼 ", "依頼　", "依頼:", "依頼："):
            if goal.startswith(prefix):
                goal = goal[len(prefix):].strip()
        self.say(f"秘書: 「{goal}」を新しい依頼として承ります。")
        goal = self._intake(goal)
        goal, base = self._offer_base(goal)
        self._estimate(goal)
        if not self.confirm("秘書: 始めてよろしいですか？"):
            self.say("秘書: 取りやめました。")
            return
        self.say("秘書: 組織を設計して、最後まで進めます（Ctrl+C で中断できます）。")
        from ai_company.services.reuse import set_pending_base

        set_pending_base(base)
        try:
            project_id = run_request(goal, runner=self.runner)
        finally:
            set_pending_base(None)
        if project_id:
            self.selected = project_id

    def _offer_base(self, goal: str) -> tuple[str, str | None]:
        """似た過去の成果物があれば、土台にするか聞く（選べば依頼文に土台の説明を足す）."""
        from ai_company.db import session_scope
        from ai_company.services.reuse import base_note, suggest_base

        with session_scope() as session:
            cand = suggest_base(session, goal)
        if cand is None:
            return goal, None
        rating = f"・評価 {cand.rating}/5" if cand.rating else ""
        self.say(
            f"秘書: 前に作った「{_short(cand.name)}」（{cand.state}{rating}・"
            f"{cand.files} ファイル）が似ています。"
        )
        reply = self.ask("秘書: これを土台にしますか？ [y/N] ").strip().lower()
        if reply not in ("y", "yes", "はい"):
            return goal, None
        self.say("秘書: 土台にします。担当者は既存の部分を生かして、違う点だけを作ります。")
        return goal + base_note(cand), cand.project_id

    def _intake(self, goal: str) -> str:
        """依頼文から分からないことだけを短く聞き、答えを依頼文に補足する."""
        from ai_company.services.intake import intake_questions, resolve_answer, with_answers

        questions = intake_questions(goal)
        if not questions:
            return goal
        self.say(
            "秘書: 組織を決める前に、いくつか確認させてください"
            "（空のまま Enter で飛ばせます。「おまかせ」で以降も省略）。"
        )
        answers = []
        for q in questions:
            self.say(f"秘書: {q.question}")
            for i, opt in enumerate(q.options, start=1):
                self.say(f"  {i}) {opt}")
            raw = self.ask("社長> ")
            if raw.strip() in ("おまかせ", "お任せ"):
                break
            answer = resolve_answer(q, raw)
            if answer:
                answers.append((q, answer))
        if not answers:
            return goal
        final = with_answers(goal, answers)
        self.say("秘書: 次の補足を付けて依頼します。")
        for q, a in answers:
            self.say(f"  - {q.label}: {a}")
        return final

    def _resume_all(self) -> None:
        self.say("秘書: 進行中の案件を古い順に進めます（Ctrl+C で中断できます）。")
        results = run_all_active(self.say, runner=self.runner)
        if not results:
            self.say("秘書: 進行中の案件はありません。")
        for line in batch_summary_lines(results):
            self.say(line)

    def _accept(self, st: _State) -> None:
        """リリース候補を社長が受け取る（検収）か、手直しを指示する."""
        from ai_company.db import session_scope
        from ai_company.services.acceptance import accept_project
        from ai_company.services.completion_report import report_path

        if st.project_id is None or not st.awaiting_acceptance:
            self.say("秘書: 検収を待っている案件はありません。")
            return
        report = report_path(st.project_id)
        self.say(f"秘書: 「{_short(st.project_name)}」はリリース候補です。")
        if report is not None and report.exists():
            self.say(f"      完了報告書: {report}")
        self.say("  1) 受け取る（検収）  2) 手直しを指示する  3) あとで")
        raw = self.ask("社長> ").strip()
        if raw in ("1", "受け取る", "検収", "受け取ります"):
            raw_rating = self.ask(
                "秘書: 出来はいかがでしたか？（1〜5。5 がいちばん良い。空のまま Enter で省略）> "
            ).strip()
            rating = int(raw_rating) if raw_rating in ("1", "2", "3", "4", "5") else None
            note = self.ask("秘書: ひとことあればどうぞ（空のまま Enter で省略）> ").strip()
            try:
                with session_scope() as session:
                    accept_project(session, st.project_id, note=note, rating=rating)
            except ValueError as exc:
                self.say(f"秘書: {exc}")
                return
            self.say("秘書: 検収を記録しました。完了報告書にも書き加えました。お疲れさまでした。")
            if rating is not None and rating <= 2:
                self.say(
                    "秘書: 評価は教訓として残し、次に似た依頼を受けるときの組織設計に生かします。"
                )
        elif raw in ("2", "手直し", "指示"):
            self._directive("", st)
        elif raw and self._looks_like_redo(raw):
            self._redo(st)
        else:
            self.say("秘書: では、あとでお聞きします。")

    @staticmethod
    def _looks_like_redo(text: str) -> bool:
        from ai_company.services.archive import looks_like_redo

        return looks_like_redo(text)

    def _directive(self, text: str, st: _State) -> None:
        """選択中の案件に社長の追加指示を足す（担当者への作業を 1 件起票）."""
        from ai_company.db import session_scope
        from ai_company.services.directives import add_directive

        if st.project_id is None or st.project_status not in ("ACTIVE", "DONE"):
            self.say("秘書: 指示を足せる案件がありません。新しい依頼として入力してください。")
            return
        body = text
        for prefix in _DIRECTIVE_PREFIXES:
            if body.startswith(prefix):
                body = body[len(prefix):].strip(" 　:：")
                break
        else:
            body = ""
        if not body:
            self.say(
                f"秘書: 「{_short(st.project_name)}」への指示をどうぞ"
                "（空のまま Enter でやめます）。"
            )
            body = self.ask("指示> ").strip()
            if not body:
                self.say("秘書: 取りやめました。")
                return
        from ai_company.services.archive import looks_like_redo

        if looks_like_redo(body):
            self.say(
                f"秘書: 「{body}」は、案件そのもののやり直し（いまの案件を閉じてアーカイブし、"
                "最初から受け直す）のことですか？"
            )
            self.say("  1) 案件をやり直す  2) いまの成果物への手直し指示として出す  3) やめる")
            choice = self.ask("社長> ").strip()
            if choice in ("1", "やり直す", "やり直し"):
                self._redo(st)
                return
            if choice not in ("2", "手直し", "指示"):
                self.say("秘書: 取りやめました。")
                return
        try:
            with session_scope() as session:
                result = add_directive(session, st.project_id, body)
                number, reopened = result.number, result.reopened
        except ValueError as exc:
            self.say(f"秘書: {exc}")
            return
        tail = "完了済みの案件を進行中に戻しました。" if reopened else ""
        self.say(
            f"秘書: 追加指示 #{number} を承りました。担当者に作業を 1 件割り当て、"
            f"品質保証部の検証を通します。{tail}"
        )
        if self.confirm("秘書: いま進めますか？"):
            self.say(f"秘書: 「{_short(st.project_name)}」を進めます（Ctrl+C で中断できます）。")
            run_resume(st.project_id, runner=self.runner)

    def _stocktake(self, st: _State) -> None:
        """長く動いていない案件（無ければ選択中の案件）を、続けるか閉じるか聞く."""
        from ai_company.db import session_scope
        from ai_company.services.stocktake import close_project

        targets = st.stale or (
            [(st.project_id, st.project_name, 0)]
            if st.project_id and st.project_status == "ACTIVE"
            else []
        )
        if not targets:
            self.say("秘書: 閉じられる進行中の案件はありません。")
            return
        for pid, name, days in targets:
            idle = f"{days} 日動いていません。" if days else ""
            self.say(f"秘書: 「{_short(name)}」は{idle}どうしますか？")
            self.say("  1) 続ける（いまは何もしない）  2) 閉じる（中止）")
            raw = self.ask("社長> ")
            if raw.strip() not in ("2", "閉じる", "中止"):
                self.say("秘書: そのままにします。")
                continue
            with session_scope() as session:
                close_project(session, pid, reason="社長の判断（棚卸し）")
            self.say(
                f"秘書: 「{_short(name)}」を閉じました。"
                "記録・成果物・完了報告書は案件フォルダに残しています。"
            )

    def _ask(self, question: str, st: _State) -> None:
        from ai_company.db import session_scope
        from ai_company.services.secretary_answers import answer

        with session_scope() as session:
            text = answer(session, question, project_id=st.project_id)
        for line in text.splitlines():
            self.say(f"秘書: {line}" if line else "")
        self.say("秘書: （新しい依頼のつもりでしたら「依頼 ○○を作って」のように入力してください）")

    def _estimate(self, goal: str) -> None:
        from ai_company.db import session_scope
        from ai_company.services.estimate import estimate_request

        if self.runner == "mock":
            return  # 模擬実行は数秒で終わる（見積りは実 Cursor の目安）
        with session_scope() as session:
            est = estimate_request(session, goal)
        for line in est.lines():
            self.say(f"秘書: {line}")

    def _resume(self, st: _State) -> None:
        if st.project_id is None or st.project_status != "ACTIVE":
            self.say("秘書: 進められる案件がありません。依頼を入力してください。")
            return
        self._recap(st)
        self.say(f"秘書: 「{_short(st.project_name)}」の続きを進めます（Ctrl+C で中断できます）。")
        run_resume(st.project_id, runner=self.runner)

    def _answer(self, st: _State) -> None:
        if st.project_id is None or not st.open_questions:
            self.say("秘書: いま確認事項はありません。")
            return
        for number, question in st.open_questions:
            self.say(f"  #{number} {question}")
        if len(st.open_questions) == 1:
            number = st.open_questions[0][0]
        else:
            raw = self.ask("秘書: どれに答えますか？（番号） ")
            numbers = {n for n, _ in st.open_questions}
            if not raw.lstrip("#").isdigit() or int(raw.lstrip("#")) not in numbers:
                self.say("秘書: 番号が分かりませんでした。")
                return
            number = int(raw.lstrip("#"))
        question = dict(st.open_questions)[number]
        self.say(f"秘書: #{number} {question}")
        from ai_company.db import session_scope
        from ai_company.services.precedents import find_precedent

        with session_scope() as session:
            precedent = find_precedent(session, st.project_id, question)
        if precedent is not None:
            self.say(f"秘書: {precedent.line()}")
        answer = self.ask("回答> ")
        if not answer:
            self.say("秘書: 回答を取りやめました。")
            return
        run_answer(number, answer, project_id=st.project_id)
        rest = self._state()
        if rest.project_id == st.project_id and not rest.open_questions:
            self.say("秘書: 確認事項はすべて回答済みです。")
            if rest.project_status == "ACTIVE" and self.confirm("秘書: 続きを進めますか？"):
                run_resume(st.project_id, runner=self.runner)

    def _approval(self) -> None:
        from ai_company.cli import approval_list

        approval_list(status="PENDING", interactive=True, runner="cursor")

    def _status(self, st: _State) -> None:
        from ai_company.cli import status_cmd

        status_cmd(project=st.project_id, guide=False, debug=False)

    def _org(self, st: _State) -> None:
        from ai_company.cli import org_cmd

        org_cmd(project=st.project_id, history=False, limit=10)

    def _brief(self, *, always: bool = False) -> None:
        """前回からの動きと、社長にお願いしたいことを最初に報告する（日報にも保存）."""
        from ai_company.db import session_scope
        from ai_company.db.models import Project
        from ai_company.services.briefing import (
            build_briefing,
            last_briefed_at,
            record_briefed,
            save_report,
        )

        with session_scope() as session:
            if session.scalar(select(Project.id).limit(1)) is None:
                return
            since = last_briefed_at(session)
            briefing = build_briefing(session, since=since)
            if not always and since is not None and not briefing.news:
                record_briefed(session)
                return  # 前回から動きが無ければ繰り返さない（メニューの説明で足りる）
            record_briefed(session)
        self.say("秘書: ご報告です。")
        for line in briefing.lines():
            self.say(f"  {line}")
        save_report(briefing)

    def _history(self) -> None:
        from ai_company.db import session_scope
        from ai_company.services.org_learning import history_report_lines

        self.say("秘書: これまでに立ち上げて解散した組織と、そこから得た教訓です。")
        with session_scope() as session:
            for line in history_report_lines(session, 5):
                self.say(f"  {line}")
        self.say("秘書: 新しい依頼の組織設計では、似た依頼の教訓を参考にします。")

    def _rules(self) -> None:
        """会社の決まり（全案件共通の社長の方針）を見て、足す・外す."""
        from ai_company.db import session_scope
        from ai_company.services.house_rules import add_rule, remove_rule, rule_lines

        with session_scope() as session:
            lines = rule_lines(session)
        self.say("秘書: 会社の決まりです（すべての案件の担当者への指示に載せます）。")
        for line in lines:
            self.say(f"  {line}")
        self.say("  1) 決まりを足す  2) 決まりを外す  3) 戻る")
        raw = self.ask("社長> ").strip()
        try:
            if raw in ("1", "足す", "追加"):
                text = self.ask("決まり> ").strip()
                if not text:
                    self.say("秘書: 取りやめました。")
                    return
                with session_scope() as session:
                    rule = add_rule(session, text)
                self.say(f"秘書: 決まり #{rule.number} を追加しました。次の作業から効きます。")
            elif raw in ("2", "外す", "削除"):
                num = self.ask("秘書: 外す決まりの番号は？ ").strip().lstrip("#")
                if not num.isdigit():
                    self.say("秘書: 番号が分かりませんでした。")
                    return
                with session_scope() as session:
                    gone = remove_rule(session, int(num))
                self.say(f"秘書: 決まり #{gone.number} を外しました。")
        except ValueError as exc:
            self.say(f"秘書: {exc}")

    def _catalog(self) -> None:
        from ai_company.db import session_scope
        from ai_company.services.catalog import catalog_lines

        keyword = self.ask("秘書: 探したいものの言葉は？（空のまま Enter で新しい順） ").strip()
        with session_scope() as session:
            lines = catalog_lines(session, keyword, limit=10)
        self.say("秘書: 成果物の台帳です。")
        for line in lines:
            self.say(f"  {line}")

    def _recap(self, st: _State) -> None:
        """しばらく動いていない案件に戻るとき、直近の経緯を短く添える."""
        from ai_company.db import session_scope
        from ai_company.db.models import Project
        from ai_company.services.timeline import recap_needed, timeline_lines

        if st.project_id is None:
            return
        with session_scope() as session:
            project = session.get(Project, st.project_id)
            if project is None or not recap_needed(session, project):
                return
            lines = timeline_lines(session, st.project_id, limit=5)
        self.say("秘書: しばらく間が空いたので、直近の経緯です。")
        for line in lines:
            self.say(f"  {line}")

    def _timeline(self, st: _State, *, limit: int = 20) -> None:
        from ai_company.db import session_scope
        from ai_company.services.timeline import timeline_lines

        if st.project_id is None:
            self.say("秘書: まだ案件がありません。")
            return
        with session_scope() as session:
            lines = timeline_lines(session, st.project_id, limit=limit)
        self.say(f"秘書: 「{_short(st.project_name)}」の経緯です。")
        for line in lines:
            self.say(f"  {line}")

    def _midpoint(self, st: _State) -> None:
        from ai_company.db import session_scope
        from ai_company.services.midpoint import midpoint_enabled, set_midpoint

        if st.project_id is None or st.project_status != "ACTIVE":
            self.say("秘書: 中間報告を設定できる進行中の案件がありません。")
            return
        with session_scope() as session:
            now = midpoint_enabled(session, st.project_id)
        self.say(
            f"秘書: 「{_short(st.project_name)}」の中間報告はいま"
            f"「{'あり' if now else 'なし'}」です。"
            "ありにすると、作業の半分が検証を通ったところで途中の成果物をお見せし、"
            "お返事をいただくまで新しい作業を始めません。"
        )
        if not self.confirm(f"秘書: 「{'なし' if now else 'あり'}」に切り替えますか？"):
            self.say("秘書: そのままにします。")
            return
        with session_scope() as session:
            set_midpoint(session, st.project_id, not now)
        self.say(f"秘書: 中間報告を「{'なし' if now else 'あり'}」にしました。")

    def _budget(self, st: _State) -> None:
        from ai_company.config import load_config
        from ai_company.db import session_scope
        from ai_company.services.cost_governor import (
            project_run_count,
            project_run_limit,
            set_project_budget,
        )

        if st.project_id is None or st.project_status != "ACTIVE":
            self.say("秘書: 予算を決められる進行中の案件がありません。")
            return
        cfg = load_config()
        with session_scope() as session:
            used = project_run_count(session, st.project_id)
            limit = project_run_limit(session, st.project_id, cfg)
        now = f"上限 {limit} 回" if limit else "上限なし"
        self.say(f"秘書: 「{_short(st.project_name)}」の Worker 起動は {used} 回です（{now}）。")
        raw = self.ask("秘書: 上限を何回にしますか？（数字。空のまま Enter で戻る） ").strip()
        if not raw:
            return
        if not raw.isdigit():
            self.say("秘書: 数字で教えてください。")
            return
        try:
            with session_scope() as session:
                set_project_budget(session, st.project_id, int(raw))
                limit = project_run_limit(session, st.project_id, cfg)
        except ValueError as exc:
            self.say(f"秘書: {exc}")
            return
        self.say(f"秘書: 上限を {limit} 回にしました。届いたら止めて、引き上げるかお聞きします。")

    def _deadline(self, st: _State) -> None:
        from ai_company.db import session_scope
        from ai_company.services.deadlines import deadline_of, remaining_text, set_deadline

        if st.project_id is None or st.project_status != "ACTIVE":
            self.say("秘書: 納期を決められる進行中の案件がありません。")
            return
        with session_scope() as session:
            now = deadline_of(session, st.project_id)
        current = remaining_text(now) if now else "未定"
        self.say(f"秘書: 「{_short(st.project_name)}」の納期はいま {current} です。")
        raw = self.ask("秘書: 納期は？（例: 12/10・明日・3日後・なし。空のまま Enter で戻る） ")
        if not raw.strip():
            return
        try:
            with session_scope() as session:
                due = set_deadline(session, st.project_id, raw)
        except ValueError as exc:
            self.say(f"秘書: {exc}")
            return
        if due is None:
            self.say("秘書: 納期を外しました。")
        else:
            self.say(f"秘書: 納期を {remaining_text(due)} にしました。近づいたらお知らせします。")

    def _priority(self, st: _State) -> None:
        """進行中の案件の優先度を社長が決める（どれから進めるか）."""
        from ai_company.db import session_scope
        from ai_company.services.priorities import LEVEL_JA, parse_level, set_priority

        if not st.active_projects:
            self.say("秘書: 進行中の案件はありません。")
            return
        self.say("秘書: いまの優先度です（上から順に進めます）。")
        for i, (pid, name) in enumerate(st.active_projects, start=1):
            now = LEVEL_JA.get(st.priorities.get(pid, "normal"), "通常")
            self.say(f"  {i}) {_short(name)} — {now}")
        if len(st.active_projects) == 1:
            index = 1
        else:
            raw = self.ask("秘書: どの案件の優先度を変えますか？（番号） ").strip()
            if not raw.isdigit() or not 1 <= int(raw) <= len(st.active_projects):
                self.say("秘書: 変えませんでした。")
                return
            index = int(raw)
        pid, name = st.active_projects[index - 1]
        self.say("  1) 至急  2) 通常  3) 後回し")
        level = parse_level(self.ask("社長> "))
        if level is None:
            self.say("秘書: 変えませんでした。")
            return
        with session_scope() as session:
            set_priority(session, pid, level)
        self.say(f"秘書: 「{_short(name)}」を{LEVEL_JA[level]}にしました。")
        if level == "urgent":
            self.selected = pid

    def _archive(self, st: _State) -> None:
        """終わった案件をアーカイブする（ほかにも終わった案件があれば、まとめても聞く）."""
        from ai_company.db import session_scope
        from ai_company.services.archive import (
            archive_finished,
            archive_project,
            finished_projects,
        )

        if st.project_id and st.project_status in ("DONE", "CANCELLED") and not st.archived:
            if self.confirm(f"秘書: 「{_short(st.project_name)}」をアーカイブしますか？"):
                with session_scope() as session:
                    archive_project(session, st.project_id)
                self.selected = None
                self.say(
                    f"秘書: 「{_short(st.project_name)}」をアーカイブしました。"
                    "「アーカイブを見る」でいつでも見られ、戻せます。"
                )
        elif st.project_status in ("ACTIVE", "PAUSED"):
            self.say("秘書: 進行中の案件はアーカイブできません（先に「閉じる」か「やり直し」）。")
        with session_scope() as session:
            rest = [(p.id, p.name) for p in finished_projects(session)]
        if not rest:
            return
        self.say(f"秘書: ほかにも終わった案件が {len(rest)} 件あります。")
        for _pid, name in rest[:5]:
            self.say(f"  ・{_short(name)}")
        if self.confirm("秘書: まとめてアーカイブしますか？"):
            with session_scope() as session:
                done = {p.id for p in archive_finished(session)}
            if self.selected in done:
                self.selected = None
            self.say(f"秘書: {len(done)} 件をアーカイブしました。")

    def _archives(self) -> None:
        """アーカイブの一覧。選んだ案件を戻すか削除する."""
        from ai_company.db import session_scope
        from ai_company.paths import data_dir
        from ai_company.services.archive import (
            archive_lines,
            archived_projects,
            delete_project,
            unarchive_project,
        )

        with session_scope() as session:
            rows = [(p.id, p.name) for p in archived_projects(session)]
            lines = archive_lines(session)
        if not rows:
            self.say("秘書: アーカイブした案件はありません。")
            return
        self.say("秘書: アーカイブした案件です。")
        for line in lines:
            self.say(f"  {line}")
        raw = self.ask("秘書: 戻すか削除する案件の番号は？（空のまま Enter で戻る） ").strip()
        if not raw:
            return
        if not raw.isdigit() or not 1 <= int(raw) <= len(rows):
            self.say("秘書: その番号はありません。")
            return
        pid, name = rows[int(raw) - 1]
        self.say("  1) 戻す（ふだんの一覧に出す）  2) 削除する  3) 何もしない")
        choice = self.ask("社長> ").strip()
        if choice in ("1", "戻す", "復活"):
            with session_scope() as session:
                unarchive_project(session, pid)
            self.selected = pid
            self.say(f"秘書: 「{_short(name)}」を戻しました。")
        elif choice in ("2", "削除", "削除する"):
            self.say(
                f"秘書: 「{_short(name)}」を削除すると、案件フォルダを {data_dir() / 'trash'} "
                "へ移し、どの一覧にも出さなくなります（会社の記録は残ります。"
                "フォルダはごみ箱から手で戻せます）。"
            )
            if not self.confirm_strict("秘書: 本当に削除しますか？"):
                self.say("秘書: 削除しませんでした。")
                return
            with session_scope() as session:
                moved = delete_project(session, pid)
            if self.selected == pid:
                self.selected = None
            where = f"（フォルダは {moved}）" if moved else ""
            self.say(f"秘書: 「{_short(name)}」を削除しました{where}。")
        else:
            self.say("秘書: そのままにします。")

    def _redo(self, st: _State) -> None:
        """案件を閉じてアーカイブし、同じ（直した）依頼文で最初から受け直す."""
        from ai_company.db import session_scope
        from ai_company.services.archive import prepare_redo, redo_goal, set_pending_redo

        if st.project_id is None or st.archived:
            self.say("秘書: やり直す案件がありません。")
            return
        old_id = st.project_id
        with session_scope() as session:
            goal = redo_goal(session, old_id)
        self.say(f"秘書: 「{_short(st.project_name)}」をやり直します。元の依頼文: {goal}")
        new_goal = self.ask(
            "秘書: 依頼文を直すなら新しい文を入力してください（空のまま Enter で同じ依頼文） "
        ).strip()
        goal = new_goal or goal
        if not self.confirm(
            "秘書: いまの案件を閉じてアーカイブし（記録は残ります）、最初から始めてよろしいですか？"
        ):
            self.say("秘書: 取りやめました。")
            return
        with session_scope() as session:
            prepare_redo(session, old_id)
        self.say("秘書: 組織を設計し直して、最後まで進めます（Ctrl+C で中断できます）。")
        set_pending_redo(old_id)
        try:
            new_id = run_request(goal, runner=self.runner)
        finally:
            set_pending_redo(None)
        if new_id and new_id != old_id:
            self.selected = new_id
            self.say("秘書: やり直しの案件を始めました。元の案件はアーカイブにあります。")

    def _switch(self, st: _State) -> None:
        from ai_company.services.priorities import mark as priority_mark

        for i, (pid, name) in enumerate(st.active_projects, start=1):
            mark = "（いま）" if pid == st.project_id else ""
            level = priority_mark(st.priorities.get(pid, ""))
            self.say(f"  {i}) {level}{_short(name)} — {pid}{mark}")
        raw = self.ask("秘書: どの案件にしますか？（番号） ")
        if raw.isdigit() and 1 <= int(raw) <= len(st.active_projects):
            self.selected = st.active_projects[int(raw) - 1][0]
            self.say(f"秘書: 「{st.active_projects[int(raw) - 1][1]}」に切り替えました。")
        else:
            self.say("秘書: 切り替えませんでした。")


_PHASE_JA = {
    "planning": "計画中",
    "implementing": "作業中",
    "impl_queue_empty_closure_running": "仕上げの点検中",
    "impl_done_closure_pending": "仕上げの点検待ち",
    "release_ready": "リリース可",
    "awaiting_decision": "社長の回答待ち",
    "blocked": "停止中",
    "idle_incomplete": "実行できる作業なし",
}


def _short(name: str | None, limit: int = 30) -> str:
    """案件名は依頼文そのものなので長い。会話では先頭だけ見せる."""
    text = " ".join((name or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _phase_ja(phase: str) -> str:
    return _PHASE_JA.get(phase, phase or "-")


# --- shared runners (short commands use them too) -----------------------------


def _quiet() -> bool:
    """対話では技術的な進捗を隠し、秘書の節目の報告だけを出す.

    すべての行は実行ログ（logs/）に残る。``AI_COMPANY_VERBOSE=1`` で従来どおり全部表示。
    """
    import os

    from ai_company.services.progress import set_announce

    set_announce(True)
    return os.environ.get("AI_COMPANY_VERBOSE", "") not in ("1", "true", "yes")


def run_request(goal: str, *, runner: str = "cursor") -> str | None:
    """New request: plan + autonomous run, always with a run log."""
    from ai_company.cli import start_cmd
    from ai_company.db import session_scope
    from ai_company.db.models import Project

    start_cmd(
        goal=goal,
        dispatch=False,
        autonomous=True,
        max_cycles=40,
        runner=runner,
        quiet=_quiet(),
        delivery_mode=None,
        no_meeting=False,
        all_departments=False,
        log=True,
        log_file=None,
    )
    with session_scope() as session:
        return session.scalar(
            select(Project.id).order_by(Project.created_at.desc()).limit(1)
        )


def latest_active_project() -> str | None:
    from ai_company.db import session_scope
    from ai_company.db.models import Project
    from ai_company.enums import ProjectStatus
    from ai_company.services.priorities import sort_projects

    with session_scope() as session:
        active = list(
            session.scalars(select(Project).where(Project.status == ProjectStatus.ACTIVE)).all()
        )
        ordered = sort_projects(session, active, newest_first=True)
        return ordered[0].id if ordered else None


# 全案件に効く止まり方（ほかの案件を進めても同じところで止まる）
_BATCH_STOPPERS = frozenset({"budget_wait", "cursor_auth", "cursor_sandbox"})
_BATCH_RESULT_JA = {
    "all_implementation_done": "作業が終わりました",
    "awaiting_decision": "社長の確認事項を待っています",
    "blocked_exception": "承認待ち・止まっている作業があります",
    "idle_incomplete": "いま進められる作業がありません",
    "max_cycles": "区切りまで進めました（続きは次回）",
    "budget_wait": "時間枠の上限に達しました（時間をおいて再開）",
    "policy_denied": "権限の判断が要る作業だけ残っています",
    "cursor_auth": "Cursor の認証エラー（agent login を確認）",
    "cursor_sandbox": "Cursor のサンドボックスが起動できません（doctor で確認）",
    "stalled": "失敗した作業の後ろで止まっています（要確認）",
    "run_limit": "暴走止めの上限に達しました（引き上げの判断待ち）",
}


def run_all_active(
    say: Callable[[str], None] = print, *, runner: str = "cursor"
) -> list[tuple[str, str, str]]:
    """進行中の全案件を優先度の高い順（同じなら古い順）に進める。全体に効く止まり方で打ち切る.

    戻り値は (案件 ID, 案件名, 結果のことば)。打ち切りで進めなかった案件は「未着手」。
    """
    from ai_company.db import session_scope
    from ai_company.db.models import Project
    from ai_company.enums import ProjectStatus
    from ai_company.services.priorities import sort_projects

    with session_scope() as session:
        active = list(
            session.scalars(select(Project).where(Project.status == ProjectStatus.ACTIVE)).all()
        )
        projects = [(p.id, p.name) for p in sort_projects(session, active)]
    out: list[tuple[str, str, str]] = []
    stopper = ""
    for pid, name in projects:
        if stopper:
            out.append((pid, name, "今回は進めませんでした（" + _BATCH_RESULT_JA[stopper] + "）"))
            continue
        say(f"秘書: 「{_short(name)}」を進めます。")
        reason = run_resume(pid, runner=runner)
        with session_scope() as session:
            project = session.get(Project, pid)
            status = str(project.status) if project else ""
        if status == "DONE":
            text = "リリース候補になりました（検収をお願いします）"
        else:
            text = _BATCH_RESULT_JA.get(reason, reason or "-")
        out.append((pid, name, text))
        if reason in _BATCH_STOPPERS:
            stopper = reason
    return out


def batch_summary_lines(results: list[tuple[str, str, str]]) -> list[str]:
    if not results:
        return []
    lines = [f"秘書: 進行中の {len(results)} 件を進めました。"]
    lines += [f"  - 「{_short(name)}」: {text}" for _pid, name, text in results]
    return lines


def run_resume(project_id: str, *, runner: str = "cursor") -> str:
    """Continue a project (Cursor unless told otherwise), always with a run log.

    The runner is NOT inferred from the project's past executions: a project once
    tried with the mock must still run on Cursor when the president says 続き.
    """
    from ai_company.cli import scheduler_continue

    return scheduler_continue(
        fail=False,
        runner=runner,
        max_cycles=200,
        project=project_id,
        quiet=_quiet(),
        log=True,
        log_file=None,
    )


def run_answer(number: int, answer: str, *, project_id: str | None) -> None:
    """確認事項に答える。「同じ」は前例（ほかの案件の似た確認事項への回答）を使う."""
    from ai_company.cli import decide_cmd
    from ai_company.services.precedents import is_same

    if is_same(answer):
        resolved = _precedent_answer(number, project_id)
        if resolved is None:
            typer.echo("前例が見つかりませんでした。回答を言葉でお願いします。")
            return
        answer = resolved
        typer.echo(f"前例どおり「{_short(answer, 60)}」で回答します。")
    decide_cmd(number=number, answer=answer, project=project_id)


def _precedent_answer(number: int, project_id: str | None) -> str | None:
    from ai_company.db import session_scope
    from ai_company.db.models import Project
    from ai_company.services.meeting_questions import numbered_meeting_questions
    from ai_company.services.precedents import find_precedent

    with session_scope() as session:
        pid = project_id or session.scalar(
            select(Project.id).order_by(Project.created_at.desc()).limit(1)
        )
        if not pid:
            return None
        question = dict(numbered_meeting_questions(session, pid)).get(number)
        if question is None:
            return None
        found = find_precedent(session, pid, question)
        return found.answer if found else None


def run_console(*, runner: str = "cursor", input_fn: InputFn = input) -> None:
    SecretaryConsole(input_fn=input_fn, runner=runner).run()
