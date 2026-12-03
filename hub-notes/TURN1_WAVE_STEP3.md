# Turn 1 wave step 3 (mixed)
workers: agent-e, agent-f
schedule: serial(write): agent-f | parallel(read): agent-e

## `agent-e` ROLE `design.architecture` MODE `read`

(report: TURN1_WORKER_agent-e_STEP3_REPORT.md)
# TURN1 STEP3 REPORT — agent-e（ROLE: design.architecture / MODE: read）

対象スナップショット: `/tmp/herdr-turns-snapshots/118456923149/T1-S3`（agent-b の未コミット変更 `org.py` / `executive_meeting.py` / `0002_task_org_units.py` を含む）
**今回はファイルの編集をしていません**（書いたのはこのレポートだけです）。

---

## 0. 前提として確認した現状（コードで確認済み）

| 事実 | 根拠 |
|---|---|
| 会議は純関数 `convene_executive_meeting(plan)`。決議は文字列の `decisions` だけで、タスクは起票しない | `services/executive_meeting.py:185-275` |
| `start_goal` は **計画を起票してから** 会議を開く（`apply_plan` → `convene` → `record`） | `services/secretary.py:485-504` |
| `create_task(..., department_id=, section_id=)` で部/課を明示できる。省略時だけ推定する | `services/tasks.py:66-95` |
| 結果 JSON から子タスクを起票する前例は自問ループ（`apply_closure_result`） | `services/closure_loops.py:398-471` |
| `_finalize_execution` は、検証・判定・自問・実装のいずれにも当たらない kind を **そのまま DONE** にする | `services/workers.py:133-` 末尾 |
| 実装系 kind（implementation/repair/replan）は検証ゲート（レビュー＋判定）に入る | `services/validation.py:36`, `workers.py:220-` |
| 自問ループは「implementation がすべて DONE」かつ「開いている自問タスクが無い」ときに起動する | `closure_loops.py:240-340` |
| 部長ロール（qa/sales/marketing/legal/operations_director）は `reports_to` の経路に入っていない。プロンプト・権限プロファイル・role_capacity は未定義 | `roles.py:56-92`, `prompts/`, `config/settings.yaml` |
| 書き込み可否は `role_allows_writes`。`_READ_ONLY_KINDS` に入る kind は書き込みが禁止される | `services/policy_engine.py:41,224` |
| Cursor 実行時は kind ごとに `parse_kind` を選んで JSON を厳格にパースする | `workers.py:684-700`, `result_parser.py:270-279` |
| モックランナーは kind で分岐した固定 JSON を返す（決定論的） | `workers.py:441-590` |

---

## 1. 設計 (1)：会議の決議から、招集した部の追加タスクを起票する仕組み

### 1.1 方針
- 会議に「決議 → **部門作業指示（Work Order）**」を追加する。Work Order は純データで、議事録に載せる。起票は別の関数が行う。今と同じく「計画するだけ」と「起票する」を分ける。
- 起票先の部/課は **`department_id` / `section_id` を明示** する。推定には頼らない。
- 新しい kind として **`department_work`** を追加する。
  - 実装系 kind ではないので、コードの検証ゲート（レビュー＋判定）には**入らない**。提案資料にコードレビューは合わないためです。品質は、後で動く自問ループ（`sales_audit` / `compliance_audit` / `product_fit` / `it_ops_audit`）が成果物を点検して担保する。
  - `_finalize_execution` の末尾は DONE になるので、ワーカー側の変更はほぼ不要です。
- Worker の起動は今までどおり Queue → Scheduler → Cost Governor 経由だけ。会議は Worker を起動しない。

### 1.2 モジュール境界
| モジュール | 役割 | 種別 |
|---|---|---|
| `services/department_orders.py`（新規） | 部ごとの指示テンプレート（`ORDER_TEMPLATES`）、`derive_work_orders(minutes, plan, cfg)`（純関数）、`validate_work_order()`（(2) と共用）、`issue_work_orders(session, ...)`（DB 書き込み） | 新規 |
| `services/executive_meeting.py` | `MeetingMinutes` に `work_orders` と `deferred_orders`（上限で見送った分）を追加。議事録に「決定事項：部門別追加タスク」の節を足す | 変更 |
| `services/secretary.py` | `start_goal`：会議のあとで `derive` → `issue` を呼ぶ。計画タスクの `title→id` は `StartResult.tasks` から作る | 変更 |
| `enums.py` | `TaskKind.DEPARTMENT_WORK = "department_work"` | 変更 |
| `config.py` / `config/settings.yaml` | `meeting_resolutions` セクション（後述） | 変更 |
| `closure_loops.py` | 自問ループの起動条件に「開いている `department_work` が無い」を追加する（監査が成果物を見られるように） | 変更 |
| `prompt_builder.py` | `department_work` 用の文脈（会議の要約・依頼文・依存する計画タスク）を追加 | 変更 |
| `org.py` | 変更なし（テンプレートは部/課の定義を参照するだけ） | — |

### 1.3 テンプレート（v1、決定論的）
**招集された部**だけが対象です。開発部・品質保証部・秘書室は計画と検証ゲートでカバー済みなので対象外にする。

| key | 部／課 | role | title（例） | 優先度 | 依存 |
|---|---|---|---|---|---|
| `legal.precheck` | 法務部／コンプライアンス課 | compliance_auditor | 法務事前点検（個人情報・労働法制・監査ログ） | 80 | なし（設計と並行して動かす） |
| `sales.proposal` | 営業部／営業課 | sales | 提案資料・デモ手順・価格メモ（案） | 55 | 計画の中核実装タスク（存在すれば。無ければなし） |
| `sales.onboarding` | 営業部／カスタマーサクセス課 | customer_success | 導入・問い合わせ動線メモ | 50 | `sales.proposal` |
| `marketing.value` | マーケティング部／商品企画課 | product_planner | 価値仮説・優先機能・非目標 | 75 | なし |
| `operations.premise` | 運用保守部／情報システム課 | it_operations | 運用前提・権限・初期データ方針 | 60 | 設計タスク |

- 成果物は文書だけです。`allowed_paths = ["docs/<department_id>/**"]` に制限し、コードは触らせない。
- **重複の回避**：計画の割り当てに同じ (department_id, section_id) が既にあれば、そのテンプレートは起票しない。
- **冪等性**：`constraints` に `{"work_order_key": key, "meeting": "<project>_kickoff"}` を入れる。同じ project で同じ key が既にあれば起票しない（会議をやり直しても二重にならない）。
- 監査イベント：`meeting_work_order_issued`（key・部/課・role）と `meeting_work_order_deferred`（見送り理由）。

### 1.4 上限（暴走防止）
`config/settings.yaml` の案:
```yaml
meeting_resolutions:
  enabled: true                # (1) は既定オン。テンプレートだけで決定論的に動く
  max_orders_per_meeting: 4
  max_orders_per_department: 2
  max_estimated_cost_per_meeting_usd: 0.0   # 0 = 件数上限のみ（定額サブスク運用）
  priority_ceiling: 80         # 計画の中核タスク（〜85）を追い越さない
  departments: [legal, sales, marketing, operations]   # 起票を許す部（ホワイトリスト）
```
- 上限を超えたときの切り捨ては決定論的にする。並び順は「部の並び（`DEPARTMENTS`）→ テンプレートの並び」で、超えた分は議事録の「見送り（上限）」に載せる。社長は `--all-departments` などで再招集できる。
- Work Order から起票したタスクは、**結果から子タスクを起票しない**（`proposed_tasks` を無視する）。連鎖で増える経路を作らないため。残件の再発見は自問ループの役目のままにする。
- 実行時の並列数は、既存の `role_capacity`（sales 1 / compliance_auditor 1 など）と Cost Governor の `evaluate` がそのまま効く。ここでの上限は「**起票の上限**」で、実行予算とは別物です。
- 停止時の扱い：リトライ上限を超えて BLOCKED になると、既存の `recover_orphaned_blocked_to_manager` で実装マネージャーへ回る。文書タスクの持ち主としては不自然なので、未解決課題に挙げる。

---

## 2. 設計 (2)：部長を短命の LLM Worker として呼ぶ任意機能（既定オフ）

### 2.1 方針
- 部長の判断は、新しい kind **`head_brief`**（部長所見）のタスクとして起票する。`role_required = 部長ロール`、`department_id = その部`、`section_id = None`（部長直轄）。
- 実行は他のタスクと同じく **Queue → Scheduler（lease・role_capacity）→ Cost Governor（evaluate/reserve）→ hire → dispatch**。会議や秘書から LLM を直接呼ぶことはしない。
- 部長は**読み取り専用**です。`head_brief` を `_READ_ONLY_KINDS` に加え、権限プロファイルは `code.read` だけにする。終わったら Worker は終了する（短命）。
- `reports_to` は変えない。エスカレーションの経路に部長は入らない（`roles.py:56` の意図を保つ）。
- 部長の出力は**提案**です。秘書側の検証（`validate_head_brief`）を通ったものだけを (1) と同じ `issue_work_orders` で起票する。
- 開発の計画は止めない。`head_brief` は計画タスクと並行して動く。

### 2.2 設定
```yaml
executive_meeting:
  head_llm:
    enabled: false             # 既定オフ。オフなら今の動作とまったく同じ
    departments: [sales, marketing, legal, operations]   # v1 は招集制の部だけ
    max_heads_per_meeting: 4
    estimated_cost_per_head: 0.05
    max_retries: 1             # 失敗したらテンプレートに戻す
    fallback: template         # template | none
```
- `settings.yaml` の `role_capacity` に部長ロールを1ずつ追加する。`config/permissions.yaml` に部長ロールのプロファイル（code.read, validation.read）を追加する。
- `prompts/{sales,marketing,legal,operations}_director.md` を新規に作る。中身は出力スキーマ・禁止事項・自部門の課と担当の一覧。
- technical_director / qa_director は v1 では対象外にする。technical_director は replan でも使われていて、同じロールに kind 違いの仕事が混ざるのを避けるため。

### 2.3 流れ
1. `start_goal` で計画を起票し、決定論的な会議を開いて議事録を記録する（暫定版）。
2. `head_llm.enabled` なら、対象部ごとに `head_brief` タスクを起票する（優先度 98、`constraints={"meeting":..., "brief_for": dept}`）。その部のテンプレート由来の Work Order は **保留** にする（重複を防ぐ）。対象外の部はすぐ (1) で起票する。
3. Scheduler が部長 Worker を起動する。モックなら決定論的な JSON、Cursor なら読み取り専用で実行し、`parse_kind="head"` でパースする。
4. `_finalize_execution` に `head_brief` の分岐を足し、`apply_head_brief()` を呼ぶ。
   - スキーマ検証（§2.4）→ `validate_work_order` → (1) と同じ上限の判定 → `issue_work_orders`
   - 議事録の追記 `meetings/<project>_kickoff_heads.md`（部長発言の差し替え・追加された確認事項）と監査イベント `head_brief_applied`
5. **フォールバック**：パース失敗・検証で全件却下・リトライ上限・Cost Governor の DENY のいずれかで、その部は保留していたテンプレートを起票する（`fallback: template`）。DEFER の場合は既存の `revive_deferred_budget_tasks` に任せる。ただし自問ループの起動前に未完了なら、テンプレートに戻す。
6. 自問ループの起動条件に「開いている `head_brief` が無い」も加える。

### 2.4 出力 JSON スキーマ（部長 Worker → 秘書）
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "HeadBrief",
  "type": "object",
  "required": ["status", "department_id", "statement", "work_orders", "confidence"],
  "additionalProperties": false,
  "properties": {
    "status": {"enum": ["completed", "declined"]},
    "department_id": {"type": "string", "description": "タスクの department_id と一致必須"},
    "statement": {"type": "string", "maxLength": 400},
    "commitments": {"type": "array", "maxItems": 5, "items": {"type": "string", "maxLength": 200}},
    "concerns": {"type": "array", "maxItems": 5, "items": {"type": "string", "maxLength": 200}},
    "open_questions": {
      "type": "array", "maxItems": 3,
      "items": {
        "type": "object", "required": ["question", "decider"], "additionalProperties": false,
        "properties": {
          "question": {"type": "string", "maxLength": 200},
          "decider": {"enum": ["president", "specialist"]}
        }
      }
    },
    "handoff_requests": {
      "type": "… (truncated)

## `agent-f` ROLE `dev.bugfix` MODE `write`

(report: TURN1_WORKER_agent-f_STEP3_REPORT.md)
# TURN1 / STEP3 レポート — agent-f（ROLE: dev.bugfix）

## 結果
中国語の「合规」を、リポジトリ全体（`.git` / `.venv` / `hub-notes` を除く）で「コンプライアンス」に置き換えました。
置き換えたのは表示用の文字列だけです。id とキー（`compliance_audit`、`compliance_auditor`、`phase_key == "compliance"` など）は変えていません。
置き換え後に grep したところ、「合规」は 0 件でした。

置き換えのルール:
- 「法務合规」は「法務・コンプライアンス」にしました（中黒を入れて、他の箇所と表記をそろえています）
- それ以外の「合规」は「コンプライアンス」にしました
- 読みやすさのための微調整が2か所あります:
  - タイトルは「法務・コンプライアンス ミニレビュー」としました（半角スペースを入れています）
  - プロンプトの見出しは「（法務・コンプライアンス ミニ）」としました

## 変更したファイル
| ファイル | 行 | 変更後 |
|---|---|---|
| `src/ai_company/roles.py` | 187 | `title_ja="法務・コンプライアンス（ミニ）"` |
| `src/ai_company/roles.py` | 190 | `handles="…最小コンプライアンス点検"` |
| `src/ai_company/roles.py` | 306 | `… → 法務・コンプライアンス → …` |
| `src/ai_company/ui_ja.py` | 32 | `"compliance_audit": "法務・コンプライアンス"` |
| `src/ai_company/ui_ja.py` | 48 | `"compliance_auditor": "法務・コンプライアンス"` |
| `src/ai_company/services/closure_loops.py` | 192, 194, 198 | タイトル、objective、acceptance の文言 |
| `prompts/compliance_auditor.md` | 1, 3 | 見出しと本文 |
| `02_SYSTEM_ARCHITECTURE.md` | 73 | 図のラベル（行末の文字列だけなので、図の縦線の位置はずれません） |
| `なにができる.md` | 60 | 説明文 |
| `課題一覧20260924.md` | 70 | 説明文 |

## 検証
- `.venv/bin/pytest -q --ignore=tests/live`：**123 passed**（失敗 0）
- `.venv/bin/ruff check src tests`：All checks passed!
- `grep -rn 合规`（`.git` / `.venv` / `hub-notes` を除く）：0 件
- コミットはしていません。

## 残っている課題・注意点
1. `closure_loops.py` が作るタスクのタイトルが「法務・合规ミニレビュー #n」から「法務・コンプライアンス ミニレビュー #n」に変わります。このタイトルで照合しているコードは grep では見つかりませんでした。ただし、既存の DB に残っている旧タイトルの行は書き換えていません。表示上、新旧のタイトルが混ざる可能性があります。
2. `課題一覧20260924.md` は日付の入った記録文書ですが、表示文字列として同じように置き換えました。原文のまま残したい場合は、この1行だけ元に戻してください。
3. `hub-notes/` の中の4ファイルには「合规」が残っています（agent-b のレポート、リーダーへの指示書、wave メモ）。過去の指示や報告の記録なので、書き換えていません。
4. 実 Cursor ランナーでの確認と、手動の E2E は実施していません。
