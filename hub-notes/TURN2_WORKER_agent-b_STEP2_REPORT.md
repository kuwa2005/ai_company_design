# TURN2 agent-b STEP2 レポート（ROLE: dev.bugfix / MODE: write）

## 結果
指示の3件をすべて修正し、テストを追加しました。コミットはしていません。

| # | 指摘 | 修正内容 |
|---|---|---|
| (1) | 自動実行が hourly `max_runs` の DEFER で空回りする（agent-g T2-S1 課題1c） | そのサイクルで1件も開始できず、DEFER の理由がすべて時間枠の上限（`hourly_max_runs` / `hourly_max_cost` / `daily_max_runs` / `daily_max_cost`）だった場合、`run_autonomous` と `continue_until_gate` は `stopped_reason="budget_wait"` で止まるようにした。再開できる見込み時刻を計算し、進捗・CLI・次アクション案内に「約N分後（MM/DD HH:MM 頃）に `scheduler continue`」と表示する |
| (1) | 該当テストの安定化 | 下の「注意」を参照。テストには予算上限（1000）を明示した。実際の原因である ID 衝突（T1 STEP6 で特定）も直した |
| (2) | agent-d R-2：PostgreSQL の DuplicateColumn（`ProgrammingError`）を捕捉していない | `except (OperationalError, ProgrammingError)` に変更。`_is_duplicate_column_error` は SQLSTATE `42701`（`orig.pgcode` / `orig.sqlstate`）でも判定するようにした（メッセージが日本語などに翻訳されていても判定できる）。重複列以外のエラーは従来どおり例外を投げる |
| (3) | agent-d R-3：伏せ字が英語の `key=value` だけ | 日本語のキー（パスワード／パスフレーズ／暗証番号／APIキー（全角・空白入りも）／アクセスキー／シークレット(キー)／クライアントシークレット／アクセストークン／トークン／秘密鍵／プライベートキー／認証情報）を追加。区切りは `= : ＝ ：` のほか、空白だけ・「は」の形にも対応。英語のキーも区切りが空白だけの形（`PASSWORD hunter3`）に対応。PEM 形式の秘密鍵ブロックも伏せ字にする |

### 設計上の判断
- **伏せ字の誤検知対策**：区切りが空白だけ・「は」の弱い形では、値が秘密情報らしい場合（6文字以上で、数字か記号を含む）だけ伏せ字にします。これで「パスワード再設定機能」「パスワードは定期的に変更」「password reset flow」「秘密鍵の保管方法」のような普通の文は残ります。`=` や `：` で区切られている場合は、値の形に関係なく伏せ字にします。
- **再開時刻の計算**（`cost_governor.budget_window_wait`）：
  - 回数の上限：時間枠の中にある SPEND の記録を古い順に並べ、（件数 − 上限 + 1）件目が時間枠から外れる時刻を再開時刻とします。
  - 金額の上限：古い記録から差し引いていき、合計が上限を下回る時刻を再開時刻とします。
  - hourly → daily の順に調べます。上限が0（無効）の項目は飛ばします。
- **停止する条件は狭くしています**：1件でも開始できたサイクルや、`REQUIRE_APPROVAL` など時間枠以外の理由で DEFER されたサイクルでは止まりません（従来どおり進みます）。判定の直後に時間枠を抜けていた場合も止まらずに続けます。
- **監査ログ**：`autonomous_run_finished` / `scheduler_continue_finished` の metadata に、予算待ちの理由（と再開時刻）を記録します。

### 注意：不安定テストの原因について
- agent-g は「テストが上限 40 の前後で落ちる」と推測していました。しかし `tests/conftest.py` の `tmp_env` はすでに hourly `max_runs` を 1000 に上書きしているので、**このテストが上限 40 に当たることはありません**（推測は外れです）。
- 指示に従い、テスト側でも上限を明示し、`auto.budget_wait is None` も確認するようにしました。
- 実際の原因は、T1 STEP6 で特定した **ID 衝突**（`new_id` の乱数部分が 24bit。1秒あたり約200件の ID 発行で、1回あたり約0.2〜0.4%の確率で `UNIQUE constraint failed`）です。`src/ai_company/ids.py` の乱数部分を 64bit（`token_hex(8)`）に変更しました。ID 長は最大で約37文字なので、列（`String(64)`）に収まります。ID の形式に依存しているコードは無いことを grep で確認しました。
- 281行目の時刻比較は、すでに誰かが rowid（挿入順）での比較に書き換えていました（STEP6 の修正案どおり）。

## 変更したファイル
- `src/ai_company/services/cost_governor.py`：`TIME_WINDOW_DEFER_REASONS`、`BudgetWindowWait`、`budget_window_wait()` を追加
- `src/ai_company/services/autonomous.py`：`AutonomousResult.budget_wait`、`_time_window_stall()`、両ループでの `budget_wait` 停止、監査 metadata
- `src/ai_company/services/secretary.py`：`human_next_actions` に `budget_wait` の説明と案内を追加（「人の操作は不要」の分岐より先に判定する）
- `src/ai_company/cli.py`：`start` と `scheduler continue` の停止理由に「予算待ち（時間枠の上限）」を追加
- `src/ai_company/db/__init__.py`：R-2
- `src/ai_company/services/redact.py`：R-3
- `src/ai_company/ids.py`：ID の乱数部分を 64bit に
- テスト
  - 新規 `tests/test_budget_wait.py`（6件）：上限未満なら None／再開時刻の計算／daily の上限／自動実行が空回りせず停止し、案内文が正しいこと／同じ時間枠の中で continue しても1サイクルで停止すること／時間枠が過ぎれば再開し、新しい時間枠でまた止まること／CLI の表示
  - 新規 `tests/test_redact.py`（24件）：日本語・全角・空白だけの区切りの秘密情報が伏せ字になること、普通の文は残ること、PEM、`redact_obj`、議事録の Goal 引用
  - `tests/test_migration_paths.py` に2件追加：PostgreSQL 型の `ProgrammingError`（SQLSTATE 42701）を競合として許容すること／SQLSTATE による判定（42601 は許容しない）
  - `tests/test_department_orders.py`：該当テストに予算上限の明示と `budget_wait is None` の確認を追加

## 検証（実施したもの）
- `pytest -q`：**226 passed, 3 skipped**（変更前のベースラインは 194 passed、新規32件）。2回実行し、どちらも同じ結果
- `ruff check src tests`：All checks passed
- `mypy src`：Success（45ファイル）
- 不安定だったテスト `test_autonomous_mock_completes_with_work_orders`：8本同時実行 × 3回、計24回すべて合格
- 手動 E2E（既定の `config/budget.yaml`、hourly 40。データはスクラッチ領域）：
  - `ai-company start "顧客向けの勤怠管理Webサービスを作って販売したい" --autonomous --runner mock --max-cycles 300` → **3.6秒、21サイクル、開始40回で「予算待ち（時間枠の上限）」として停止**（以前は最大サイクルまで空回り）。案内には「直近1時間の実行回数上限（40 / 40）… 約60分後（11/18 01:12 頃）に… `ai-company scheduler continue --runner mock`」「config/budget.yaml の見直し」が表示された
  - 続けて `ai-company scheduler continue --runner mock` → 1サイクル、開始0回で即座に予算待ちとして停止
- PostgreSQL の実機での確認はしていません（イベントフックで PostgreSQL 型の例外を注入して確認しました）。実際の Cursor ランナーでの確認もしていません。

## 未解決の課題
1. **既定設定では、SaaS の依頼は mock でも1時間以内に終わらない**（実行は約43回、上限は40回）。今回は空回りしないようにしただけで、上限そのもの（`budget.yaml`）は変えていません。上限を引き上げるか、部門作業を回数の計算から外すかは、方針判断が必要です。
2. 予算待ちで止まっても、秘書レポートの「予算待ち」件数（DEFERRED_BUDGET の数）が0と表示される場合があります。DEFER されたタスクが次のサイクルで READY に戻されるためです。「次にやること」の案内は正しく出ていますが、件数表示の意味は整理したほうがよいです。
3. 伏せ字はパターン方式なので、すべての形式は防げません（例：キー名の無い長いランダム文字列）。agent-d の R-4（Goal の全文をプロンプトに渡している）は今回の対象外で、未対応です。
4. T1 STEP6 の二次被害（並列 mock スレッドで例外が出ると Worker の枠が漏れて止まる）は、今回の指示の対象外のため、未対応です。ID 衝突を直したので発生頻度は大きく下がりますが、他の例外では起こり得ます。
5. コミットはしていません。
