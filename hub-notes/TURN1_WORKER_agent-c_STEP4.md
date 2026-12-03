# Turn 1 worker `agent-c` step 4
ROLE: qa.review
MODE: read

(report: TURN1_WORKER_agent-c_STEP4_REPORT.md)
# TURN1 STEP4 REPORT — agent-c（ROLE: qa.review / MODE: read）

## 結論（Result）

- 現在の差分（コミット `1d59348` からの差分、15ファイル変更＋新規5ファイル）を全体レビューしました。
- 既存のテストは全件通り、lint もクリーンです（123 passed、ruff はエラーなし）。
- **ただし、移行（マイグレーション）経路に再現の取れた不具合が3件あります。** 重要度は High 1件、Medium 2件です。
- 原則違反として「秘書がワーカーを起動する」「エスカレーション経路が変わる」といったものは**ありません**。
- 議事録の文言と実際の処理順が食い違う点が1件あります（Medium）。
- 編集はしていません。書き込んだのはこのレポートだけです。

## レビュー対象

スナップショット `/tmp/herdr-turns-snapshots/118456923149/T1-S4` を対象にしました（HEAD は stash の WIP コミットで、`git diff 1d59348` で差分を確認）。

- 変更されたファイル: `cli.py` / `db/__init__.py` / `db/models.py` / `db/schema_version.py` / `paths.py` / `roles.py` / `services/{secretary,tasks,closure_loops}.py` / `ui_ja.py` / `prompts/compliance_auditor.md` / ドキュメント4本
- 新規ファイル: `src/ai_company/org.py` / `src/ai_company/services/executive_meeting.py` / `alembic/versions/0002_task_org_units.py` / `tests/test_org_meeting.py` / `tests/test_task_org_units.py`

## 検証で実行したもの（Verification）

| 内容 | 結果 |
|---|---|
| `pytest -q --ignore=tests/live`（スナップショットに `.venv` が無いため、作業ディレクトリの venv を使い `PYTHONPATH=<snapshot>/src` で実行。import 先がスナップショットであることを確認済み） | **123 passed** |
| `ruff check src tests` | All checks passed |
| 空の DB で `alembic upgrade head` | **失敗**（`NoSuchTableError: tasks`）→ 指摘 H-1 |
| 旧スキーマの DB を `alembic stamp 0001` → `upgrade head` → アプリの `migrate_additive_columns` の順で処理 | 列は追加されるが、**既存の行が NULL のまま**（`added []`、`('T1', None, None)`）→ 指摘 M-1 |
| アプリだけで移行した DB に対して alembic upgrade → downgrade | 正常（列があるかを確認する分岐が効いている） |
| `migrate_additive_columns` を2プロセスで同時に実行（inspect 直後にバリアで揃える） | **10回中10回、片方が `duplicate column name: department_id` で失敗** → 指摘 M-2 |

検証用のスクリプトはスクラッチ領域 `/tmp/claude-1000/-home-ubuntu-workspace-ai-company-design/5a78497d-8090-42ed-bab7-d0f80c089878/scratchpad/` に置いています（`mkold.py`、`race.py`）。

## 指摘事項（重要度順）

### H-1【移行】`alembic upgrade head` が空の DB で落ちる（今回の差分で生じた後退）
- 場所: `alembic/versions/0002_task_org_units.py:20-22`
- 原因: `insp.get_columns("tasks")` は、テーブルが無いと `NoSuchTableError` になります。0001_baseline は何もしない（テーブルは `create_all` が作る）前提なので、新しい環境で「先に alembic」を実行すると必ず失敗します。変更前は `upgrade head` が成功していました。`alembic.ini` には「今後の正式なアップグレード経路」と書かれています。
- 対応案: `if "tasks" not in insp.get_table_names(): return` を入れる。downgrade 側も、インデックスや列があるときだけ削除するようにする。

### M-1【移行の冪等性】alembic 経由だと既存タスクの部/課が埋まらない（バックフィルされない）
- 場所: `alembic/versions/0002_task_org_units.py`（バックフィル処理が無い）、`src/ai_company/db/__init__.py:93-97`
- 原因: アプリ側のバックフィルは「この実行で `department_id` 列を追加したとき」にしか動きません。alembic で先に列が追加されると、その後はどの経路でも埋まらず、既存タスクは `（所属未定）` のまま残ります。
  - 同じ問題は「`department_id` だけがある部分適用の状態」でも起きます（`section_id` だけ追加され、バックフィルされない）。
- 対応案: バックフィルの条件を「列を追加したか」ではなく、`WHERE department_id IS NULL` の行が残っているかで判定する。冪等なので毎回実行してもよく、件数が0なら即座に終わる。alembic の 0002 でも同じ関数を呼ぶ。

### M-2【移行の冪等性・並行性】同時に起動すると片方が `duplicate column` で落ちる
- 場所: `src/ai_company/db/__init__.py:81-92`（`inspect` がトランザクションの外にあり、確認してから ALTER するまでの間に他のプロセスが割り込める）
- 影響: アップグレード直後の初回起動で、CLI が並列で起動されると（例: スケジューラと `status` を同時に実行）片方が例外で終了します。2回目以降は自然に解消します。並列実行での再現を取っています（上の表）。
- 対応案: ALTER の `duplicate column name` を握りつぶして続行する。または `BEGIN IMMEDIATE` で排他ロックを取ってから、トランザクションの中で inspect し直す。
- 補足: `get_engine()` と `init_db()` の両方から呼ばれていて二重に実行されます。冪等なので害はありませんが、呼び出し元は1か所にまとめるのが望ましいです。

### M-3【原則・整合性】「議事録どおりに起票する」と書いているが、実際は先に起票している
- 場所: `src/ai_company/services/secretary.py:495-503`、`executive_meeting.py:290`（決定事項の1行目）
- 実態: `apply_plan`（タスク起票）が先に動き、会議はその後に同じ判定ロジック（`org_unit_for_task`）を再計算しているだけです。会議の結果は `create_task(department_id=…)` に渡されていません。
- リスク:
  - 両者の一致は、同じ判定関数を使っていることに偶然依存しています。会議側は `kind` を渡さず、`create_task` 側は `kind` を受け取るため、今後 `kind="validation"` 付きの提案が増えると、部/課が食い違います。
  - 「重役会議が割り当てを決める」というコンセプトとも逆の順序になっています。
- 対応案: 会議を先に開き、`Assignment` の dept/section を `create_task` に明示的に渡す。あるいは、決定事項の文言を実態に合わせる。

### L-1【整合性】議事録ファイルが DB トランザクションの外で書かれる
- 場所: `executive_meeting.py:349-353`
- 内容: ファイル書き込みはコミット前に行われます。そのため、後でロールバックされると、案件 ID の無い議事録 `.md` だけが残ります。致命的ではありませんが、コミット後に書く方が安全です。

### L-2【設計】検証課（`test_reviewer` / `edge_case_reviewer`）が開発部の配下にある
- 場所: `org.py` の development/verification
- 内容: 「実装とは独立した検証」という方針からすると、実装と同じ部に置くのは議論の余地があります。エスカレーション経路は変わらないので実害はなく、表示と集計だけの問題です。
- 用語: `quality_auditor` が「品質向上部」と表示されますが、所属は「品質保証部／品質監査課」です。部名が2つあるように見えて紛らわしいです。

### L-3【招集判定】キーワードの誤検知
- 場所: `org.py` の各 `keywords`
- 内容: `"売"`（例: 売上管理の社内ツール）、`"ユーザー"` / `"企画"`（ほぼすべての依頼に含まれる）、`"権限"`、`"サービス"`、`"saas"` は営業部とマーケティング部の両方に入っています。このため、招集が過剰になりやすいです。実害は議事録が長くなる程度です。

### L-4【細部】
- `_statement_for(dept, goal, …)` の引数 `goal` が使われていません。
- `executive_meeting.py` が `closure_loops._PHASE_ORDER`（非公開名）を import しています。
- `schema_version.ensure_schema_version` は、DB 側のバージョンが新しい（ダウングレードした）場合を検出しません。今回の差分で生じた問題ではありません。

## テストの漏れ（Missing tests）

1. alembic 0002 の upgrade / downgrade（空の DB、旧 DB、アプリで移行済みの DB）。H-1 と M-1 はテストがあれば検出できていました。
2. `ensure_schema_version` が 3 → 4 のときに新しい行を追加すること（変更した分岐のテストがありません）。
3. 部分適用の状態（`department_id` だけがある、`section_id` だけがある）からの移行とバックフィル。
4. 同時起動で移行が競合したときの扱い（M-2）。
5. `start --no-meeting` / `start --all-departments` の CLI 経路（`start_goal` 単体のテストはあるが、CLI オプションのテストが無い）。
6. 設定 `closure_loops.enabled=false` と `skip_phases` を議事録に反映する処理（「（設定で省略）」の表示）。
7. `kind` 付きのタスク提案で、会議の割り当てと保存される部/課が一致すること（M-3 の退行を防ぐため）。
8. `test_start_goal_tasks_match_meeting_assignments` は、`section_id` が None のとき課の一致を検証していません（部長直轄の分岐）。

## 原則チェック（違反なし／注意）

- 秘書モジュールの「ワーカーを起動しない」制約: `executive_meeting` は runner や dispatch を import していません。既存のハードバンテストも通っています。**OK**
- エスカレーション経路: 部長ロールは `reports_to=human_owner` で、ワーカーのエスカレーション経路には入っていません（テストあり）。`workers.py:268` は `layer == "worker"` だけを候補にするため、部長が起動されることもありません。**OK**
- 認証情報の埋め込みや外部送信は**無し**です。
- 「合规」→「コンプライアンス」の置き換え（agent-f の作業）: closure_loops は kind で照合していて、タイトルでは照合していないため、旧 DB のタイトルが混在しても**動作に影響はありません**。

## 範囲外・未確認（Open issues）

- 実 Cursor ランナーでの確認、手動の E2E、PostgreSQL での移行は実施していません。
- agent-e が設計した「部長 Worker が HeadBrief JSON を返す」仕組み（`head_brief` タスク）は、今回の差分には**実装されていません**。現在の会議は決まった文言のテンプレートで、部長が実際に審議するわけではありません。コンセプト上の次の課題です。
- コミットはしていません。
