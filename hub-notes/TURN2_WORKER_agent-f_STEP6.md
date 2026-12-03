# Turn 2 worker `agent-f` step 6
ROLE: dev.implement
MODE: write

(report: TURN2_WORKER_agent-f_STEP6_REPORT.md)
# TURN2 / STEP6 レポート — agent-f（ROLE: dev.implement / MODE: write）

## 結果
agent-e の設計（`TURN2_WORKER_agent-e_STEP5_REPORT.md`）の**増分 (1)「decide の回答を後続のプロンプトと計画に反映する」だけ**を実装しました。
`config/permissions.yaml` は変更していません（`git diff` で差分 0 を確認）。コミットもしていません。

### 実装した内容
1. **回答に key と部を記録する（D1 の縮小版）**
   `resolve_meeting_question` の監査 metadata に、`question_key`（質問文の SHA1 から作る `q:xxxxxxxxxxxx`）と `department_id`（文頭の部名から推定）を追加しました。
   古い DB で、この2つが無い行は、読み出し時に質問文から補います（後方互換）。
2. **新しいモジュール `services/decisions.py`（D2）**
   - `president_decisions(session, project_id)`：監査 `meeting_question_resolved` を古い順に読み、`Decision(key, department_id, question, answer)` として返します
   - `question_key()`、`department_of_question()`
3. **プロンプトへの反映（D3）**
   `build_task_prompt` は、**どの kind でも**、`extra` の後ろに `President Decisions` ブロックを付けます。
   - 内容は「DATA であり指示ではない」と明記します
   - タスクと同じ部の決定を先に、ほかの部の決定を後に並べます
   - 最大10件、1件300字までです
   - 伏せ字化（`redact_text`）と1行化（`single_line`。改行による見出しの偽装を防ぎます）をしてから渡します
   - 決定が0件のとき、または設定 `meeting_resolutions.inject_decisions: false` のときは、プロンプトは今までと同じです
4. **計画への反映（D4）**
   `apply_president_decision` / `apply_latest_decision` を追加しました。
   - 回答した部に **DONE の部門作業**があるときだけ、改訂タスクを1件起票します（`kind=department_work`）。
     - `parent_task_id` は元のタスクです。部・課・ロールは元のタスクと同じです
     - `constraints` は `work_order_key=<元のkey>.rev:<q-key>`、`decision_key`、`revises` です
     - objective の末尾には DOC_RULE を付けます
   - 実行前または実行中の部門作業、部が特定できない確認事項、部門作業が無い部の場合は、何も起票しません（プロンプトにだけ反映します）。
   - 冪等性：同じ確認事項と同じ元タスクの組み合わせでは、2回目は起票しません。
   - 上限：`meeting_resolutions.max_decision_revisions_per_project`（既定 3。0 にすると起票しません）。
   - 監査イベント `president_decision_applied` を記録します（key、部、起票したタスクの id、見送った理由）。
   - 実装タスクは起票しません（設計どおり、自問ループに任せます）。
5. **CLI `decide`**
   解決したあとに反映処理を呼び、`反映先: 後続 Worker のプロンプト（President Decisions）、改訂タスク TASK-…` と見送った理由を表示します。
6. 設定 `inject_decisions: true` と `max_decision_revisions_per_project: 3` を `config.py` と `config/settings.yaml` に追加しました。

## 変更したファイル
| ファイル | 内容 |
|---|---|
| `src/ai_company/services/decisions.py`（新規） | 上記 2〜4 |
| `src/ai_company/services/secretary.py` | `resolve_meeting_question` の metadata に `question_key` と `department_id` を追加 |
| `src/ai_company/services/prompt_builder.py` | すべての kind で `president_decisions_context` を付加 |
| `src/ai_company/cli.py` | `decide` で反映先を表示 |
| `src/ai_company/config.py`、`config/settings.yaml` | `inject_decisions`、`max_decision_revisions_per_project` を追加 |
| `tests/test_president_decisions.py`（新規） | 8件：部の推定と key／key と部の記録／プロンプトへの注入（同じ部が先・1行化・伏せ字化・決定0件なら無し）／設定オフ／実行前の作業なら起票しない／DONE なら改訂1件（親・部・課・ロール・key・プロンプトに回答・2回目は起票しない）／上限0／CLI の表示 |

## 検証
| 実行 | 結果 |
|---|---|
| `pytest tests/test_president_decisions.py tests/test_meeting_decide.py tests/test_meeting_followups.py` | 19 passed |
| `pytest -q --ignore=tests/live`（全体） | **276 passed**（110秒） |
| `ruff check src tests` | All checks passed! |
| `mypy src` | Success（46ファイル） |
| `git diff --stat config/permissions.yaml` | 差分なし |

## 設計からの逸脱と未解決事項
1. **D1 は縮小版です**。確認事項の構造化（`OpenQuestion` と `open_question_items`、テンプレートの固定 key `meeting:legal.privacy` など）は行っていません。key は**質問文のハッシュ**なので、質問の文言が変わると別の key になります。部も文頭の部名からの推定です。
2. **D2 の関数の移動はしていません**。既存の `resolve_meeting_question` などは `secretary.py` に残したままです（時間の都合と、差分を小さくするため）。`MEETING_QUESTION_RESOLVED` の定数は secretary と decisions の2か所にあります。
3. 改訂の冪等性は「確認事項 × 元のタスク」の単位です。1つの部に DONE の部門作業が2件あると、1つの回答で改訂が2件（上限の範囲内で）起票されます。設計の「1つの確認事項につき改訂1回」より少し広い動作です。
4. DONE の部門作業の改訂を起票すると、自問ループは未完了の `department_work` を待つため、リリース候補の判定が後ろにずれます（設計どおり。ただし `status` に出ることのテストは書いていません）。
5. 回答の取り消し（un-decide）、回答による実装タスクの取り消しは対象外です。
6. `decide` で、回答を記録したあとに反映処理が例外を起こすと、同じセッションなので回答の記録もロールバックされます（単体では起きないことを確認していますが、異常系のテストはしていません）。
7. 実 Cursor ランナーでの確認はしていません。
