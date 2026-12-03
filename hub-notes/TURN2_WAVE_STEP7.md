# Turn 2 wave step 7 (serial)
workers: agent-c, agent-e
schedule: serial(write): agent-c → agent-e

## `agent-c` ROLE `dev.bugfix` MODE `write`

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

## `agent-e` ROLE `docs.write` MODE `write`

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
