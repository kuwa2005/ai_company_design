# Turn 4 worker `agent-f` step 1
ROLE: docs.write
MODE: write

(report: TURN4_WORKER_agent-f_STEP1_REPORT.md)
# TURN4 / STEP1 レポート — agent-f（ROLE: docs.write / MODE: write）

## 結果
`03_SECRETARY_AGENT.md` と `OPERATING_FLOW.md` を、現行の実装（重役会議 → Work Order → 部長所見 → decide → 再開）に合わせて更新しました。
コードは変更していません。コミットもしていません。
記述は、コード（`org.py`、`head_briefs.py`、`decisions.py`、`cli.py` の decide、`secretary.py` の再開案内、`autonomous.py`）を読み、mock の E2E を実際に動かして確かめています。

### 03_SECRETARY_AGENT.md
- §8 の処理の流れに、「decide で完了済みの案件を ACTIVE に戻す（`project_reopened`）」と「scheduler continue で再開し、リリース候補を作り直す」を追加しました。OPERATING_FLOW.md へのリンクも追加しました。
- §8.1 招集の規則：強いキーワードと弱いキーワード、社内向けの目印（社内／社員向け／自社用／部内／internal など）、社外向けの目印が優先されること（社外／他社／顧客向け／お客様／取引先／外部に など）、英字は単語単位で照合すること、欠席理由の書き分け、を書きました。以前の「販売・顧客・サービスで営業部を招集」という記述は不正確になっていたので直しました。
- §8.3.1（新規）部長所見（head_brief）：既定オフ。テンプレートを保留すること、秘書による検証とフォールバック、`_kickoff_heads.md` への追記、確認事項が status に加わること、**待機フォールバック**（`max_wait_cycles`：既定3回の配車の機会。BLOCKED / FAILED / 予算待ちはすぐ戻す）、部長の権限プロファイルが既定の permissions.yaml に無いこと。
- §8.5：完了済みの案件に回答したときに再オープンすること、画面の案内（再開コマンドには直近の runner と `--project` が入る）を追加しました。
- §8.5.1（新規）再開：予算待ち／decide による再オープン／停止タスク、それぞれの案内と再開後の動作を表にしました。`--project` を付けなくても完了処理が行われることも書きました。

### OPERATING_FLOW.md
- 新しい節「全体の流れ（社長 → 秘書 → 重役会議 → 部/課 → 再開）」を1枚の図にしました。
- コマンドの一覧に `meeting`、`start --autonomous / --no-meeting / --all-departments`、`scheduler continue --runner`、`decide`、`org`、`task list --dept` を追加しました。表にも meeting と decide の行を追加し、status の表示内容を更新しました。
- 新しい節「止まったときと再開」：予算待ち／会議の確認事項／完了後の decide／BLOCKED、それぞれについて表示と人がすることをまとめました。
- 「完了の意味」に、部長所見と部門作業が終わってから自問ループに入ること、回答で改訂が出たら候補を作り直すことを追加しました。

## 変更したファイル
- `03_SECRETARY_AGENT.md`
- `OPERATING_FLOW.md`

## 検証（スクラッチ領域で mock を使った CLI の E2E）
| 手順 | 結果（文書の記述と一致するか） |
|---|---|
| `start "顧客向けの勤怠管理Webサービスを作って販売したい" --autonomous --runner mock`（既定の設定） | `停止理由=予算待ち（時間枠の上限）`、開始数 40。再開できる見込み時刻と `scheduler continue --runner mock --project <id>` が案内された ✔ |
| `status` | `人間の判断が必要: 2（停止・予算待ち 0 / 会議の確認事項 2）`、`会議の確認事項 #1/#2` ✔ |
| `decide 2 "…"`（法務、実行前） | 「反映先: プロンプト、改訂タスク …」と表示された（法務の部門作業がすでに DONE だったため） ✔ |
| 設定のコピー（`AI_COMPANY_CONFIG_DIR`、max_runs 400）で `scheduler continue` | `停止理由=実装すべて完了`、リリース候補 1件。status は「完了／リリース可」 ✔ |
| 完了後に `decide 1 "…"`（営業） | 改訂タスク2件と「案件を再開しました（完了 → 進行中）」、再開コマンドが表示された ✔ |
| もう一度 `scheduler continue` | リリース候補 1件（作り直された） ✔ |

リポジトリの `config/` は変更していません（上限を上げた設定はスクラッチ領域にコピーしました）。文書だけの変更なので、pytest と ruff は実行していません。

## 未解決の課題・気づいた点
1. 営業部への回答1件で、改訂タスクが**2件**起票されました（`sales.proposal` と `sales.onboarding` が両方 DONE だったため）。これは TURN2 のレポートで書いた既知の動作（1つの確認事項 × 元のタスクごとに改訂）です。文書の §8.5 は「部門作業があればその改訂を起票」としており、件数の記述は「1件」のままです。→ このステップの中で §8.5 を「完了済みの部門作業1件につき1件（営業部のように部門作業が2件 DONE なら改訂も2件）」に**修正済み**です。
2. 既定の `max_runs: 40` では、SaaS の依頼が1回で完了しません（今回も 40/40 で予算待ち）。社長の判断待ちのままです。
3. `使用説明書.md`、`README.md`、`09_CLI_AND_USER_EXPERIENCE.md` は今回の指示の対象外なので、更新していません（decide、再開、強い／弱いキーワードの記述は、そちらにも反映が必要な可能性があります）。
4. 実 Cursor ランナーでの確認はしていません。
