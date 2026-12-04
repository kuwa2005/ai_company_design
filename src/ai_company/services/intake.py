"""依頼の受付（秘書が最初に確認すること）.

依頼文に「誰が使うか（社内／社外）」「何を作るか（ソフトウェア／資料／調査）」が無いと、
部の招集（社外販売なら法務・営業も）や組織設計が推測で進み、最後に「社長の確認事項」で止まる。
秘書が受付の時点で短く聞き、答えを依頼文の末尾に「補足（社長の回答）」として足す。
規則だけで判定する（LLM は使わない）。答えずに進めることもできる。
"""

from __future__ import annotations

from dataclasses import dataclass

from ai_company.org import is_external_goal, is_internal_goal

SKIP_WORDS: tuple[str, ...] = ("おまかせ", "お任せ", "任せる", "skip", "スキップ")

_SOFTWARE = (
    "アプリ", "ツール", "システム", "cli", "web", "api", "サイト", "実装", "開発", "プログラム",
    "スクリプト", "bot", "ボット", "画面", "saas", "サービスを作",
)
_DOCUMENT = (
    "資料", "文書", "マニュアル", "企画書", "提案書", "研修", "スライド", "手順書", "規程",
    "テキスト", "教材", "記事", "原稿", "報告書", "計画書",
)
_RESEARCH = ("調査", "比較", "リサーチ", "分析", "検討", "調べ", "市場")


@dataclass(frozen=True)
class IntakeQuestion:
    key: str
    label: str  # 補足に書く見出し
    question: str
    options: tuple[str, ...]  # 番号で選べる答え（自由記述も可）
    free_text: bool = False


def _has(goal: str, words: tuple[str, ...]) -> bool:
    lower = goal.lower()
    return any(w in lower for w in words)


def intake_questions(goal: str) -> list[IntakeQuestion]:
    """依頼文から分からないことだけを聞く（最大 3 問）."""
    out: list[IntakeQuestion] = []
    if not is_external_goal(goal) and not is_internal_goal(goal):
        out.append(
            IntakeQuestion(
                key="audience",
                label="利用者",
                question="誰が使うものですか？",
                options=("社内向け（社員が使う）", "社外向け（お客様・取引先が使う）"),
            )
        )
    if not (_has(goal, _SOFTWARE) or _has(goal, _DOCUMENT) or _has(goal, _RESEARCH)):
        out.append(
            IntakeQuestion(
                key="deliverable",
                label="成果物",
                question="何を作りますか？",
                options=("ソフトウェア（動くもの）", "資料・文書", "調査・分析のまとめ"),
            )
        )
    if len(goal.strip()) < 40:
        out.append(
            IntakeQuestion(
                key="done_when",
                label="完成の目安",
                question="完成の目安を一言で教えてください（誰が何をできれば完成か）。",
                options=(),
                free_text=True,
            )
        )
    return out[:3]


def resolve_answer(q: IntakeQuestion, raw: str) -> str | None:
    """番号は選択肢に、それ以外はそのまま。空・「おまかせ」は None（聞かなかったことにする）."""
    text = " ".join((raw or "").split())
    if not text or text.lower() in SKIP_WORDS:
        return None
    if text.isdigit() and q.options and 1 <= int(text) <= len(q.options):
        return q.options[int(text) - 1]
    return text[:200]


def with_answers(goal: str, answers: list[tuple[IntakeQuestion, str]]) -> str:
    """依頼文の末尾に「補足（社長の回答）」を足す（招集・組織設計がこれを読む）."""
    if not answers:
        return goal
    lines = [f"- {q.label}: {a}" for q, a in answers]
    return goal.rstrip() + "\n\n補足（社長の回答）:\n" + "\n".join(lines)
