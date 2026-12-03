# Turn 3 worker `agent-g` step 7
ROLE: docs.write
MODE: write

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
