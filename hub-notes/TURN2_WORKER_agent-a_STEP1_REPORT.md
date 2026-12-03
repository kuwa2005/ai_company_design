# TURN2 STEP1 REPORT — agent-a（ROLE: dev.implement / MODE: write）

## 結果

agent-e の設計 (2)「部長 head_brief」（`hub-notes/TURN1_WORKER_agent-e_STEP3_REPORT.md` §2、T7〜T12 の相当分）を実装しました。
- **既定はオフ**です（`settings.executive_meeting.head_llm.enabled: false`）。オフのときの動作は従来とまったく同じで、テストでも確認しています。
- **mock では決定論的に動きます**。部長の回答は会議テンプレートと同じ内容を返すので、「オン＋mock」で起票される Work Order（key・部・課）は「オフ」と一致します。これを回帰テストの不変条件にしています。
- **`config/permissions.yaml` は変更していません**（`git diff` は空）。必要な権限追加は下に案として書きました。
- pytest / ruff / mypy はすべて通っています。コミットはしていません。

### 処理の流れ（オンのとき）
1. `start_goal` が決定論的な会議を開き、議事録を記録する（従来どおり）。
2. 招集された部のうち `head_llm.departments` に含まれる部ごとに、`head_brief` タスクを起票する。
   - タスクの中身：`role=部長`、`department_id=その部`、`section_id=None`（部長直轄）、優先度 98、`max_retries=head_llm.max_retries`
   - その部のテンプレート Work Order は起票せず、タスクの `constraints.held_orders` に**保留**する。
   - 対象外の部は、その場でテンプレートを起票する。
3. **起票の前に**、各部長についてスケジューラと同じポリシー判定（`evaluate_dispatch`）を行う。起動できない部長（権限プロファイルが無いなど）は起票しない。その部はすぐテンプレートで起票し、監査イベント `head_brief_skipped` を残す。これで「スケジューラに拒否され続けて止まるタスク」が生じない。`max_heads_per_meeting` を超えた部も同じ扱い。
4. 部長 Worker は Queue → Scheduler → Cost Governor 経由で起動する。読み取り専用です。
   - `head_brief` を `_READ_ONLY_KINDS` と `infer_dispatch_action=code.read` に追加した。
   - Cursor ランナーには `--mode <read_only>` が付く。
5. 結果は `parse_head_brief_result`（形の検証と長さの切り詰め）→ `validate_head_brief`（秘書側の厳格検証）を通る。合格した指示は、テンプレートと同じ `issue_work_orders`（冪等 key・上限・監査）で起票する。
   - 部長所見の議事録は `meetings/<案件ID>_kickoff_heads.md` に追記する。
   - 監査イベント `head_brief_applied` を記録する。
6. **フォールバック**：保留していたテンプレートを起票する。`fallback: none` なら起票しない。
   - 起きる条件：解析不能／部の不一致／指示が全件却下／リトライ上限超過（`CANCELLED` で閉じる。**上申はしない**ので、実装マネージャーの replan は作られない）／停止状態（BLOCKED・FAILED・DEFERRED_BUDGET。自問ループの起動判定の前に処理する）
7. 自問ループは、開いている `head_brief` が無くなるまで待つ。

### 秘書側の検証ルール（`validate_head_brief`）
- `department_id` がタスクの部と違う → brief 全体を却下してフォールバック。
- `status: declined` → 追加の作業なし。部長の判断として扱い、フォールバックしない。
- 各指示について次を確認し、満たさないものは個別に却下して監査に理由を残す。
  - key の接頭辞が自部門であること
  - `section_id` が自部門の課であること
  - `role_required` がその課の担当であること
  - `validate_work_order` を通ること
  - 計画に同じ部/課のタスクが無いこと
  - 起票済みの key でないこと
  - 1会議・1部あたりの件数上限、見積コストの上限の中に収まること（`meeting_resolutions` と共通。部長が上限を広げることはできない）
- `depends_on_titles` は、project 内に実在するタイトルと、同じ brief の中で先に採用した指示のタイトルだけ残す。
- `priority` は `priority_ceiling` で切り詰める。
- 他部への依頼（`handoff_requests`）は議事録に文章で載せるだけで、起票はしない。

## 変更ファイル

- 新規
  - `src/ai_company/services/head_briefs.py`：起票、mock、検証、適用、フォールバック、停止状態の処理
  - `prompts/{sales,marketing,legal,operations}_director.md`：部長プロンプト（自部門の課と担当・出力スキーマ・禁止事項）
  - `tests/test_head_briefs.py`（15件）
- 変更
  - `src/ai_company/enums.py`：`TaskKind.HEAD_BRIEF`
  - `src/ai_company/config.py`：`HeadLLMConfig` / `ExecutiveMeetingConfig`。`SettingsConfig.executive_meeting` を追加
  - `config/settings.yaml`：`executive_meeting.head_llm`（enabled: false）と、部長4ロールの `role_capacity: 1`
  - `src/ai_company/services/result_parser.py`：`parse_head_brief_result`、`RoleParseKind` に `"head"` を追加
  - `src/ai_company/services/policy_engine.py`：`head_brief` を読み取り専用の kind にした
  - `src/ai_company/services/workers.py`：成功時の `head_brief` 分岐、失敗時のリトライ上限での `close_failed_head_brief`（上申しない）、mock の分岐、Cursor の `parse_kind="head"`
  - `src/ai_company/services/closure_loops.py`：停止した brief の処理と、開いている brief を待つ処理
  - `src/ai_company/services/secretary.py`：`start_goal` での起票と保留、`StartResult.head_brief_tasks`
  - `src/ai_company/services/prompt_builder.py`：部長プロンプトの対応付けと、`head_brief` 用の会議の文脈
  - `src/ai_company/ui_ja.py`：kind の表示名「部長所見」
  - `src/ai_company/cli.py`：`start` で部長所見の件数を1行表示

## 検証（実施したもの）

- 変更前のベースライン：`pytest -q` → 178 passed, 3 skipped
- 変更後：`.venv/bin/python -m pytest -q` → **194 passed, 3 skipped**（新規 15 件を含む）
- `.venv/bin/ruff check src tests` → All checks passed
- `.venv/bin/mypy src` → Success（45ファイル）
- 新規テストで確かめたこと
  - 既定オフでは何も変わらない
  - オンでも権限プロファイルが無ければ、起票時点でテンプレートに戻る（現在のリポジトリ設定はこの状態）
  - 起票と保留、冪等性、`max_heads_per_meeting`
  - 読み取り専用であること（ポリシー判定・Cursor の `--mode`・プロンプトの文脈）
  - **オン＋mock の自動実行が最後まで完了し、Work Order の (key, 部, 課) がオフのときと一致する**。依存（sales.onboarding → sales.proposal）も保たれ、部長所見の議事録が作られる
  - mock の回答が決定論的であること
  - mock で失敗させるとリトライ上限で CANCELLED になり、テンプレートで起票され、replan は作られない
  - BLOCKED の brief が自問ループの前に処理される
  - 検証ルール：自部門の指示は採用される／他部の key・課・ロールは却下／未知の依存は除去／優先度は切り詰め／部の不一致と declined
  - 適用が冪等であること、部の不一致と解析不能でフォールバックすること
  - パーサの各種エラーと切り詰め
- 手動 E2E（スクラッチ領域の一時設定で、オン＋部長プロファイル追加＋max_runs 400）：`ai-company start "顧客向け勤怠Webサービスを販売したい" --autonomous --runner mock` → `サイクル=24 開始数=46 停止理由=実装完了`（オフのときは 43。差の 3 は部長 Worker）。`*_kickoff_heads.md` が作られた。
- 実 Cursor ランナーでの確認は**していません**。

## permissions.yaml の追加案（未適用・要承認）

`head_llm.enabled: true` を実際に使うには、次の追加が必要です。追加しない場合は、起票時点で全部がテンプレートに戻ります（安全側に倒れる）。
```yaml
  sales_director:
    permissions: [code.read, validation.read, project.report]
  marketing_director:
    permissions: [code.read, validation.read, project.report]
  legal_director:
    permissions: [code.read, validation.read, project.report]
  operations_director:
    permissions: [code.read, validation.read, project.report]
```
- `code.edit` / `task.create` / `staffing.request` は**付けない**でください。起票するのは秘書側で、部長は提案するだけです。
- `head_brief` はコード上で読み取り専用の kind なので、誤って書き込み権限を付けても書き込みは拒否されます。

## 残課題・注意点

1. **実 Cursor での出力品質は未確認**です。スキーマ違反が多いとフォールバックばかりになります。有効化の前に、実ランナーで数件試す必要があります。
2. **Cost Governor の DENY**：スケジューラが READY のまま見送り続けた場合、brief は「開いている」扱いのままになり、自問ループが待ち続けます。自動でテンプレートに戻るのは BLOCKED / FAILED / DEFERRED_BUDGET / リトライ上限のときだけです。これを確実にするには、READY のまま一定サイクル経過したら戻す仕組みが必要です（未実装）。
3. 部長所見の確認事項（`open_questions`）と他部への依頼は、`*_kickoff_heads.md` と task の constraints に残るだけです。`status` / `human_next_actions` には出ません。
4. technical_director と qa_director は、設計どおり v1 の対象外です。
5. 使用回数：オンにすると Worker 起動が部長の人数分（最大4）増えます。既定の hourly `max_runs: 40` では、mock の E2E が1時間で終わらない問題（前回報告済み）がさらに悪化します。
6. 文書（`07_DATA_MODEL.md` の kind 一覧、`使用説明書.md` の有効化手順）にはまだ反映していません。
