# Turn 2 worker `agent-d` step 3
ROLE: dev.bugfix
MODE: write

(report: TURN2_WORKER_agent-d_STEP3_REPORT.md)
# TURN2 STEP3 REPORT — agent-d / ROLE `dev.bugfix` / MODE `write`

## 結果
agent-c の T2-S2 レビューの **H-1** と **M-1** を、最小限の修正で対応しました。テストを追加し、全体のテストは成功しています。コミットはしていません。

### H-1 上限による却下を fatal にしない
- `src/ai_company/services/head_briefs.py`
  - `_is_non_fatal_rejection()` を追加しました。却下理由が「起票済み（冪等）」または「上限: …」（1会議あたり／1部あたり／見積コスト）のものは、fatal の判定から除外します。
  - 部長の指示が**上限だけ**で全件却下された場合は fatal にしません。`brief_applied` で終わり、保留していたテンプレートはフォールバックで起票しません。却下分は `meeting_work_order_deferred` として監査に残ります。これで、上限をすり抜けて5件目が起票される事象は起きなくなります。
  - 不正な指示（他部の key・課・ロール）だけで全件却下された場合は、従来どおり fatal になり、フォールバックします。

### M-1 部長出力の議事録エスケープ・伏せ字化・`to_department_id` の検証
- `src/ai_company/services/head_briefs.py`
  - `_md_inline()` を追加しました。処理は順に、`redact_text` で伏せ字化 → 改行や空白を1つの空白にまとめる → Markdown の特殊文字（`` \ ` * _ # | < > [ ] ~ ``）をバックスラッシュでエスケープ、です。
  - `_append_heads_minutes` では、statement、commitments、concerns、open_questions、handoff の request、起票と見送りの key・title・reason、fallback の理由を、すべて `_md_inline` を通して出力するようにしました。
  - 他部への依頼は、部 id ではなく既知の部の**日本語名**で表示します。未知の id は出力しません。
- `src/ai_company/services/result_parser.py`（`parse_head_brief_result`）
  - `handoff_requests[].to_department_id` は、`org.DEPARTMENTS` に存在する部 id だけを残すようにしました（前後の空白は除去）。未知の id の項目は捨て、`parse_notes` に `handoff_unknown_department_dropped` を記録します。
  - 項目を捨てても、所見全体は失敗にしません。これにより、constraints（`head_handoff_requests`）にも未知の id は保存されません。

## 変更したファイル
- `src/ai_company/services/head_briefs.py`（H-1・M-1）
- `src/ai_company/services/result_parser.py`（M-1：to_department_id の検証）
- `tests/test_head_brief_caps_and_minutes.py`（新規、5テスト）
  - `test_cap_rejection_is_not_fatal`：上限だけの却下では fatal が None になること
  - `test_invalid_rejection_is_still_fatal`：不正な指示による却下は従来どおり fatal になること
  - `test_cap_rejected_brief_does_not_exceed_cap_via_fallback`：会議の上限に達した状態で部長が指示を返しても、フォールバックが起きず、department_work の件数が増えないこと（H-1 の退行防止）
  - `test_minutes_escape_and_redact_head_output`：見出しの偽装（`## 決定事項`、`# 偽見出し`）、偽のリスト項目、`password=` や `api_key: sk-…` の伏せ字化、`|` とバッククォートのエスケープ、依頼先が部名で表示されること
  - `test_unknown_handoff_department_is_dropped`：未知の部 id を捨てることと、notes に記録されること

## 実施した検証と結果（workdir、`.venv`）
- `pytest tests/test_head_brief_caps_and_minutes.py tests/test_head_briefs.py`: 20 passed
- `pytest`（全体）: **231 passed, 3 skipped**（100秒）
- `ruff check src tests`: All checks passed!
- `mypy src`: Success（45ファイル）

## 未解決の課題
1. 伏せ字化は既存の `redact_text` のパターンに依存しています。workdir の `redact.py` は agent-b の作業で変更されていますが、日本語のキー（「パスワード: …」）がどこまで伏せ字になるかは、このステップでは確認していません。
2. 上限で見送った部長の指示は、議事録には「見送り」として残ります。CLI の `start` の画面には表示されません。
3. agent-c の M-2（部長の権限プロファイル）、L-1（READY のまま止まった brief があると自問ループが永久に待つ）、実際の Cursor ランナーでの head_brief の確認は、範囲外のため手を付けていません。
4. `_md_inline` はエスケープしたあとも本文に `\` が残るため、議事録を生のテキストとして読むと、少し読みにくくなります（安全性を優先しました）。
