# TURN1 agent-b STEP6 レポート（ROLE: research.root-cause / MODE: read）

## 結論（要約）
- 報告どおりの失敗（281行目 `done_events[t.id] <= first_closure.created_at` の assert）は、S6 では**再現しませんでした**。このテストの実行は約140回で、うち全体実行は10回です。
- 代わりに、**このテストを不安定にする確かな原因を2つ見つけ、再現もできました**。
  1. **ID 衝突（根本原因・確定）**：`new_id()` は「秒単位の時刻＋24bit 乱数」なので、同じ秒に大量の ID を発行すると誕生日衝突が起きます。その結果 `UNIQUE constraint failed: audit_events.id` で落ちます。
  2. **衝突（あるいは任意の例外）が並列 mock スレッド内で起きると、案件が止まる（二次被害・確定）**：雇用済みの Worker が終了されずに残り、ロールの同時実行枠を占有し続けます。そのため該当タスクは THROTTLE され続け、300 サイクルで `max_cycles` 停止になります。
- 281行目そのものの失敗について、S6 のコードで考えられる経路は「壁時計の巻き戻り」だけです（推測・未確認）。詳しくは下の「281行目について」に書きます。

## 再現手順と観測結果
環境：スナップショット T1-S6 は**調査の途中で削除されました**（getcwd エラーが出て、ディレクトリが空になりました）。そのため、削除前に取ったコピー（スクラッチ領域）で調査を続けました。workdir の `.venv/bin/python` を使い、`PYTHONPATH=src`、`--basetemp` はスクラッチ領域に置いています。

| 実行 | 回数 | 結果 |
|---|---|---|
| 単体を直列で実行 | 3 + 40 | すべて合格 |
| 全体実行（単独1回、3本同時を3回、合計10本） | 10 | すべて合格（145 passed, 3 skipped） |
| 単体を8本同時 × 3回 | 24 | すべて合格 |
| 全体3本同時実行中に単体を12回 | 12 | **1回失敗「1 failed, 1 error」**（出力は保存できず） |
| 同じシナリオの調査用テスト（8本同時 × 3回） | 24 | **1回失敗：`IntegrityError: UNIQUE constraint failed: audit_events.id`**（`worker_hired` の監査 ID `AUD-…-FE08AA` が重複。テスト本体の失敗と teardown のエラーで「1 failed, 1 error」になり、上の失敗と同じ形） |

### 1. ID 衝突の根拠
- `src/ai_company/ids.py`: `f"{prefix}-{%Y%m%d%H%M%S}-{secrets.token_hex(3)}"`。同じ prefix・同じ秒の中では、乱数部分が 2^24（約1677万通り）しかありません。
- 実測（調査用テストの DB 48個から集計）：1回の実行で ID を約1,000件発行します。同じ prefix・同じ秒に最大で **205件** 集中します（会議の Work Order が入って mock の Worker 起動が約43回になったためです）。
- 誕生日近似で、**このテスト1回あたりの衝突確率は約0.16〜0.38%** です。全体実行では他の E2E 系テストの分も加わります。観測された衝突（約140回中2回）とおおむね合っています。
- 「全体実行のときだけ」に見えたのは、負荷が高いと同じ秒に発行が集中しやすいことと、試行回数が少なかったことが原因とみられます（推測）。

### 2. スレッド内の例外が案件を止める根拠（例外を注入して確認）
- 調査用テスト：`workers.run_mock_worker` を差し替え、最初の `department_work` タスクで1回だけ例外を出しました（衝突を模したもの）。
- 結果：`stopped_reason=max_cycles`、`release_candidate_id=None`。該当タスクは `READY` のまま、`task_started` は記録されていません。最後のスケジューラの判断は `THROTTLE role_capacity:product_planner:1/1` でした。
- 仕組み：`scheduler.run_once` が mock の並列バッチを動かすとき、メインのセッションで `hire_worker` を実行して commit してから、スレッドを起動します（`scheduler.py:331-345`）。スレッドは自分のセッションで処理し、例外が出ると全体がロールバックされます。そのため、Worker の終了処理（`terminate_worker`）も消えます。`executor.run_mock_jobs_parallel` は例外を `JobResult(ok=False)` にするだけです。その後スケジューラは `release_lease` しか行わず、Worker・予約予算・タスクの状態を後始末しません。残った Worker が `max_per_role`（ロールごとの同時実行の上限）を占有し続けます。
- このテストでは、281行目より手前の `assert auto.release_candidate_id is not None` で落ちる形になります。

### 3. 281行目について（未解明・推測を含む）
- 確認したこと：closure の起票は `maybe_spawn_closure_loop` からしか行われません。待機条件 `_open_department_work` は、`_OPEN`（BACKLOG/WAITING/READY/RUNNING/REVIEW_REQUIRED/FAILED/BLOCKED/DEFERRED_BUDGET）をすべて含んでいます。Work Order が DONE になる処理と `task_completed` の監査は、同じトランザクションの中で行われます。並列スレッドは、メインの次のサイクルより前に commit します。
- 調査用テスト（24回）では、audit の rowid（挿入順）で見て「Work Order の完了 → closure の起票」の順序は**常に守られていました**。同じ ID への `task_completed` の重複も0件です。closure 起票と最後の Work Order 完了の差は、**毎回ちょうど1.0秒**でした。
- 両方の時刻は SQLite の `CURRENT_TIMESTAMP`（秒単位、壁時計）です。同じ秒なら `<=` は成立します。したがって、S6 のコードで 281行目が落ちる経路は「**壁時計が1秒以上巻き戻る**」場合だけと判断しています。WSL2 では、ホストとの時刻同期で時計が後ろに飛ぶことがあり、高負荷時に起きやすいとされます（推測・未確認）。
- agent-d が失敗を見た S5 は、HEAD が stash コミット `a5f9d72` でした。stash には未追跡ファイル（`department_orders.py`、テスト本体など）が入っていないため、**S5 は再構成できませんでした**。S5 当時のテストや実装が今と違っていた可能性も否定できません。

## 修正案（実装はしていません）
| 優先 | 対象 | 案 |
|---|---|---|
| 高 | `src/ai_company/ids.py` | 乱数部分を増やす（例：`secrets.token_hex(8)`、64bit）か、ULID 方式にする。時刻の接頭辞は読みやすさのために残してよいです。ID 列は `String(64)` なので長さは足ります。テスト案：同じ秒に10万件発行しても重複しないこと |
| 高 | `src/ai_company/services/scheduler.py`（mock 並列バッチの後処理、331行目付近） | `job.ok` が False で、タスクが DONE になっていないときは、メインのセッションで次の後始末をする：Worker を `terminate_worker(..., FAILED/TERMINATED)` で終わらせる、予約予算を解放する、タスクを `retry_count+1` して READY（上限を超えたら FAILED）に戻す、`worker_crashed` を監査に記録する。テスト案：例外を注入しても release まで完走すること（上の調査用テストがそのまま使えます） |
| 中 | `cleanup.run_cleanup` | 実行中の Execution が無いのに ACTIVE/HIRED のままの mock Worker を回収する（上の修正の保険） |
| 中 | `tests/test_department_orders.py:265-281` | 壁時計の比較をやめ、因果の順序で検証する。例：audit の rowid で、各 Work Order の `task_completed` が closure タスクの `task_created` より前にあることを確かめる。少なくとも assert に時刻を出すメッセージを付け、次に起きたときに原因を追えるようにする。待機ロジック自体は、既存の `test_closure_loop_waits_for_open_department_work` が決定的に検証しています |
| 低 | 運用 | 再発時の切り分け用に、衝突が起きても `UNIQUE constraint failed` がログで分かるようにする（現状でも分かります） |

## 変更したファイル
- このレポートだけです（`hub-notes/TURN1_WORKER_agent-b_STEP6_REPORT.md`）。workdir とスナップショットは編集していません。
- 調査用テスト（`test_zz_probe.py`、`test_zz_inject.py`）は、スクラッチ領域にあるスナップショットのコピーの中でだけ作成・実行しました。

## 未解決の課題
1. 281行目の失敗そのものは再現できず、原因は推測にとどまります（壁時計の巻き戻り、または S5 との差分）。上の修正案のテスト変更で、壁時計に依存しない形にできます。
2. 実際の Cursor ランナーで、並列でない経路の例外も同じように Worker 枠を漏らすかは確認していません。
3. 本番の運用でも、同じ秒に大量の ID を発行すれば衝突は起こり得ます（mock より遅い Cursor では起きにくいはずですが、未確認です）。
4. スナップショットが調査中に削除される件は、ランナー側の問題としてリーダーに共有します。
