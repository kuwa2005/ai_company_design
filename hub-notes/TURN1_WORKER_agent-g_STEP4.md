# Turn 1 worker `agent-g` step 4
ROLE: dev.implement
MODE: write

(report: TURN1_WORKER_agent-g_STEP4_REPORT.md)
# TURN1 STEP4 REPORT — agent-g（ROLE: dev.implement / MODE: write）

## 結果
agent-e の設計(1)「会議の決議 → 部門作業指示（Work Order）の起票」を実装しました。上限・冪等性・テストも入っています。設計(2)（部長 LLM Worker / `head_brief`）には手を付けていません。コミットもしていません。

### 動作の概要
1. `start_goal` で計画を起票し、重役会議を開きます。ここまでは今までと同じです。
2. 会議（`convene_executive_meeting`）の中で、純関数 `derive_work_orders` を呼びます。招集された部のうち、ホワイトリストに入っている部（legal / sales / marketing / operations）だけについて、テンプレートから Work Order を作ります。
3. 議事録に「決定事項：部門別追加タスク」の表と「見送り」の節を追加しました。決定事項の一覧にも1行足しています。
4. `start_goal` で議事録を記録したあと、`issue_work_orders` を呼びます。`kind=department_work` のタスクを、`department_id` / `section_id` を明示して起票します。
   - 監査イベントとして、起票したものは `meeting_work_order_issued`、見送ったものとスキップしたものは `meeting_work_order_deferred` を記録します。
5. Worker の起動はこれまでどおり Queue → Scheduler → Cost Governor 経由だけです。会議から Worker は起動しません。
6. `department_work` が完了したときの扱い：
   - 検証ゲートは通さずに DONE にします。
   - 結果の要約（summary）と未決事項（issues）を `constraints` に残します。
   - **`proposed_tasks` は無視します**。子タスクが連鎖して増える経路は作っていません。
   - そのあと `refresh_dependents` を呼び、このタスクを待っている依存タスクを進めます。
7. 自問ループ（完了前の点検）は、未完了の `department_work` が残っている間は起動しません。

### テンプレート（v1）
| key | 部／課 | role | 優先度 | 依存 |
|---|---|---|---|---|
| sales.proposal | 営業部／営業課 | sales | 55 | 計画の「コア実装」「API 実装」「Web UI 実装」のうち、最初に見つかった1つ |
| sales.onboarding | 営業部／カスタマーサクセス課 | customer_success | 50 | sales.proposal |
| marketing.value | マーケティング部／商品企画課 | product_planner | 75 | なし |
| legal.precheck | 法務部／コンプライアンス課 | compliance_auditor | 80 | なし（設計と並行して動く） |
| operations.premise | 運用保守部／情報システム課 | it_operations | 60 | 計画の設計タスク（最初に見つかった1つ） |

### 上限と冪等性
- 設定は `config/settings.yaml` の `meeting_resolutions` です。既定値は enabled=true、1会議あたり4件、1部あたり2件、コスト上限 0（＝件数だけで制限）、優先度の上限 80、ホワイトリストは上記の4部です。
- 上限を超えたときの切り捨ては決定論的です。部の並び（`DEPARTMENTS`）→ テンプレートの並び、の順に採用し、超えた分は「見送り」として議事録と監査に残します。
- 計画に同じ (部, 課) のタスクが既にあれば、そのテンプレートは起票しません。見送り扱いで理由を残します。
- 依存先の Work Order が見送りになった場合は、その依存だけを外します。宙に浮いた依存は残りません。
- `constraints` に `{"work_order_key", "meeting": "<project>_kickoff"}` を入れています。同じ project に同じ key があれば起票しません。理由は「起票済み（冪等）」です。

## 設計からの変更点（要確認）
- **`department_work` は読み取り専用の kind にしました**。`_READ_ONLY_KINDS` と `infer_dispatch_action` で `code.read` を返すようにしています。
  - 理由：sales / compliance_auditor / product_planner / customer_success の権限プロファイルには `code.edit` がありません。設計どおり `docs/<部>/**` に書き込ませると、ポリシーで拒否されて BLOCKED になります。これを避けるには権限を追加する必要があります。権限の追加は社内ガイドラインで事前の明示的な許可が必要なので、今回は行っていません。
  - そのため、成果物はファイルではなく結果 JSON です（summary と issues を `constraints` に保存）。`allowed_paths` も設定していません。
  - 文書をファイルとして残したい場合の選択肢は2つです。(a) 文書専用の権限（例：`docs.edit`）を新しく作り、対象ロールに付ける。(b) オーケストレーター側で結果 JSON を `data/` 配下の Markdown に書き出す。どちらにするかは判断をお願いします。
- `StartResult.tasks` は計画タスクのままにしました。Work Order から起票したタスクは、新しく追加したフィールド `StartResult.work_order_tasks` に入れています。`tasks` を使っている既存テストや CLI の意味を変えないためです。

## 変更したファイル
- 新規 `src/ai_company/services/department_orders.py`：テンプレート、`derive_work_orders`（純関数）、`validate_work_order`、`issue_work_orders`、`record_department_work_result`
- 新規 `tests/test_department_orders.py`：11件
- `src/ai_company/enums.py`：`TaskKind.DEPARTMENT_WORK` を追加
- `src/ai_company/config.py`：`MeetingResolutionsConfig` を追加し、`SettingsConfig.meeting_resolutions` に設定
- `config/settings.yaml`：`meeting_resolutions` のセクションを追加
- `src/ai_company/services/executive_meeting.py`：`MeetingMinutes.work_orders` / `deferred_orders`、議事録の節、CLI 表示用の要約、監査メタデータ
- `src/ai_company/services/secretary.py`：`start_goal` から起票処理を呼ぶようにし、`StartResult.work_order_tasks` を追加
- `src/ai_company/services/workers.py`：`_finalize_execution` に `department_work` の分岐を追加
- `src/ai_company/services/policy_engine.py`：`department_work` を読み取り専用として扱う
- `src/ai_company/services/closure_loops.py`：未完了の `department_work` がある間は自問ループを起動しない
- `src/ai_company/services/prompt_builder.py`：`department_work` 用の文脈（部/課、文書のみ、proposed_tasks は無視されること）を追加

## 検証（実行した結果）
- `.venv/bin/pytest -q --ignore=tests/live`：**134 passed**（前回 123 件 → 新しく 11 件追加、失敗 0）
  - lint 修正のあとに `tests/test_department_orders.py` だけを再実行し、11 passed でした。
- `.venv/bin/ruff check src tests`：All checks passed!
- `.venv/bin/mypy src`：Success（44ファイル）
- テストの内容
  - 招集された部だけに Work Order が出ること（社内 CLI ツールの依頼では0件）
  - 上限による切り捨てが決定論的なこと（1会議あたり／1部あたり）、優先度の上限、ホワイトリスト、無効化の設定
  - 計画に同じ (部, 課) があるときの抑止と、依存の除去
  - 他部の課・ロールを指定した指示の検証
  - 議事録の表示
  - DB に部/課つきで起票されること、依存関係（WAITING / READY）、再実行しても重複しないこと、監査件数
  - 見送りの監査
  - 読み取り専用の扱い
  - 自問ループが Work Order の完了を待つこと
  - **`run_autonomous --runner mock` が最後まで完了すること**：4件の Work Order がすべて DONE になり、検証ゲートを通らず、最初の自問タスクはすべての Work Order の完了後に作られ、リリース候補ができることを確認しました。

## 未解決の課題・注意点
1. 上の「設計からの変更点」：文書をファイルとして残すかどうか（権限を追加するかどうか）の判断が必要です。
2. Cursor の実行経路では、`parse_structured_result` が `summary` を正規化の段階で落とします。このため、実ランナーでは `work_order_summary` が空になる見込みです（モックでも空です）。`issues` は残ります。直すなら parser の正規化に summary を通す1行の変更で済みますが、範囲外なので手を付けていません。
3. `department_work` がリトライ上限を超えて BLOCKED になると、既存の経路で実装マネージャーへ回ります。設計の未解決事項1のとおりで、まだ対応していません。
4. 実 Cursor ランナーでの確認と、CLI の手動 E2E は実施していません。確認はモックと pytest だけです。
5. 既存 DB の過去のプロジェクトにはさかのぼって起票しません。新しく `start_goal` を実行したときだけ起票されます。
6. `07_DATA_MODEL.md` と `使用説明書.md` への反映（設計の T13）はまだです。
