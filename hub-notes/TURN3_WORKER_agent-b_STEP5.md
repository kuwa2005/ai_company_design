# Turn 3 worker `agent-b` step 5
ROLE: dev.bugfix
MODE: write

(report: TURN3_WORKER_agent-b_STEP5_REPORT.md)
# TURN3 agent-b STEP5 レポート（ROLE: dev.bugfix / MODE: write）

## 結果
agent-c T3-S4 の N-1 / N-2 / N-3 を修正し、テストを8件追加しました。コミットはしていません。

| # | 指摘 | 修正内容 |
|---|---|---|
| N-1 (a) | 再開の案内に `--project` が無い | `secretary.scheduler_continue_command(runner, project_id)` を追加。`human_next_actions` の4か所の再開コマンドは、案件が分かっていれば `ai-company scheduler continue --runner X --project <id>` と表示する。単独の `status` は、要約と同じ案件（省略時は最新の案件）の id を案内に渡す |
| N-1 (b) | `--project` なしの `scheduler continue` では完了処理が走らない | `autonomous._complete_finished_projects()` を追加。`project_id` が無いとき、完了条件（`_project_complete`）を満たした ACTIVE の案件を、すべて DONE にしてリリース候補を作る。呼ぶのはループの先頭（ほかの案件に実行できる作業が残っていなければ `all_implementation_done` で停止）と、アイドルで止まる分岐（従来は `idle_incomplete` になっていた）。完了した案件は `AutonomousResult.completed_project_ids` に残す |
| N-2 | 完了した案件に `decide` して改訂を起票しても、案件が DONE のまま | `decisions.apply_president_decision` で、改訂タスクを1件以上起票し、かつ案件が DONE なら ACTIVE に戻し、監査に `project_reopened`（reason=president_decision_revisions、decision_key）を記録する。`DecisionApplied.reopened` を追加。CLI の `decide` は「案件を再開しました（完了 → 進行中）…」と再開コマンド（`--project` と推定した runner 付き）を表示する。改訂が終われば、通常の完了処理で**新しいリリース候補**が作られる（古い候補は残る） |
| N-3 | 単独の `status` の再開案内が `--runner cursor` で固定 | `secretary.infer_runner(session, project_id)`：直近の Execution の `runner_kind` を返す（実行が無ければ既定の cursor）。**mock の Execution は `runner_kind` が NULL だったので、`run_mock_worker` で `runner_kind="mock"` を記録するようにした**。単独の `status` と `decide` の案内はこの推定を使う |

## 変更したファイル
- `src/ai_company/services/secretary.py`：`scheduler_continue_command`、`infer_runner`、`human_next_actions` の再開コマンドを差し替え
- `src/ai_company/services/autonomous.py`：`_complete_finished_projects`、`AutonomousResult.completed_project_ids`、`continue_until_gate` の2か所の分岐
- `src/ai_company/services/decisions.py`：`_reopen_if_done`、`DecisionApplied.reopened`
- `src/ai_company/services/workers.py`：mock の Execution に `runner_kind="mock"`
- `src/ai_company/cli.py`：`status` で案件を補完し runner を推定、`decide` で再開を表示
- 新規 `tests/test_resume_guidance.py`（8件）
  - N-1：コマンド文字列／予算待ちの案内に `--project` が付く／**予算待ちで止めたあと `--project` なしで continue すると、案件が DONE になりリリース候補が作られる**（2回目は何もしない）
  - N-2：完了後の decide → 改訂を起票、ACTIVE に戻る、`project_reopened` を記録、continue で再び DONE、新しいリリース候補（前と別 id）／進行中の案件では再開扱いにしない／CLI の decide が再開とコマンドを表示する
  - N-3：実行が無ければ cursor、mock 実行後は mock／CLI の `status` が `--runner mock --project <id>` を案内し、`--runner cursor` を出さない

## 検証（実施したもの）
- `pytest tests/test_resume_guidance.py` → 8 passed
- **修正が効いていることの確認**：N-1 (b) の2か所を一時的に無効にすると、`test_continue_without_project_completes_finished_projects` が**失敗**しました。確認後、元に戻しています（バックアップから復元し、該当2か所を grep で確認）。
- `pytest -q`（全体）→ **340 passed, 3 skipped**
- `ruff check src tests` → All checks passed
- `mypy src` → Success（46ファイル）
- CLI は CliRunner（pytest）で確認しました。実際の端末での手動実行と、実際の Cursor ランナーでの確認はしていません。

## 未解決の課題・注意点
1. rich は長い行を端末の幅で折り返すため、狭い端末では `--project PROJECT-…` が2行に分かれて表示されることがあります（コピーするときに注意。表示上の問題で、内容は正しい）。
2. 案件を再開しても、**古いリリース候補は削除も「無効」の印付けもしていません**。新しい候補ができるまでは古い候補が最新に見えます。必要なら、リリース候補に「回答の前」と注記するか、無効の印を付ける仕組みが要ります。
3. 改訂が起票されなかった decide（関係する部門作業が無い、記録だけ）では、案件は完了のままです。方針として「完了後の回答は記録だけ」を許す形です。
4. `--project` なしの continue で、ほかの案件に実行できる作業が残っているときは、完了処理だけをして続行します（全体が止まるまで回す、従来どおりの意味）。
5. 既存 DB の古い mock 実行は `runner_kind` が NULL のままです。その案件で新しく実行するまでは、推定は既定の cursor になります。
6. コミットはしていません。
