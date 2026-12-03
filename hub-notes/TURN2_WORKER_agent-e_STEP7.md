# Turn 2 worker `agent-e` step 7
ROLE: docs.write
MODE: write

(report: TURN2_WORKER_agent-e_STEP7_REPORT.md)
# TURN2 STEP7 REPORT — agent-e（ROLE: docs.write / MODE: write）

agent-b の STEP6 の文書指摘のうち、優先度の高い誤り6件（R-1, R-2, G-1, S-1, S-2, D-3）と、欠落3件（D-1, D-2, D-4）を修正しました。あわせて、`decide` の回答の反映（`src/ai_company/services/decisions.py`）を文書に追加しました。**コードは変更していません。コミットもしていません。**

## 結果

### 誤りの修正（優先）
| # | 文書 | 修正内容 |
|---|---|---|
| R-1 | README.md 未決1 | 「最大サイクル到達で止まる」→「予算待ち（時間枠の上限、`stopped_reason=budget_wait`）で停止し、再開見込み時刻と `scheduler continue` を案内する」。未決として残るのは上限の方針だけ、と書き直した |
| R-2 | README.md 未決3 | 「部長が判断する仕組みはまだない」→ `executive_meeting.head_llm` として実装済み（既定オフ）。残る未決（権限プロファイルの同梱、実 Cursor での品質、招集の判断と発言は決め打ち）を列挙した |
| G-1 | 概要.md 未決のまとめ | 予算待ちで停止すること、部長の LLM 化は実装済み（既定オフ）であることを反映した |
| S-1 | 03_SECRETARY_AGENT.md §8.6-1 | `max_runs: 40` に達したとき、予算待ち（`budget_wait`）で停止して再開時刻を案内する、と明記した |
| S-2 | 03_SECRETARY_AGENT.md §8.6-3 | head_llm が実装済みであることを書き、決め打ちのまま残る「招集の判断」だけを未決にした |
| D-3 | 07_DATA_MODEL.md §13.2 | `work_order_summary` / `work_order_issues` を**伏せ字化してから保存**すること、部長所見と回答による改訂の objective の末尾に `DOC_RULE` が付くこと（文言も記載）を反映した |

### 欠落の補完
| # | 文書 | 内容 |
|---|---|---|
| D-1 | 07 §13.3（新設） | `kind=head_brief`：role・部/課（部長直轄）・priority 98・起票時／適用後／フォールバック時の constraints の key、検証とフォールバックの規則、プロファイルが無い場合のスキップ |
| D-2 | 07 §13.5 の監査イベントの表 | `head_brief_requested/skipped/applied/fallback`、`meeting_question_resolved`、`president_decision_applied` と各 metadata。`autonomous_run_finished.budget_wait_reason` と `scheduler_continue_finished.budget_wait{reason, resume_at}` |
| D-4 | 07 §13.5 | 議事録ファイル `<project_id>_kickoff_heads.md`（head_llm が有効なときだけ） |

### decide の回答の反映（decisions.py）を文書化
- **README.md**：CLI の一覧に `decide` を追加した。回答の反映（プロンプトの「President Decisions」欄、完了済みの部門作業の改訂、上限、`inject_decisions`、監査イベント、番号は振り直さない）を説明した。「部長所見（任意機能・既定オフ）」の節も追加した（R-3、R-5 も実質的に対応）。
- **03_SECRETARY_AGENT.md**：
  - §8 の流れ図に、head_brief の保留と適用、`decide` → 反映の流れを追加した（S-3）。
  - §8.2 に、確認事項 → `status #n` → `decide` → `meeting_question_resolved` を追加した（S-4）。
  - 議題の記述を「引用ブロック」から「フェンス付きコードブロック＋伏せ字化」に直した（S-5。誤りに近いので一緒に修正）。
  - **新しく §8.5「社長の回答（decide）の反映」を追加**した。未決事項は §8.6 に繰り下げた。
- **07_DATA_MODEL.md**：新しく §13.4「社長の回答（decide）」を追加した（監査 metadata の `question_key` は `q:<SHA-1 の先頭12桁>`、`department_id` は推定、古い行は読み出し時に補完）。改訂タスクの constraints（`work_order_key=<元のkey>.rev:<回答key>`、`decision_key`、`revises`）も載せた。「未決事項」は §13.6 に繰り下げた。
- **概要.md**：「社長の回答」と「部長所見」の項目を追加した（G-2 も対応）。
- **使用説明書.md**：
  - §5 の早見表に `decide` と `task list [--status] [--dept]` を追加した（U-1）。
  - §6 に「予算待ち」と「会議の確認事項 #n」の行を追加した（U-2）。
  - §7.6「予算待ちで止まった」と §7.7「社長への確認事項に答える（decide）」を新設した（U-3）。
  - §8 の settings.yaml の説明に、`meeting_resolutions` と `head_llm`（プロファイルが必要なこと）を追加した（U-4）。

## 変更したファイル
- `README.md`
- `概要.md`
- `03_SECRETARY_AGENT.md`
- `07_DATA_MODEL.md`
- `使用説明書.md`
- `hub-notes/TURN2_WORKER_agent-e_STEP7_REPORT.md`（このレポート）

※ コード（`src/`・`config/`・`tests/`）は変更していません。git status に出ているコードの差分は、ほかのステップの作業分です。

## 実施した検証と結果
- 文書の記述を、実装と1つずつ照合しました：
  - `decisions.py`（key の生成、件数と長さの上限、反映の条件、監査イベント名と metadata）
  - `secretary.start_goal`（会議 → 起票の順序と head_brief の保留）
  - `secretary.resolve_meeting_question`（`question_key` / `department_id` の記録）
  - `head_briefs.py`（priority 98、constraints の key、各イベントの metadata、`_kickoff_heads.md`）
  - `department_orders.record_department_work_result`（伏せ字化）、`DOC_RULE` の文言
  - `config/settings.yaml` の `inject_decisions` / `max_decision_revisions_per_project` / `head_llm`
  - `policy_engine` のスキップ理由 `unknown_or_empty_role_profile:<role>`
- `ai-company decide --help` と `ai-company task list --help` を実行し、文書に書いた引数とオプション（`<number> <answer> [--project]`、`--status`、`--dept`）が実在することを確認しました。
- 修正対象の古い記述（「最大サイクル到達」「仕組みはまだありません」「引用ブロックでエスケープ」「決め打ちです。LLM…」）が、5文書に残っていないことを grep で確認しました。
- 03 と 07 の節番号の並びが連続していることと、文書内の参照（§8.5 / §13.3 / §13.4）が正しいことを確認しました。
- pytest などは実行していません（文書だけの変更のため）。

## 未解決事項
1. **今回対応していない指摘**：
   - 欠落：R-4 は1文だけ追記しました。N-1〜N-6（なにができる.md）は未対応です。
   - 軽微：G-3、U-5、U-6、S-6、D-5 は未対応です。なにができる.md は今回まったく触っていません。
2. 部長の権限プロファイルを既定で同梱するかが未決のため、有効化の手順（プロファイルの例）は文書に書いていません。「プロファイルが必要」と書くにとどめました。
3. `decide` の key が質問文のハッシュである点（文言が変わると別の確認事項になる）、および取り消しができない点は、制約として文書に明記しました。改善は dev 側の課題です。
4. agent-b が範囲外として挙げた2点（`start` の画面の部門別表示、部長がスキップされたことが `start` の画面に出ない）は、コードの問題なので未対応です。
5. 対象外の文書（OPERATING_FLOW.md、02、09 など）は確認していません。
