# Turn 3 wave step 7 (serial)
workers: agent-c, agent-g
schedule: serial(write): agent-c → agent-g

## `agent-c` ROLE `dev.bugfix` MODE `write`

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

## `agent-g` ROLE `docs.write` MODE `write`

(report: TURN3_WORKER_agent-g_STEP7_REPORT.md)
# TURN3 STEP7 REPORT — agent-g（ROLE: docs.write / MODE: write）

## 結果
T3 の変更を、`使用説明書.md`・`なにができる.md`・`07_DATA_MODEL.md` に反映しました。**コードは変更していません**（編集したのはこの3文書とこのレポートだけ）。コミットもしていません。
記述の内容は、T3 の各 write レポートに加えて、**現在のコード**（定数名、監査イベント名、metadata のキー、CLI の文言）を grep して確かめてから書きました。

### 反映した項目と書いた場所
| T3 の変更 | 使用説明書.md | なにができる.md | 07_DATA_MODEL.md |
|---|---|---|---|
| 招集キーワードの強弱、社内向け／社外向けの目印、英字の単語境界（例外として語頭で照合する4語） | §5.1 を新設（規則と判定例の表。表の3例は `select_attendees` を実行して結果を確認） | §1 に要約を追加 | —（DB に関係しないため） |
| head_brief の `max_wait_cycles`（`>` 判定、0 ＝ すぐ戻す、RUNNING でリセット、BLOCKED 等はすぐ） | §7.9 を新設 | §1 に1行 | §13.3 に `wait_cycles` と判定規則、§13.5 に fallback の reason |
| markup 安全（`markup=False`、escape）と、見えない文字の除去 | §7.10 を新設 | §8.1 を新設 | — |
| `--project` 付きの再開案内、ランナーの推定、`--project` なしの continue での完了処理と複数のリリース候補 | §7.8 を新設 | §6.1 | Execution に `runner_kind`、§13.5 の `autonomous_run_finished` に `release_candidate_ids` / `completed_project_ids` |
| decide のあとの再開（DONE → ACTIVE、改訂が終わるまで完了しない、新しいリリース候補ができ、古い候補は残る） | §7.7 に追記（再開コマンドの例つき） | §6.1 | §13.4（`project_reopened`、`_project_complete` の条件）、§13.5 のイベント表 |
| 監査からの起票の制限（GAP_FIX_ROLES、1回5件まで、risk は high まで、1行化・multi_line・伏せ字化、closure_summary の伏せ字化） | — | §6.2 を新設 | §13.5 に `closure_loop_finished` の metadata（coerced_roles / dropped_proposals / risk_capped）と、起票時の値の表 |
| プロンプトの引用（`> ` の引用ブロック、DATA の注記、ヘッダーが正） | — | §8.1、「できないこと」に限界を1行 | — |

その他の小さな変更:
- `なにができる.md` の「できないこと」に2行を追加しました：招集判断は語の一致によること、引用した本文の「意味」による誘導は完全には防げないこと。
- `使用説明書.md` で §5.1 を挿入したとき、§5 にあった「1サイクルだけ試し撃ちする場合」が一度 §5.1 の下にずれました。元の位置に戻してあります。

## 変更したファイル
- `使用説明書.md`（§5.1、§7.7 への追記、§7.8〜§7.10 を新設）
- `なにができる.md`（§1 の追記、§6.1・§6.2・§8.1 を新設、「できないこと」に2行）
- `07_DATA_MODEL.md`（Execution の `runner_kind`、§13.3・§13.4・§13.5 への追記）
- `hub-notes/TURN3_WORKER_agent-g_STEP7_REPORT.md`（このレポート）

## 検証
| 確認 | 結果 |
|---|---|
| 招集の判定例3件を、現在のコードで実行（`select_attendees`） | 文書の表と一致 |
| 定数と名前の存在を grep で確認：`GAP_FIX_ROLES`、`MAX_PROPOSED_PER_RESULT=5`、`coerced_roles` / `dropped_proposals` / `risk_capped`、`project_reopened`（reason=`president_decision_revisions`、decision_key）、`Execution.runner_kind`、`release_candidate_ids` / `completed_project_ids`、`_STEM_KEYWORDS`、`_DATA_NOTE`、`max_wait_cycles` の既定値 3 | すべてコードに存在 |
| CLI の文言を grep で確認：「案件を再開しました（完了 → 進行中）」「理由=完了 N 件、未完了 M 件」「リリース候補: N 件」 | 存在。文書はこれに合わせた（停止理由の書き方を1か所直した） |
| コードフェンスの対応（```` ``` ```` の数） | 3ファイルとも偶数 |
| `git diff --stat`（3文書） | 268行追加、2行削除 |
| pytest / ruff / mypy | 実行していません（コードは変更していないため） |

## 未解決の課題
1. `使用説明書.md` §7.6 の再開コマンドの例は `--runner cursor` のままです。現在の案内は直近のランナーを推定して表示するので、例として誤りではありませんが、§7.8 を参照するよう一言添えてもよいです。
2. 古いリリース候補に無効の印が付かない点、`--project` が端末で2行に折り返される点は、文書に注意として書きました。仕組みとしては未解決です。
3. `07_DATA_MODEL.md` には、組織の招集キーワード（`org.py` の `keywords` / `weak_keywords` / 目印）を載せていません。DB に関係しないためです。仕様の正本はコード（`org.py`）です。
4. `03_SECRETARY_AGENT.md` や `OPERATING_FLOW.md` などの設計書シリーズは、今回の指示の範囲外なので更新していません。
5. 文書の記述が実際の端末表示と一致するかは、CLI を手で動かして確認していません（コードの文言の grep と、関数の実行による確認だけです）。
