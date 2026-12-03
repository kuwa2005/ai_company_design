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
      "type": "array", "maxItems": 3,
      "description": "他部への依頼（文章のみ。起票はしない。議事録の引き継ぎ欄に載せる）",
      "items": {
        "type": "object", "required": ["to_department_id", "request"], "additionalProperties": false,
        "properties": {
          "to_department_id": {"type": "string"},
          "request": {"type": "string", "maxLength": 200}
        }
      }
    },
    "work_orders": {
      "type": "array", "maxItems": 2,
      "items": {
        "type": "object",
        "required": ["key", "section_id", "role_required", "title", "objective", "acceptance_criteria"],
        "additionalProperties": false,
        "properties": {
          "key": {"type": "string", "pattern": "^[a-z_]+\\.[a-z_]+$"},
          "section_id": {"type": "string"},
          "role_required": {"type": "string"},
          "title": {"type": "string", "maxLength": 80},
          "objective": {"type": "string", "maxLength": 600},
          "acceptance_criteria": {"type": "string", "maxLength": 600},
          "priority": {"type": "integer", "minimum": 30, "maximum": 80},
          "depends_on_titles": {"type": "array", "maxItems": 3, "items": {"type": "string"}}
        }
      }
    },
    "confidence": {"type": "number", "minimum": 0, "maximum": 1}
  }
}
```
**秘書側の検証ルール（`validate_head_brief`。JSON スキーマより厳しく見る）**
- `department_id` がタスクの部と一致しない → brief 全体を却下してテンプレートに戻す。
- `work_orders[].key` の接頭辞は自部門 id と一致すること。`section_id` は自部門の課であること。`role_required` はその課の `member_roles` に入っていること。満たさない指示は個別に却下（監査に理由を残す）。
- `depends_on_titles` は project 内に実在するタイトルだけ残し、未知のものは落とす。循環は作れない（依存先は既存タスクだけなので）。
- `priority` は `priority_ceiling` で切り詰める。文字列は長さで切る。
- 部長は**他部のタスクを起票できない**。計画タスクの変更・予算変更・承認・Worker 起動もできない。他部への要望は `handoff_requests` に文章で書き、議事録に載せるだけ。
- 件数・コストの上限は (1) と同じ `meeting_resolutions` で判定する（部長が増やせる上限は無い）。

### 2.5 モックランナーでの決定論性
- `run_mock_worker` に `head_brief` の分岐を追加し、`build_mock_head_brief(task, goal)` の結果を返す。中身は **既存の `_statement_for` とテンプレートの Work Order をそのまま JSON にしたもの** で、乱数・時刻・ID は含めない。
- これにより「`head_llm` オン＋モック」の最終状態（起票されるタスクの key・部/課・件数）は「オフ（テンプレート）」と**一致する**。これを回帰テストの不変条件にする。
- 失敗系はモックで `mock_succeed=False` を使えば、フォールバック経路を決定論的にテストできる。

---

## 3. 小タスクへの分解（依存関係・順序つき）

`→` は依存先です。(1) は T6 で単独で出荷でき、(2) は T7 以降です。

| # | タスク | 部/課（担当） | 依存 | 完了条件 |
|---|---|---|---|---|
| T1 | `TaskKind.DEPARTMENT_WORK` / `HEAD_BRIEF` の追加、`meeting_resolutions` と `executive_meeting.head_llm` の設定モデル（既定値つき） | 開発部／開発課 | — | 設定の読み込みテスト。既存テストが緑 |
| T2 | `department_orders.py`：テンプレート、`derive_work_orders`（純関数）、`validate_work_order`、上限での切り捨て | 開発部／開発課 | T1 | 単体テスト：招集した部だけが出る、重複の回避、上限での切り捨ての順序 |
| T3 | `MeetingMinutes.work_orders/deferred_orders` と議事録の「部門別追加タスク」「見送り」節 | 開発部／開発課 | T2 | 議事録のスナップショットテスト |
| T4 | `issue_work_orders`（department_id/section_id を明示、冪等 key、監査、staffing）と `start_goal` への組み込み | 開発部／開発課 | T3 | 勤怠の依頼で法務・営業の Work Order が部/課つきで DB に入る。再実行しても増えない |
| T5 | 自問ループの起動条件（開いている department_work / head_brief を待つ）、`prompt_builder` の文脈、`allowed_paths` の制限 | 開発部／開発課 | T4 | `--autonomous --runner mock` が完走する。自問ループが Work Order の後に動く |
| T6 | (1) の受け入れテスト一式と `status` 表示の確認 | 開発部／検証課 | T5 | pytest 緑。ruff/mypy 緑 |
| T7 | 部長ロールの権限プロファイル・role_capacity・プロンプト4本 | 開発部／設計課＋開発課 | T1 | `validate_org` と doctor が通る。部長が書き込めないことのテスト |
| T8 | `parse_head_brief_result`（result_parser）と `validate_head_brief` | 開発部／開発課 | T2 | 正常系・他部への指示・範囲外の値・不正 JSON の単体テスト |
| T9 | モック分岐 `build_mock_head_brief`（テンプレートと同等の出力） | 開発部／開発課 | T8 | 同じ入力で常に同じ JSON |
| T10 | `head_llm.enabled` 時の `head_brief` 起票と、テンプレートの保留 | 開発部／開発課 | T4, T7 | オフでは何も変わらない。オンで部長タスクが Queue に入る |
| T11 | `_finalize_execution` の `head_brief` 分岐（`apply_head_brief`・議事録追記・監査・フォールバック）、Cursor の `parse_kind="head"`、`_READ_ONLY_KINDS` への追加 | 開発部／開発課 | T8, T9, T10 | 単体＋結合テスト |
| T12 | (2) の受け入れテスト：オフ＝現行と同じ／オン＋モック＝テンプレートと同じ結果／失敗・DENY でフォールバック／他部への指示は却下／上限 | 品質保証部／独立検証課 | T11 | pytest 緑 |
| T13 | 文書の反映：`07_DATA_MODEL.md`（kind 2種・constraints の key）、`03_SECRETARY_AGENT.md`、`04`/`05`、`使用説明書.md` | 秘書室／推進課 | T6, T12 | 差分レビュー |

並行できるもの：T7 は T2〜T6 と並行可。T8・T9 は T2 の後なら T3〜T6 と並行可。

---

## 4. 変更したファイル
- なし（READ-ONLY）。作成したのはこのレポート `hub-notes/TURN1_WORKER_agent-e_STEP3_REPORT.md` だけです。

## 5. 実施した検証
- スナップショットのソースを読み、§0 の事実を行番号つきで確認しました。
- **pytest は実行できていません**。スナップショットに仮想環境が無く、システムの python3 にも pytest が入っていなかったためです（`No module named pytest`）。設計作業なので、テストの成否は確認していません。前任 agent-b の報告では 123 passed / 3 skipped です。

## 6. 未解決事項・リスク
1. **文書タスクが止まったときの持ち主**：`department_work` が BLOCKED になると、既存の仕組みで実装マネージャーへ回ります。部長ロールを reports_to に入れずに「部長に戻す」経路を作るか、秘書（人の判断待ち）に回すかは要判断です。
2. **`department_work` が検証ゲートを通らない**ことの是非：v1 は自問ループの監査で担保する設計です。法務の事前点検の結果を設計タスクの入力にする（依存させる）かは、遅延とのトレードオフなので要判断。v1 は依存させずに並行で動かします。
3. **実 Cursor での部長の出力品質**は未検証です。スキーマ違反が多いとフォールバックばかりになるので、T12 の後に実ランナーで数件確認する必要があります。
4. `start_goal` が「計画を起票してから会議」の順なので、会議が計画タスク自体を変えることはできません（v1 では変えない前提です）。部長の判断で計画そのものを組み替えるのは範囲外です。
5. 前任が指摘した「合规」の表記ゆれ（`roles.py:187`、`ui_ja.py:32,48`）は未修正のままです。T13 と一緒に直すのが妥当です。
