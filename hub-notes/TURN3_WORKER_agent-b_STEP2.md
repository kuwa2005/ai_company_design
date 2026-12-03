# Turn 3 worker `agent-b` step 2
ROLE: dev.bugfix
MODE: write

(report: TURN3_WORKER_agent-b_STEP2_REPORT.md)
# TURN3 agent-b STEP2 レポート（ROLE: dev.bugfix / MODE: write）

## 結果
agent-a T3-S1 の残課題3「head_brief が READY のまま残ると、自問ループが待ち続ける」を修正しました。コミットはしていません。

- **原因**：`closure_loops.maybe_spawn_closure_loop` は、`open_head_briefs`（DONE / CANCELLED 以外の所見）が1件でも残っていると自問ループを起票しません。一方、`settle_stalled_head_briefs` が閉じるのは BLOCKED / FAILED / DEFERRED_BUDGET だけでした。そのため、Scheduler に起動してもらえない所見（Policy の拒否、Cost の DENY、ロールの枠など）は READY のまま残り、**自問ループもリリースも永久に止まる**状態でした。
- **修正**：`settle_stalled_head_briefs` は、実装が完了して自問ループに入る直前のチェックで、Scheduler の1サイクルにつき1回呼ばれます。ここで次のように扱います。
  - BLOCKED / FAILED / DEFERRED_BUDGET → 従来どおり、すぐにテンプレートへフォールバックして CANCELLED にする（指示にあった「DEFER」はここに含まれます）。
  - **READY / WAITING / BACKLOG → `constraints.wait_cycles` を1つ増やす。`head_llm.max_wait_cycles`（既定 3）に達したら、テンプレートへフォールバックして CANCELLED にする**（監査の reason は `stalled_waiting:READY:<n>cycles`）。
  - RUNNING → 数えない（Worker が担当中のため。lease やゾンビの回収は既存の cleanup の担当）。
- 数え始めるのは「実装が完了した後」からです。実装中に部長所見が並行して走っている間は数えないので、正常に動いている部長を早まって打ち切ることはありません。
- `max_wait_cycles: 0` にすると、自問ループ直前に未着手の所見があれば、すぐにフォールバックします。

## 変更したファイル
- `src/ai_company/services/head_briefs.py`：`_WAITING` を追加し、`settle_stalled_head_briefs` に待機サイクルの計数とフォールバックを追加
- `src/ai_company/config.py`：`HeadLLMConfig.max_wait_cycles: int = 3`（0 以上）
- `config/settings.yaml`：`executive_meeting.head_llm.max_wait_cycles: 3`（コメント付き）
- 新規 `tests/test_head_brief_wait.py`（5件）
  - READY の所見は1回目・2回目は待ち（`wait_cycles` が 1、2 と増える）、3回目でフォールバックしてテンプレートの Work Order を起票する。その部門作業が DONE になれば、自問ループが起票される
  - RUNNING の所見は数えない
  - `max_wait_cycles=0` ならすぐにフォールバックする
  - 実装中（自問ループのゲートの手前）は数えない
  - **E2E**：部長所見を起票した後に部長のプロファイルを外し、Policy に拒否され続ける状態を作る → `run_autonomous`（mock）がリリース候補まで完走し、所見はすべて CANCELLED、部門作業はすべて DONE

## 検証（実施したもの）
- `pytest tests/test_head_brief_wait.py` → 5 passed
- **修正が効いていることの確認**：E2E テストのしきい値を `max_wait_cycles=10000`（＝事実上フォールバックしない）にして実行すると、`release_candidate_id is None` で**失敗**しました（修正前の症状）。確認後、元の値（2）に戻しています。
- `pytest -q`（全体）→ **293 passed, 3 skipped**
- `ruff check src tests` → All checks passed
- `mypy src` → Success（46ファイル）
- 実際の Cursor ランナーと CLI の手動 E2E は実施していません（mock の自動実行の E2E はテストで確認しています）。

## 未解決の課題
1. 待機を数える単位は「自問ループのゲートを確認した回数」（＝実装完了後の Scheduler のサイクル数）で、実時間ではありません。実際の Cursor ではサイクルの間隔が長いので、既定の 3 で十分と見ていますが、運用で見直す余地があります。
2. 実装が完了する前から所見が永久に READY のままでも、実装中は何も知らせません（数え始めるのは実装完了後）。必要なら status に「部長所見が未着手のまま N 件」を出すとよいです。
3. 部長のプロファイルが無いために所見が起票されない件（head_llm を有効にしてもスキップされる件）は、社長の判断待ちのまま（T3-S1 の判断待ち 1）で、今回の範囲外です。
4. 文書（使用説明書の §8、07 の head_brief の節）への `max_wait_cycles` の追記は未着手です。
5. コミットはしていません。
