# Turn 2 worker `agent-c` step 7
ROLE: dev.bugfix
MODE: write

(report: TURN2_WORKER_agent-c_STEP7_REPORT.md)
# TURN2 STEP7 REPORT — agent-c（ROLE: dev.bugfix / MODE: write）

## 結果
指示された4件をすべて修正し、テストを追加しました。全体テストは 285 passed / 3 skipped です。コミットはしていません。

| # | 問題 | 原因 | 修正 |
|---|---|---|---|
| 1 | `status` を単独で実行すると、予算待ちでも「人の操作は不要」と案内される | `human_next_actions` は、`stopped_reason="budget_wait"` が渡されたときだけ予算待ちの案内を出していた。単独の `status` は理由を渡さない | `secretary.human_next_actions`：理由が無く、READY か予算待ちのタスクがあり、承認待ち・停止が無く、`budget_window_wait(session)` が None でないときは、`budget_wait` と判定する。理由の文言は「予算待ち（時間枠の上限）です。…」とし、自動実行が止まったときとは違う言い回しにした |
| 2 | `start` 画面の「部門別の状況」に部門作業（Work Order）が出ない | `StartResult.summary` を `apply_plan` の中で作っていた。部門作業と部長所見はその後に起票されるため、要約に含まれなかった | `start_goal` の最後で `flush` し、`human_summary` を作り直す。CLI `start` に「部門作業指示: n」と一覧を追加 |
| 3 | head_brief が全員スキップされても、`start` 画面に何も出ない | `issue_head_briefs` の `skipped` が `StartResult` に渡っていなかった | `StartResult.head_brief_skipped`（部 id → 理由）を追加。CLI に「部長所見を見送り: n部」と部ごとの理由を表示。**全員がスキップされたときは**「config/permissions.yaml に部長ロールのプロファイルが無い可能性があります（追加は要承認）」と案内する（プロファイルは追加していない） |
| 4 | モックの department_work が summary を返さない | `run_mock_worker` に department_work の分岐が無く、コーディング用の結果を返していた | `mock_department_work_summary(task)` を追加。`[mock] <部／課>「<タイトル>」の成果物（key=<work_order_key>）: …` という決まった文言で、時刻や乱数を含まない。department_work の分岐で `summary` / `issues: []` を返す |

## 変更したファイル
| ファイル | 内容 |
|---|---|
| `src/ai_company/services/secretary.py` | `StartResult.head_brief_skipped`、`start_goal` の最後で summary を作り直す、`human_next_actions` で予算待ちを判定 |
| `src/ai_company/services/workers.py` | `mock_department_work_summary()` と、モックの department_work の分岐 |
| `src/ai_company/cli.py` | `start`：部長所見の見送り（全員の場合はヒント付き）、部門作業指示の一覧 |
| `tests/test_start_status_fixes.py`（新規） | 9件（下表） |

テストの内訳:
- (1) 上限に達していると単独の案内に「予算待ち」が出て「人の操作は不要」が出ない／上限未満なら従来どおり
- (2) `start_goal` の要約に営業部と法務部の部門別の行がある／CLI に「部門作業指示: 4」
- (3) 全員スキップ時の CLI 表示とヒント／`StartResult.head_brief_skipped`／一部だけスキップのときはヒントを出さない／既定オフなら部長所見の行は一切出ない
- (4) モックの要約が決定論的で、DB に保存され、自問監査（sales_audit）のプロンプトにそのまま入る

## 検証（workdir、`.venv`）
| 実行 | 結果 |
|---|---|
| `pytest tests/test_start_status_fixes.py` | 9 passed |
| `pytest`（全体） | **285 passed, 3 skipped**（120秒） |
| `ruff check src tests` | All checks passed |
| `mypy src` | Success（46ファイル） |

## 未解決の課題・注意点
1. (1) の判定は**プロジェクトをまたいだ**時間枠で行っています（`budget_window_wait` が全体の SPEND を数えるため）。agent-e が指摘した L-4（複数案件）と同じ前提です。また、予算待ちの判定は READY / DEFERRED_BUDGET があるときだけで、実行中しかない場合は判定しません。
2. (1) は `human_summary`（上半分の要約）の文言は変えていません。変えたのは「いまやること」の案内だけです。
3. (2) により、`start_goal` は `human_summary` を2回計算します（apply_plan の中と最後）。性能への影響は小さいと見て、apply_plan 側はそのまま残しました。
4. (3) は表示だけです。部長のプロファイルを `permissions.yaml` に追加すること（権限の追加なので承認が必要）は、していません。
5. 実際の CLI を手で操作しての確認はしていません（CliRunner だけ）。実 Cursor ランナーでの確認もしていません。
