# Turn 1 worker `agent-f` step 7
ROLE: docs.write
MODE: write

(report: TURN1_WORKER_agent-f_STEP7_REPORT.md)
# TURN1 / STEP7 レポート — agent-f（ROLE: docs.write / MODE: write）

## 結果
組織（部・課）、重役会議、部門作業指示（Work Order）、新しい CLI（`org` / `meeting` / `task list --dept` / `start --no-meeting` / `--all-departments`）を、指定の4文書に反映しました。
未決事項3点（`max_runs: 40` を超えること、部門成果物をファイルとして残す権限、部長の LLM 化）も記載しました。
コードは変更していません。コミットもしていません。

内容は、文書の想像ではなく実装（`org.py`、`executive_meeting.py`、`department_orders.py`、`secretary.py`、`tasks.py`、`workers.py`、`cursor_runner.py`、`config.py`、`settings.yaml`、alembic 0002）を読んで書いています。

## 変更したファイル
| ファイル | 変更内容 |
|---|---|
| `README.md`（+41/-1） | コンセプト図に「Executive Meeting」を追加。新しい節「組織モデル（部・課・重役会議）」を追加：7部の表（id・部長ロール・課・招集条件）、Work Order と議事録の保存先、新しい CLI の例、未決事項3点 |
| `概要.md`（+19） | 構成図に重役会議を追加。新しい節「会社としての組織（部・課・重役会議）」を追加：流れ、部と課、会議、Work Order、見える化、変わらないこと（Worker を直接起動しない・エスカレーションはロール経由）、`--no-meeting`。未決事項は README を参照する形にしました |
| `07_DATA_MODEL.md`（+84） | Task に `department_id` / `section_id` を追加。新しい節「13. 組織（部・課）と重役会議」を追加：列の定義、索引、移行（起動時の自動移行と alembic 0002）、部と課の id の一覧、`kind=department_work` の表し方（`constraints` JSON のキー、冪等性、読み取り専用、proposed_tasks の無視、closure の待ち合わせ）、`meeting_resolutions` の設定、議事録ファイル、監査イベント3種（`executive_meeting_held` / `meeting_work_order_issued` / `meeting_work_order_deferred`）、データモデル上の未決事項 |
| `03_SECRETARY_AGENT.md`（+64） | 責務に「重役会議の招集」を、できないことに「会議を理由にした Worker の直接起動」を追加。新しい節「8. 重役会議」を追加：処理の流れ（関数名つき）、招集の規則、議事録の項目、Work Order のテンプレート5件の表、上限、status での部/課の表示、未決事項3点 |

## 検証（実施したもの）
文書だけの変更なので、pytest と ruff は実行していません。代わりに、文書の記述が実際の動作と合っているかを CLI で確かめました（スクラッチ領域、`.venv/bin/ai-company`）。

- `ai-company org`：7部の組織図が表示されました（文書の表と一致）。
- `ai-company meeting "顧客向け勤怠Webサービスを販売したい"`：議事録がプレビューされ、cwd に `.ai_company` は作られませんでした（DB には書かない、という記述どおり）。営業部・マーケティング部・法務部が招集され、Work Order は `sales.proposal` / `sales.onboarding` / `marketing.value` / `legal.precheck` の4件（1会議あたり4件の上限どおり）。
- `ai-company start …`（会議あり）：`.ai_company/meetings/<project_id>_kickoff.md` が作られました。`task list --dept 法務部` で「法務事前点検」が1件出ました。`status` に「部門別の状況（部／課）」が7行出ました。
- `ai-company start … --no-meeting`：タスク7件。`department_work` は0件、議事録ファイルなし。部/課は推定で入りました（開発部の3課）。
- `--mode ask` は `config/cursor_runner.yaml` の `read_only_mode: ask` と `cursor_runner.py` で確認しました。

## 未決事項・気づいた点
1. **文書に書いた未決事項3点はどれも未決のまま**です（max_runs の扱い、部門成果物をファイル化する権限、部長の LLM 化）。どれも社長かリーダーの判断が必要です。
2. **CLI の出力をパイプで途中で切ると、`start` の結果がロールバックされる**：`ai-company start … | head -4` と実行すると、「作成したタスク: 7」と表示されたのに DB は空でした。パイプが閉じて書き込みで例外になり、`session_scope` がロールバックしたと見ています（推測。原因はコードで確かめていません）。一方で `audit.jsonl` には `staffing_requested` が残っていて、DB と食い違います。会議機能とは関係ない既存の動きと思われますが、記録しておきます。
3. （確認済み・問題なし）`meeting` のプレビューで「担当: 設計課: 」の後ろが空に見えたのは、端末の折り返しのためでした。保存された議事録には「Goal分解とスコープ定義、アーキテクチャ／境界整理、データモデル設計」が入っています。
4. `07_DATA_MODEL.md` の秒単位の `created_at` の注記は、agent-c の STEP7 の見立て（仮説）に基づいています。
5. 文書の中で、関連する `なにができる.md`、`使用説明書.md`、`09_CLI_AND_USER_EXPERIENCE.md` は今回の指示の対象外なので、更新していません。新しい CLI を載せるなら、次はここです。
