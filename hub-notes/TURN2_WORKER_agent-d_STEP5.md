# Turn 2 worker `agent-d` step 5
ROLE: dev.bugfix
MODE: write

(report: TURN2_WORKER_agent-d_STEP5_REPORT.md)
# TURN2 STEP5 REPORT — agent-d / ROLE `dev.bugfix` / MODE `write`

## 結果
agent-b の T2-S4 監査レポートの **L-1 / L-2 / L-3** を、最小限の修正で対応しました。テストを追加し、全体のテスト・ruff・mypy はすべて成功しています。コミットはしていません。

### L-1 parser のエラー文字列に含まれる LLM の値 → 伏せ字化
- `result_parser.py`：`_err_val()` を追加しました。処理は `redact_text`、`single_line`、40文字での切り詰めの順です。
- `parse_head_brief_result` の `invalid_status:` / `invalid_decider:` / `invalid_work_order_key:` では、値をこの関数に通してからエラー文字列に入れます。
- `head_briefs.fallback_head_brief`：念のため、ここでも reason を `redact_text(...)[:300]` に通します。そのうえで `constraints.fallback_reason`、議事録、監査 metadata（DB と `audit.jsonl`）に保存します。経路を問わず、出口の1か所で伏せ字にするためです。

### L-2 部長の出力・部門作業の結果を、保存の時点で伏せ字化
- `head_briefs.apply_head_brief`：`head_statement` は `redact_text` に、`head_open_questions` と `head_handoff_requests` は `redact_obj` に通してから `task.constraints` に保存します（構造は保ちます）。
- `department_orders.record_department_work_result`：`work_order_summary` と `work_order_issues` の各項目を `redact_text` に通してから保存します。読み出す側の伏せ字化はそのまま残しています（二重の防御）。

### L-3 部長が作った Work Order にも「文書のみ」のルールを付ける
- `department_orders._DOC_RULE` を公開名 `DOC_RULE` に改名しました（参照しているのは同じファイル内だけです）。
- `head_briefs.validate_head_brief`：部長の `objective` の末尾に、必ず `\n{DOC_RULE}` を付けます。テンプレートから作る Work Order と同じ扱いになります。

## 変更したファイル
- `src/ai_company/services/result_parser.py`（L-1）
- `src/ai_company/services/head_briefs.py`（L-1・L-2・L-3。redact のインポートを追加）
- `src/ai_company/services/department_orders.py`（L-2・L-3。`DOC_RULE` への改名と redact のインポート）
- `tests/test_head_brief_redaction.py`（新規、5件）
  - `test_parser_errors_redact_and_shorten_llm_values`：key / decider に入れた秘密情報がエラーに出ないこと。改行が無いこと。長さの上限
  - `test_fallback_reason_is_redacted_in_db_and_audit`：agent-b の PoC と同じ入力で、constraints・監査イベント・`audit.jsonl` に平文が残らないこと
  - `test_head_output_is_stored_redacted`：statement、open_questions、handoff_requests が伏せ字で保存され、構造（decider・部 id）は保たれること
  - `test_department_work_result_is_stored_redacted`：summary と issues が伏せ字で保存されること
  - `test_head_orders_carry_document_only_rule`：部長の objective の末尾に `DOC_RULE` が付くこと

## 実施した検証と結果（workdir、`.venv`）
- `pytest tests/test_head_brief_redaction.py`：5 passed
- `pytest tests/test_head_briefs.py tests/test_head_brief_caps_and_minutes.py tests/test_department_orders.py tests/test_result_parser.py`：47 passed（既存のアサーション `invalid_work_order_key:Legal-X` などは変わっていません）
- `pytest`（全体）：**268 passed, 3 skipped**（106秒）
- `ruff check src tests`：All checks passed!（修正中に出た import の並び順と行の長さの指摘は直しました）
- `mypy src`：Success（45ファイル）

## 未解決の課題
1. agent-b の H-1（title の改行が自問監査のプロンプトに出る）、M-1（`status` の Rich markup と制御文字）、M-2（議事録の statement 行の偽装）は、このステップの範囲外です。M-2 は前のステップの `_md_inline` で改行と `#` を潰していますが、行頭の `-` の偽装への対策（接頭辞を付けるか、エスケープするか）は確認していません。
2. 伏せ字化は `redact.py` のパターンに依存します（パターンに合わない秘密情報は残ります）。
3. 部長の objective は parser で600文字に切り詰めたあとに `DOC_RULE` を足すので、最終的な objective は最大で約660文字になります。
4. 既存の DB に、すでに平文で保存されている constraints をさかのぼって伏せ字にはしていません。
5. 実際の Cursor ランナーでの確認はしていません。
