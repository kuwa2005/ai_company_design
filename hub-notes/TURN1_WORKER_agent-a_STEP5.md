# Turn 1 worker `agent-a` step 5
ROLE: dev.bugfix
MODE: write

(report: TURN1_WORKER_agent-a_STEP5_REPORT.md)
# TURN1 STEP5 REPORT — agent-a（ROLE: dev.bugfix / MODE: write）

## 結果

agent-c の STEP4 レビューで指摘された H-1, M-1, M-2, M-3 と、agent-g の課題2（parser が summary を落とす件）を修正しました。テスト漏れの 1〜4, 7 も追加しました。pytest / ruff / mypy はすべて通っています。コミットはしていません。

| 指摘 | 修正内容 |
|---|---|
| H-1 空の DB で `alembic upgrade head` が落ちる | `0002_task_org_units.upgrade` で `tasks` テーブルが無い場合は何もしないようにした。列・インデックスはそれぞれ有無を確かめてから追加する。downgrade も、インデックスや列があるときだけ削除するようにし、冪等にした |
| M-1 alembic 経由や部分適用のときにバックフィルされない | `backfill_task_org_units(conn)` を公開関数にし、「この実行で列を追加したか」ではなく、`department_id IS NULL` の行があれば毎回埋めるようにした（0件ならすぐ終わる）。alembic 0002 からも同じ関数を呼ぶ。UPDATE には `AND department_id IS NULL` を付け、他のプロセスが先に埋めた値を上書きしない |
| M-2 同時起動すると `duplicate column` で落ちる | ALTER を1列ずつ別トランザクションで実行し、`duplicate column` / `already exists` の OperationalError は「他のプロセスが先に追加した」とみなして成功扱いにした。それ以外のエラーは従来どおり例外を投げる。インデックス作成（`IF NOT EXISTS`）とバックフィルは、`tasks` があれば毎回実行する |
| M-3 議事録より先にタスクを起票していた | `start_goal` の順序を「会議 → `apply_plan(minutes=…)` → 議事録の保存 → Work Order の起票」に変えた。`apply_plan` は会議の `Assignment` の department_id / section_id を、そのまま `create_task` に渡す（再計算しない）。`Assignment` には `section_id`（None は部長直轄）と `kind` を追加し、会議側も `kind` を使って判定する。`TaskProposal` に `kind`（既定は implementation）を追加し、`create_task` に渡す。会議を省略した場合は従来どおり導出する |
| agent-g 課題2 parser が summary を落とす | `parse_structured_result` の正規化結果に `"summary"` を残すようにした（無い場合は ""）。これで `department_work` の `work_order_summary` が実ランナーでも記録される |

## 変更ファイル

- `alembic/versions/0002_task_org_units.py`：H-1、M-1、downgrade の冪等化
- `src/ai_company/db/__init__.py`：M-1、M-2（`_is_duplicate_column_error`、`backfill_task_org_units`）
- `src/ai_company/services/secretary.py`：M-3（`TaskProposal.kind`、`apply_plan(minutes=…)`、`start_goal` の順序）
- `src/ai_company/services/executive_meeting.py`：M-3（`Assignment.section_id` / `kind`、kind を使った判定）
- `src/ai_company/services/result_parser.py`：summary を残す
- 新規 `tests/test_migration_paths.py`（10件）
  - テスト漏れ1：alembic を空の DB・旧 DB・アプリで移行済みの DB に適用し、upgrade / downgrade / 往復を確認
  - テスト漏れ1・M-1：列はあるが中身が NULL のままの DB で、バックフィルされること
  - テスト漏れ2：`ensure_schema_version` が 3→4 で行を追加し、2回目は追加しないこと
  - テスト漏れ3：`department_id` だけがある状態、`section_id` だけがある状態からの移行
  - テスト漏れ4：古い inspect 結果を使って競合を再現し、エラーにならないこと。duplicate 以外のエラーは例外になること
  - テスト漏れ7：`kind="validation"` を付けると課が変わり、保存される部/課と kind が議事録と一致すること。部長直轄（section None）も確認。議事録側の値を書き換えると、DB にもその値で起票されること（再計算していない証拠）
- `tests/test_result_parser.py`：summary が残り、`record_department_work_result` が記録すること（1件追加）

## 検証（実施したもの）

- `.venv/bin/python -m pytest -q` → **145 passed, 3 skipped**（STEP4 時点の 123 から、今回の 11 件を含めて増加）
- `.venv/bin/ruff check src tests` → All checks passed
- `.venv/bin/mypy src` → Success（44ファイル）
- 修正が効いていることの確認：duplicate 判定を無効にした状態で競合テストを実行し、**失敗する**ことを確かめてから元に戻した
- 実 CLI：空の DB に `AI_COMPANY_DB_PATH=<scratch>/empty.db alembic upgrade head` を実行し、0001→0002 が成功した（以前は NoSuchTableError で失敗）
- mock の自動実行による E2E（スクラッチ領域で実施）：
  - 既定の設定では `サイクル=40 開始数=40 停止理由=最大サイクル到達`。`budget.yaml` の hourly `max_runs: 40` に当たって止まっている（後述）
  - 一時的に max_runs を 400 にした設定では `サイクル=24 開始数=43 停止理由=実装完了`。タスク 41 件すべてに部/課が入っている（NULL は0件）

## 残課題・注意点

1. **既定の予算設定では、mock の E2E が1時間以内に終わらない**：会議の Work Order が加わり Worker 起動が 43 回になったため、hourly `max_runs: 40` を超えます。暴走防止の仕組みが働いているだけで、バグではありません。ただし `使用説明書.md` の「最初の5分」の体験に影響します。上限を引き上げるか、Work Order の上限を下げるかの判断が必要です。今回の範囲外なので、設定は変えていません。
2. テスト漏れ 5（CLI の `--no-meeting` / `--all-departments`）、6（closure の enabled / skip_phases の議事録への反映）、8 は今回の指示の対象外のため、追加していません。
3. L-1（議事録ファイルをコミット前に書く）、L-2、L-3（キーワードの誤検知）、L-4（`_PHASE_ORDER` の非公開 import、`goal` 引数が使われていない）は未対応です。
4. `ai_company.db` の `get_engine()` と `init_db()` から移行処理が2回呼ばれる点はそのままです（冪等なので害はありません）。
5. PostgreSQL での移行、実 Cursor ランナーでの確認は実施していません。
6. `alembic/env.py` には ruff の I001（import の並び順）が以前からありますが、今回の範囲外なので触っていません（通常の lint 対象 `src tests` には含まれません）。
