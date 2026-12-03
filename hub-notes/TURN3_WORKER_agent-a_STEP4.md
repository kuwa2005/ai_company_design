# Turn 3 worker `agent-a` step 4
ROLE: dev.bugfix
MODE: write

(report: TURN3_WORKER_agent-a_STEP4_REPORT.md)
# TURN3 STEP4 REPORT — agent-a（ROLE: dev.bugfix / MODE: write）

## 結果

`hub-notes/TURN3_WORKER_agent-d_STEP3_REPORT.md` の Q-1〜Q-4 を修正し、テストを追加しました。pytest / ruff / mypy はすべて通っています。コミットはしていません。

| 指摘 | 修正内容 |
|---|---|
| **Q-1** objective / acceptance_criteria まで1行にしていた | `redact.py` に `multi_line()` を追加。CRLF・CR を `\n` に揃え、それ以外の制御文字（ESC・NUL・タブ・U+2028/2029）は空白に置き換える。各行の空白は1つに詰め、改行は残す。<br>監査からの提案の **objective / acceptance_criteria** は `multi_line` にし、手順や箇条書きの構造を保つ。**title** は、ほかのプロンプトや一覧に埋め込まれるため `single_line` のまま |
| **Q-2** 提案を伏せ字化せずに保存していた | title / objective / acceptance_criteria を、保存の前に `redact_text` に通す。I-1 もあわせて対応し、監査 metadata の `coerced_roles` も伏せ字にした |
| **Q-3** `prompts/maintenance.md` の見出しに「保守部・軽量」が残っていた | `# Maintenance（運用保守部／保守課・保守担当）` に修正。テストで prompts の旧名称（「保守部・軽量」「保守部（軽量）」「営業部（軽量）」「品質向上部」）も検査するようにした |
| **Q-4** 監査が critical を指定できた | 監査からの起票の risk は **high を上限**にした（`_RISK_LEVELS = low/medium/high`、`critical → high`）。上限で下げた提案の番号は、監査 `closure_loop_finished.risk_capped` に残す。critical は秘書・社長の判断に限る |

## 変更ファイル

- `src/ai_company/services/redact.py`：`multi_line()` を追加
- `src/ai_company/services/closure_loops.py`：Q-1、Q-2（I-1 を含む）、Q-4
- `prompts/maintenance.md`：Q-3（見出し）
- `tests/test_closure_proposal_routing.py`
  - 既存の1件を更新：objective / acceptance は改行を保ち、title は1行のまま
  - 新規4件：Q-1 構造を保ち制御文字を除去する／Q-2 title・objective・acceptance・監査の coerced_roles に秘密情報が残らない／Q-3 prompts の見出しに旧名称が無い／Q-4 CRITICAL は high になり `risk_capped` に記録される

## 検証

- `pytest tests/test_closure_proposal_routing.py` → 7 passed
- `.venv/bin/python -m pytest -q`（全体）→ **318 passed, 3 skipped**
- `.venv/bin/ruff check src tests` → All checks passed
- `.venv/bin/mypy src` → Success（46ファイル）
- 修正前のコードで新しいテストが失敗するかは、時間の都合で確認していません。agent-d の PoC は、修正前の挙動（1行化・平文・critical の採用）を再現済みです。

## 残課題・注意点

1. objective に改行を残したので、**このタスク自身のプロンプト**では複数行の指示として表示されます。データ枠を抜けられないようにする対策は、ほかのプロンプトに埋め込まれる title（1行化済み）で担保しています。将来 objective をほかのプロンプトへ引用する場合は、`single_line` にするか、行ごとに引用記号を付ける必要があります。
2. I-2（上限の切り詰めが、不正な要素を除く前に行われる）と I-4（文書系の不足もコード実装タスクとして開発部に回る）は、指示の範囲外のため未対応です。I-3（ROLE_JA の sales が「営業」のまま）も未対応です（実害は無いと判断）。
3. 実 Cursor ランナーでの確認はしていません。
