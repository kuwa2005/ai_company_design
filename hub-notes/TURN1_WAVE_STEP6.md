# Turn 1 wave step 6 (mixed)
workers: agent-e, agent-b
schedule: serial(write): agent-e | parallel(read): agent-b

## `agent-e` ROLE `dev.bugfix` MODE `write`

(report: TURN1_WORKER_agent-e_STEP6_REPORT.md)
# TURN1 STEP6 REPORT — agent-e（ROLE: dev.bugfix / MODE: write）

agent-d の STEP5 監査で指摘された M-1、M-2、L-1、L-2 を最小限の変更で修正し、回帰テストを追加しました。**コミットはしていません。**

## 結果

### M-1：読み取り専用の kind でも Cursor を `--mode <read_only_mode>` で起動する
- `policy_engine.py` に `is_read_only_kind(kind)` を追加し、`_READ_ONLY_KINDS` の判定を外から使えるようにしました。
- `cursor_runner.build_cursor_command` では、これまで `{"validation","judge"}` だけだった判定を `is_read_only_kind()` に変えました。これで `department_work` と自問監査の11種類（`*_audit` / `still_needed` など）も `--mode ask`（`read_only_mode`）で起動し、`--auto-review` は付きません。
- `replan` も `_READ_ONLY_KINDS` に入っていますが、先に評価される分岐で今までどおり `supervisor_mode`（plan）になります。`implementation` は変わらず `--auto-review` です。
- これにより、ポリシー判定（`role_allows_writes`）と Cursor の実行モードが同じ定義を使うようになりました。

### M-2：ワーカー結果の `issues` の型を正規化する
- `result_parser.py` に `normalize_issues(value, max_items=50)` を追加しました。
  - list または tuple → 各要素を str に変換
  - 空白でない str → `[str]`
  - それ以外（int・dict・None・float・bool） → `[]`
  - 例外は投げません
- `parse_structured_result` の `issues` と、`department_orders.record_department_work_result` の両方で使います。parser を通らない生の payload でも落ちません（最大10件、1件300文字で切り詰め）。

### L-1 / L-2：議事録の「社長からの依頼」を囲い、伏せ字化する
- `executive_meeting.py` に `quote_goal_block(goal)` を追加しました。
  - Goal を `redact_text` で伏せ字化してから、`` ```text `` のフェンスで囲みます。
  - フェンスは、Goal に含まれる最長のバッククォート連続より1文字長くします。そのため Goal の中身でフェンスを閉じることはできません。
  - 改行コード（CRLF/CR）は LF にそろえます。
- `render_minutes_markdown` はこれを使います。ファイルへの書き出し（`record_executive_meeting`）もこの関数の出力なので、議事録ファイルにも平文の秘密は残りません。
- PoC の Goal（`## 決定事項` と `password=hunter2` を含む）で、フェンス外の `## 決定事項` は本物の1個だけになり、`hunter2` は `password=***` に置き換わることをテストで確認しました。

## 変更したファイル
| ファイル | 内容 |
|---|---|
| `src/ai_company/services/policy_engine.py` | `is_read_only_kind()` を追加 |
| `src/ai_company/services/cursor_runner.py` | 読み取り専用 kind の判定を `is_read_only_kind()` に変更し、import を追加 |
| `src/ai_company/services/result_parser.py` | `normalize_issues()` を追加し、`parse_structured_result` で使用 |
| `src/ai_company/services/department_orders.py` | `record_department_work_result` で `normalize_issues` を使用 |
| `src/ai_company/services/executive_meeting.py` | `quote_goal_block()` を追加し、議事録の Goal 欄で使用 |
| `tests/test_read_only_kinds_and_minutes_safety.py`（新規） | 33ケース：M-1（読み取り専用 kind ごとのモード、replan と implementation が変わらないこと）、M-2（型ごとの正規化と件数・長さの上限）、L-1/L-2（見出しの偽装防止、伏せ字化、フェンスの長さ、空の Goal、`start_goal` が書いた議事録ファイルの中身） |

## 実施した検証と結果（workdir の `.venv` で実行）
- `pytest -q`（全体）→ **178 passed, 3 skipped**。STEP5 で報告された `test_autonomous_mock_completes_with_work_orders` の失敗は、今回の全体実行では再現しませんでした。
- `pytest -q tests/test_read_only_kinds_and_minutes_safety.py` → 33 passed
- 長い行（E501）を直したあとに再実行：`ruff check src tests` → All checks passed／`mypy src` → Success（44ファイル）／関連テスト5ファイル → 73 passed
  - E501 の修正は行を分けただけですが、そのあと全体の pytest は再実行していません。

## 未解決事項
1. **M-1 の効き目は実 Cursor では確認していません**。`--mode ask` で実際に書き込みが拒否されるかは Cursor CLI 側の動作次第です。また読み取り専用の kind は今もワークツリーを使わず、本体のワークスペースで動きます。より強く守るなら「使い捨てのワークツリーで実行する」案（監査の推奨の後半）が残ります。
2. 修正前のコードでテストが失敗することは、今回は確かめていません（STEP5 の PoC で、修正前の挙動は確認済み）。
3. L-3（Goal の全文が部門作業指示のプロンプトに入る）、I-3（監査ログの絶対パス）は指示の対象外なので未対応です。
4. 不安定なテストの疑い（STEP5 の未解決 2）は、1回の全体実行では再現しませんでした。原因はわからないままです。
5. 議事録の他の欄（タスク名・部門別追加タスクの表）は、テンプレートが作る固定文字列なので今回は対象外にしました。将来 LLM の出力（部長所見）が表に入るようになったら、同じエスケープが必要になります。

## `agent-b` ROLE `research.root-cause` MODE `read`

(FAILED: TimeoutError: timed out waiting for agent-b after prompt (saw_work=True, timeout_ms=600000))
(no report file; screen tail)
  にコピーして同じシナリオのタイムラインを記録す
  る調査用テストを動かします。 · summary

  Ran 2 shell commands

● プローブで実データが取れ、work order の完了から
  closure
  生成までは約1秒（タイムスタンプは秒単位）でした
  。次に、高負荷時に1回だけ出た失敗の詳細を取るた
  め、同じ負荷条件でログを残して再実行します。
  · summary

● Running cd
  /tmp/herdr-turns-snapshots/118456923149/T1-S6 …
  · 16s
  ⎿  $ cd /tmp/herdr-turns-snapshots/118456923149
     /T1-S6 && SP=/tmp/claude-1000/-home-ubuntu-w
     orkspace-ai-company-design/90c03188-fee4-4b9
     9-81bf-3a5e07fe4ca1/scratchpad/rc6 && export
     PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1;
     P=/home/ubuntu/workspace/ai_company_design/.
     venv/bin/python; for round in a b; d… (17s)
     (ctrl+b to run in background)

* Enchanting… (9m 36s · ↓ 11.3k tokens)
  ⎿  Tip: Use /btw to ask a side question without
     interrupting Claude

─────────────────────────────────────────────────
❯
─────────────────────────────────────────────────
  ⏵⏵ auto mode on · esc to interrupt
