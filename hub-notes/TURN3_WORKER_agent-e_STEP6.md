# Turn 3 worker `agent-e` step 6
ROLE: qa.review
MODE: read

(report: TURN3_WORKER_agent-e_STEP6_REPORT.md)
# TURN3 STEP6 REPORT — agent-e（ROLE: qa.review / MODE: read）

対象: agent-b T3-S5 の差分
- `autonomous._complete_finished_projects` と `continue_until_gate` の2か所の分岐
- `decisions._reopen_if_done`
- `secretary.infer_runner` / `scheduler_continue_command`
- `workers.run_mock_worker` の `runner_kind="mock"`
- 関連する `cli.py` の `status` / `decide` の表示

スナップショット: `/tmp/herdr-turns-snapshots/118456923149/T3-S6`

## 総評
`--project` なしの完了処理（N-1）と runner の推定（N-3）は、意図どおりに動いていて妥当です。
ただし **N-2（回答による案件の再開）は、実際には改訂を実行しないまま、すぐ完了に戻ります**（H-1。PoC で再現）。追加されたテストは「再び DONE になり、新しいリリース候補ができる」ことしか確認しておらず、**改訂が実行されたかどうかを見ていない**ため、この不具合を見逃しています。

## 指摘（重要度順）

### H-1 再開した案件が、改訂タスクを1件も実行しないまま、最初のサイクルで DONE に戻る（PoC で再現）
- 該当: `decisions._reopen_if_done`（ACTIVE に戻す）と、`autonomous._project_complete`（完了の判定）の組み合わせ
- 原因:
  - `_project_complete` = `all_implementation_done`（kind=implementation だけを見る）かつ `closure_loops_finished`（最後の自問フェーズが DONE）です。**開いている `department_work` を見ていません。**
  - 通常の流れでは、部門作業が残っているあいだは自問ループが起票されないので、問題は表に出ません。しかし完了後の再開では、自問ループがすでに完了済みなので、改訂（`department_work`、READY）が残っていても、完了条件は最初から True です。
- PoC（スクラッチパッドの `t3s6/test_poc_reopen.py`。スナップショット上で実行）: SaaS の依頼を mock で完走 → `decide #1` で改訂2件を起票し、案件は ACTIVE に戻る → `continue_until_gate(project_id=pid)` を実行すると、次のようになりました。
  - `stopped_reason=all_implementation_done`、**cycles=1、started=0**
  - 改訂2件は **READY のまま**
  - 案件は DONE になり、**新しいリリース候補が改訂の前に作られる**
- その後 `--project` なしで continue すると、改訂は実行されて DONE になります。しかし案件はすでに DONE なので、**改訂を反映したリリース候補は作られません**（停止理由は `idle_incomplete`）。
- 影響: `decide` の画面は「改訂タスクを実行し、完了後にリリース候補を作り直します」と表示し、`continue --project <id>` を案内します。しかし、その案内どおりに操作すると改訂は実行されず、**回答を反映していないリリース候補**ができます。社長への説明と実際の動作が逆になっています。
- テストの漏れ: `test_decide_after_done_reopens_project_and_rereleases` は、改訂タスクの状態と `started_total` を確認していません。
- 修正案（最小）:
  1. `_project_complete`（または `closure_loops_finished`）に、「同じ案件に未完了（DONE / CANCELLED 以外）の `department_work` と `head_brief` が無いこと」を加える。
  2. テストに、`second.started_total >= len(revision_task_ids)` と「改訂タスクが全件 DONE」を追加する。
  - 自問ループの再実行（改訂を自問監査で点検し直す）が必要かは、方針として別に判断が必要です。最小の修正では、改訂が完了したら完了とします。

### M-1 `--project` なしで1つの案件を完了したとき、ほかの案件が未完了でも停止理由が「実装完了」になる
- 該当: `continue_until_gate` のループ先頭の `if not project_id and _complete_finished_projects(...)`: `if not _has_runnable_work(None): stopped_reason = "all_implementation_done"`
- 案件 A が完了し、案件 B は実行できる作業が無いが未完了（WAITING のまま、依存待ち、完了条件を満たさない）の場合、全体の停止理由が `all_implementation_done`（「実装完了」）になります。本来は `idle_incomplete` で、B について案内すべき状態です。
- 修正案: 完了処理のあとも、残りの ACTIVE 案件があり、それが完了していない場合は `idle_incomplete` にする。または、停止理由を「完了 N 件、未完了 M 件」とする。

### L-1 `release_candidate_id` が、最後に完了した案件のものだけになる
- `_complete_finished_projects` は案件ごとに `result.release_candidate_id = art.id` で上書きします。複数の案件を一度に完了すると、CLI の「リリース候補=…」には最後の1件しか出ません（`completed_project_ids` には全件が残る）。表示と監査の metadata に、全件を出すことを推奨します。

### L-2 `_complete_finished_projects` を、毎サイクル全案件に対して評価している
- ループ先頭で毎回、すべての ACTIVE 案件について `_project_complete`（自問タスクの照会を含む）を実行します。案件が多いと、サイクルごとの照会が増えます。実用上は問題ない規模ですが、完了の候補を「このサイクルで状態が変わった案件」に絞る余地があります。

### L-3 `infer_runner` の並び順が、同じ秒の中では乱数 ID の順になる
- `order_by(Execution.started_at.desc(), Execution.id.desc())` です。`started_at` は秒の精度で、ID の後半は乱数です。同じ秒に mock と cursor の両方を実行した場合（実運用ではまず起きない）、推定は不定になります。実害は小さいです。

### L-4 古い DB の mock の実行（`runner_kind` が NULL）は cursor と推定される
- agent-b も未解決の5として挙げているとおりです。NULL の行を見つけたら「推定できない → 既定」とするのは安全側です。必要なら、`stdout` に `"mock": true` が入っていることを手がかりに補完できます。

### Info（問題なし・良い点）
- `scheduler_continue_command` は、案件が分かっていれば必ず `--project` を付けます。`status` は要約と同じ案件（省略時は最新）を渡しているので一貫しています。
- `_reopen_if_done` は改訂を起票したときだけ再開し、DONE 以外の状態には触りません。監査に `project_reopened` を残しています。
- `runner_kind="mock"` を記録しても、ほかに `runner_kind` を参照している箇所はありません（`models` と `workers` だけ、grep で確認）。cleanup や evidence への影響はありません。
- `decide` と `status` の表示は `markup=False` を維持しています。

## 変更したファイル
- このレポート `hub-notes/TURN3_WORKER_agent-e_STEP6_REPORT.md` だけです。workdir とスナップショットは編集していません。
- PoC: `/tmp/claude-1000/-home-ubuntu-workspace-ai-company-design/6643a4b8-51f2-4bbd-aaed-69ff6f222639/scratchpad/t3s6/test_poc_reopen.py`（スナップショットで `-p tests.conftest --rootdir=<scratchpad> -c /dev/null` を付けて実行）。
  - 注意: mock の実行は別セッション（並列）で書き込まれるので、状態の確認の前に `db_session.expire_all()` が必要です（PoC の1回目はこれを忘れて、状態の読み違いがありました。結論は再実行で確認済みです）。

## 実施した検証（スナップショット、workdir の `.venv`、`PYTHONPATH=src:.`、`-p no:cacheprovider`、`PYTHONDONTWRITEBYTECODE=1`）
| 実行 | 結果 |
|---|---|
| `pytest tests/test_resume_guidance.py tests/test_president_decisions.py tests/test_budget_wait.py` | 22 passed |
| PoC：完了 → decide → `continue --project` | **cycles=1、started=0、改訂は READY のまま、案件は DONE**（H-1） |
| PoC：続けて `continue`（`--project` なし） | 改訂2件が実行されて DONE。停止理由は `idle_incomplete`、新しいリリース候補なし |
| PoC：`infer_runner` | mock の実行後は `mock` |
| 全体の pytest / ruff / mypy | 実行していません（agent-b が 340 passed / 3 skipped、ruff・mypy の成功を報告） |

## 未解決事項
1. **H-1 の修正（担当: dev、優先）**：`_project_complete` が未完了の `department_work` / `head_brief` を見るようにし、回帰テストに「改訂が実行されたこと」を加える。
2. 改訂後に自問ループ（営業監査など）を再実行するかは、方針の判断が必要です。
3. M-1 の停止理由、L-1 の複数のリリース候補の表示。
4. 古いリリース候補の扱い（agent-b の未解決2）は、H-1 を直すと、より重要になります（改訂前の候補が残るため）。
5. 実際の CLI の端末での操作と、実 Cursor ランナーでの確認はしていません。
6. コミットはしていません。
