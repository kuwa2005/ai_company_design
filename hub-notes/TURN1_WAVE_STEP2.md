# Turn 1 wave step 2 (single)
workers: agent-b
schedule: serial(write): agent-b

## `agent-b` ROLE `_(none)_` MODE `write`

(report: TURN1_WORKER_agent-b_STEP2_REPORT.md)
# TURN1 agent-b STEP2 レポート（write モード）

## 結果
前任 agent-a の残課題4「**タスクに部/課の情報を保存していない**」を実装しました（リーダー STEP2 メモにある「書き込み担当＝タスクへの部/課の保存」と同じ内容です）。

これで「この仕事はどの部のどの課が持っているか」が DB に残ります。秘書レポート（`status`）と `task list` で、部・課ごとの進み具合が見えるようになりました。

### 実装内容
1. **Task に `department_id` / `section_id` 列を追加**（nullable。`department_id` には索引あり）
   - 振り分け（ルーティング）は従来どおり `role_required` で行います。新しい列は表示と集計にしか使いません。Scheduler、Cost Governor、エスカレーション経路は変えていません。
2. **配属ルールを `org.py` の `org_unit_for_task(title, role, kind)` に一本化**
   - 重役会議の割り当て（`executive_meeting.section_for_task`）とタスク起票（`create_task`）が同じ関数を使うので、議事録とタスクの所属が食い違いません。
   - 開発系の汎用ロール（coding_worker / backend / frontend）と開発部の課長（engineering_manager）は、仕事の中身で設計課・開発課・検証課に分けます。`kind=validation` は検証課に入ります。
   - 専門ロールは所属する課に入ります（例：compliance_auditor → 法務部／コンプライアンス課、judge → 品質保証部／判定課）。
   - 部長が自分で担当するタスクは `section_id=None` とし、「部長直轄」と表示します。
   - `create_task(..., department_id=, section_id=)` で明示的に上書きもできます。指定がなければ自動で決まるため、既存の呼び出し元11か所は変更していません。
3. **既存 DB の自動移行**
   - `ai_company.db.migrate_additive_columns()`：足りない列を追加し、既存タスクの部/課をタイトル・ロール・種別から補完します。何度実行しても結果は同じです（冪等）。
   - `init_db` に加え、ファイル型 SQLite のエンジンを作る時点でも実行します。`status` や `task list` は `init_db` を通らないため、こうしないと旧 DB で「no such column」になります。
   - `SCHEMA_VERSION` を 3 から 4 に上げました。古いバージョンが記録されていれば 4 を追記します。
   - alembic の履歴用に `0002_task_org_units.py` を追加しました（`add_column` と index。既に列があれば何もしません）。
4. **表示**
   - `status`（秘書レポート）に「部門別の状況（部／課）」を追加：課ごとに 完了／進行中・待ち／停止 の件数を出します。並び順は組織図どおりです。
   - `task list` に「部／課」列と `--dept` を追加しました。`--dept` は部 id（例 `legal`）と部名（例 `法務部`）のどちらでも指定でき、不明な部なら候補を表示して終了コード 2 で終わります。
   - 集計関数 `secretary.department_workload()` と `department_digest()` を追加しました。

## 変更ファイル（agent-b 分）
- `src/ai_company/org.py`（`org_unit_for_task` / `org_unit_ids_for_task` / `section_by_id` / `unit_label` を追加）
- `src/ai_company/services/executive_meeting.py`（`section_for_task` の中身を `org_unit_for_task` に委譲。独自の判定ロジックは削除）
- `src/ai_company/db/models.py`（Task に2列を追加）
- `src/ai_company/db/__init__.py`（`migrate_additive_columns` と既存行の補完）
- `src/ai_company/db/schema_version.py`（バージョン 4）
- `src/ai_company/services/tasks.py`（`create_task` で部/課を保存し監査ログにも記録。`list_tasks(department_id=)` を追加）
- `src/ai_company/services/secretary.py`（`department_workload` / `department_digest`、秘書レポートへの追加）
- `src/ai_company/cli.py`（`task list` の列と `--dept`）
- 新規: `alembic/versions/0002_task_org_units.py`、`tests/test_task_org_units.py`（7件）

※ agent-a の変更（org.py 本体、executive_meeting.py 本体、roles.py、ui_ja.py、文書2本 など）はそのまま残しています。コミットはしていません。

## 検証（実施したもの）
- `pytest -q` → **123 passed, 3 skipped**（変更前 116 passed。新規7件を含む）
- `ruff check src tests` → All checks passed
- `mypy`（org / executive_meeting / db/__init__ / tasks / secretary）→ no issues
- 手動 E2E（スクラッチ領域）:
  - `ai-company start "顧客向け勤怠Webサービスを販売したい"` → `task list --dept development` で設計課3件・開発課2件・検証課2件。議事録の割り当てと同じでした。
  - 同じ依頼を `--autonomous --runner mock` で完走 → `status` に7部14課の内訳が出ました（例：品質保証部／判定課 7件、法務部／コンプライアンス課 1件、営業部／カスタマーサクセス課 1件）。
  - **旧 DB の移行**：上の DB から2列と索引を DROP して旧スキーマにした状態で `task list --dept 法務部` を実行 → 列が自動で追加され、既存行も補完されて正しく表示されました。
- 実 Cursor ランナーでの確認は**していません**。alembic コマンド（`alembic upgrade`）の実行もしていません。アプリ側の自動移行だけを確認しています。

## 残課題・気づき
1. **表記ゆれ（既存の不具合）**：`roles.py:187`、`ui_ja.py:32,48` に中国語の「合规」が混ざっています（日本語なら「コンプライアンス」）。今回の範囲外なので触っていません。
2. **会議の決定がまだタスク計画に反映されない**（agent-a の残課題2）：招集した部の要求（営業の提案資料、法務の事前点検）を前倒しタスクとして起票する段階は未着手です。部/課の列ができたので、起票時に `department_id` を明示して渡せます。
3. **部長がまだ判断していない**（agent-a の残課題1）：発言は決め打ちの定型文のままです。
4. **部門別の予算・人員枠は未対応**：今回の集計は件数だけです。部ごとのコストや同時実行数の上限を設けるなら、Cost Governor と Scheduler の側で設計が必要です。
5. **既存行の補完は推定**：旧タスクの部/課はタイトル・ロール・種別から推定したものです。当時の議事録と完全に一致する保証はありません（表示用途なので実害は小さい想定です）。
6. 設計文書 `07_DATA_MODEL.md` への列追加の反映は未着手です。
