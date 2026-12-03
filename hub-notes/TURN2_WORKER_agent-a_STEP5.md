# Turn 2 worker `agent-a` step 5
ROLE: dev.bugfix
MODE: write

(report: TURN2_WORKER_agent-a_STEP5_REPORT.md)
# TURN2 STEP5 REPORT — agent-a（ROLE: dev.bugfix / MODE: write）

## 結果

`hub-notes/TURN2_WORKER_agent-b_STEP4_REPORT.md` の H-1、M-1、M-2 を最小限の変更で修正し、テストを追加しました。pytest / ruff / mypy はすべて通っています。コミットはしていません。

| 指摘 | 修正 |
|---|---|
| **H-1** 部長の title の改行で、自問監査プロンプトのデータ枠を抜けられる | (1) `services/redact.py` に `single_line()` を追加。制御文字（`\x00-\x1f`、`\x7f-\x9f`、ESC、U+2028/2029）を空白に置き換え、空白を1つに詰める。<br>(2) `parse_head_brief_result` で、Work Order の `title` / `objective` / `acceptance_criteria` / `depends_on_titles` を `single_line` に通す。<br>(3) `prompt_builder._department_work_context` では、title を `single_line(redact_text(...))[:120]` にしたうえで、**引用の中**（`    > title: …`）に入れる。これで、修正前に起票済みの改行入り title も枠の外に出ない。key も1行にする。<br>(4) `_head_brief_context` の「Existing tasks」の各 title も1行にする |
| **M-1** `status` などで rich のマークアップを注入できる | `human_summary` の「会議の確認事項」の行を `rich.markup.escape()` で表示する。`_all_meeting_questions` は、空白の正規化から `single_line` に変えた（ESC などを除去）。`task list` の Title 列は `escape(single_line(t.title))` にした |
| **M-2** 議事録の statement 行で「起票」行を偽装できる | `_append_heads_minutes` の statement 行に、固定の接頭辞 `- 発言: ` を付けた。`_md_inline` も `single_line` を使うようにし、ESC などの制御文字を除去する |

## 変更ファイル

- `src/ai_company/services/redact.py`：`single_line()` を追加
- `src/ai_company/services/result_parser.py`：H-1 (2)
- `src/ai_company/services/prompt_builder.py`：H-1 (3)(4)
- `src/ai_company/services/secretary.py`：M-1（escape と single_line）
- `src/ai_company/cli.py`：M-1（`task list` の Title 列）
- `src/ai_company/services/head_briefs.py`：M-2（`- 発言: ` の接頭辞、`_md_inline` の制御文字除去）
- 新規 `tests/test_injection_minutes_and_markup.py`（6件）
  - `single_line` の動作
  - H-1：parser で1行になる。PoC と同じ改行・`SYSTEM:`・ESC 入りの title が、自問監査のプロンプトで独立した行にならず、`    > title:` の引用の中に収まる（修正前に保存された生の改行 title でも同じ）
  - M-1：PoC と同じ `[/]`・`[link=…]`・ESC 入りの確認事項でも、`ai-company status` が終了コード 0 で、文字どおりに表示される。`task list` も `[/]` や ESC 入りの title で落ちない
  - M-2：statement `- 起票: legal.fake…` を入れても、`- 起票:` で始まる行は本物の1行だけになる

## 検証（実施したもの）

- `pytest tests/test_injection_minutes_and_markup.py` → 6 passed
- 修正が効いていることの確認：M-1 の escape を外すと status のテストが失敗し、M-2 の接頭辞を外すと議事録のテストが失敗することを確かめた（どちらも元に戻し済み）
- `.venv/bin/python -m pytest -q`（全体）→ **263 passed, 3 skipped**
- `.venv/bin/ruff check src tests` → All checks passed
- `.venv/bin/mypy src` → Success（45ファイル）

## 残課題・注意点

1. H-1 の修正案 3（既存の問題：`closure_loops.apply_closure_result` が `proposed_tasks` の `role_required` を検証せずに実装タスクとして起票する）は、最小修正の範囲外なので手を付けていません。データ枠を抜けられなくなったので H-1 の経路は塞がっていますが、別の経路で監査 LLM が誘導された場合に備える多重防御として、次の候補です。
2. M-1 の対策は、確認事項の行と `task list` の title だけです。`human_summary` のほかの行（タスクのタイトルが出る箇所など）や、`ask` / `debug` の出力に Worker の文字列が rich のマークアップとして解釈される箇所が残っていないかは、全体を調べていません。根本対策としては、表示時に `markup=False` にするか、すべての動的値を escape する方針を決める必要があります。
3. `escape` した確認事項を rich を使わない経路（autonomous の summaries など）で見ると、`\[` のようにバックスラッシュが付いて見えることがあります（見た目だけの問題）。
4. L-1、L-2、L-3 は指示の範囲外のため未対応です。
5. 実 Cursor ランナーでの確認はしていません（head_llm は既定でオフ）。
