# Turn 3 worker `agent-c` step 7
ROLE: dev.bugfix
MODE: write

(report: TURN3_WORKER_agent-c_STEP7_REPORT.md)
# TURN3 STEP7 REPORT — agent-c（ROLE: dev.bugfix / MODE: write）

## 結果
agent-e T3-S6 のレビューで指摘された H-1 / M-1 / L-1 を修正し、回帰テストを追加しました。全体テストは 357 passed / 3 skipped、ruff・mypy も通っています。コミットはしていません。

| 指摘 | 修正 |
|---|---|
| **H-1** 再開した案件が、改訂タスクを実行しないまま DONE に戻る | `autonomous._project_complete` に「同じ案件に未完了（DONE / CANCELLED 以外）の `department_work` / `head_brief` が無いこと」を追加（`_open_document_work`）。完了したあとに `decide` して改訂を起票した場合も、改訂が DONE になるまで案件は完了しない |
| **M-1** `--project` なしで1件を完了すると、他の案件が未完了でも「実装完了」で止まる | `_no_project_stop_reason` を追加。ACTIVE の案件が残っていれば `idle_incomplete`、無ければ `all_implementation_done` とする。進捗の文言は「完了 N 件、未完了 M 件」。**あわせて根本原因も直した**（下記） |
| **L-1** `release_candidate_id` が最後の1件だけになる | `AutonomousResult.release_candidate_ids` を追加し、候補を作る5か所をすべて `_record_release()` 経由にした（`release_candidate_id` は従来どおり最後の1件）。`scheduler continue` の画面に「リリース候補: N 件」と全件の ID を表示。`run_autonomous` の監査 `autonomous_run_finished` の metadata に `release_candidate_ids` / `completed_project_ids` を追加 |

**M-1 の根本原因（テストを書いて見つかったもの）**
- 2つの案件を `--project` なしで続けて実行すると、片方だけが完了し、もう片方は ACTIVE のまま止まりました。
- 原因は、ループ先頭の分岐です。1件を完了処理した直後に READY が無いと、そこで停止していました。もう一方の案件の次の自問フェーズは `run_once` の中で起票されるため、その起票の前に止まっていました。
- 修正: ループ先頭で止まるのは「ACTIVE の案件が1件も残っていないとき」だけにしました。残っている場合はスケジューラを回して、次の自問フェーズを起票させます。本当に何もできなくなったかは、従来どおりサイクル後の判定（`started == 0` かつ実行できる作業が無い）で判断します。
- 修正後、2件とも DONE になり、リリース候補が2件できることを確認しました。

## 変更したファイル
| ファイル | 内容 |
|---|---|
| `src/ai_company/services/autonomous.py` | `_open_document_work`、`_active_project_count`、`_record_release`、`_no_project_stop_reason`、`_no_project_stop_progress` を追加。`_project_complete` に条件を追加。`release_candidate_ids` を追加。`--project` なしの停止条件を2か所修正。監査の metadata を追加 |
| `src/ai_company/cli.py` | `scheduler continue` でリリース候補を全件表示（`markup=False`） |
| `tests/test_resume_guidance.py` | `test_decide_after_done_reopens_project_and_rereleases` に「`started_total >= 改訂の件数`」と「改訂タスクが全件 DONE」を追加（H-1 の回帰テスト） |
| `tests/test_completion_waits_for_documents.py`（新規） | 6件（下記） |

新しいテストの内訳:
- 部門作業が READY / WAITING / RUNNING のあいだは未完了、CANCELLED なら完了
- 開いている head_brief があると未完了
- `--project` なしで、完了できない ACTIVE 案件が残っていれば `idle_incomplete`（M-1）
- 全部完了すれば `all_implementation_done`
- 2件を一度に完了すると、両方 DONE でリリース候補2件（L-1 と M-1 の根本原因）
- CLI に「リリース候補: 2 件」が出る

## 検証（workdir、`.venv`）
| 実行 | 結果 |
|---|---|
| `pytest tests/test_completion_waits_for_documents.py tests/test_resume_guidance.py` | 14 passed |
| `pytest`（全体） | **357 passed, 3 skipped**（187秒） |
| `ruff check src tests` | All checks passed |
| `mypy src` | Success（46ファイル） |

## 未解決の課題・注意点
1. 改訂が完了したあと、自問ループ（営業監査など）を再実行するかどうかは、方針が未決のままです。今回の修正では、改訂が DONE になれば案件は完了し、リリース候補を作り直します。
2. 改訂前の古いリリース候補は削除や無効化をせず、残しています（agent-b の未解決2）。
3. `continue_until_gate` は、従来どおり監査 `autonomous_run_finished` を記録しません（記録するのは `run_autonomous` だけ）。continue の結果を監査に残すかは、別途判断が必要です。
4. `_project_complete` の条件が厳しくなりました。そのため、`department_work` が BLOCKED のまま残った案件は完了しません（停止タスクとして案内される経路に乗ります）。これは意図した動作ですが、実 Cursor ランナーでは確認していません。
5. L-2（毎サイクル全案件を評価する）と L-3 / L-4（`infer_runner`）は、今回の指示の対象外なので触っていません。
