# Turn 1 wave step 5 (mixed)
workers: agent-a, agent-d
schedule: serial(write): agent-a | parallel(read): agent-d

## `agent-a` ROLE `dev.bugfix` MODE `write`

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

## `agent-d` ROLE `sec.audit` MODE `read`

(report: TURN1_WORKER_agent-d_STEP5_REPORT.md)
# TURN1 STEP5 REPORT — agent-d / ROLE `sec.audit` / MODE `read`

## 結果（要約）

- 監査対象: スナップショット `/tmp/herdr-turns-snapshots/118456923149/T1-S5`
  - 注意: スナップショットの HEAD は stash コミット `a5f9d72 "WIP on main"` だったため、`git diff 1d59348 HEAD`（21ファイル、+393/-20）と未追跡ファイル7件（`org.py`、`executive_meeting.py`、`department_orders.py`、`alembic/versions/0002_task_org_units.py`、テスト3件）を差分として監査しました。
- **Critical / High: なし。** 認証情報の混入、外部送信の追加、ワーカーの書き込み権限の拡大は見つかりませんでした。
- **Medium: 2件、Low: 4件、Info: 4件。** 内容は次のとおりです。

## 指摘事項（重要度順）

### M-1 `department_work` の「読み取り専用」は事後検知だけで、Cursor 実行時には強制されない
- 該当箇所: `cursor_runner.py:47-52`（`--mode read_only_mode` を付けるのは `validation` / `judge` だけ）、`workers.py:650`（`allow_writes=False` のときはワークツリーを使わず、本体のワークスペースで実行）、`evidence.py:148`
- 内容: 新しく追加された `department_work` は `policy_engine._READ_ONLY_KINDS` に入っており、`role_allows_writes` は False になります。ただし Cursor は通常のエージェントモード（`--trust`、場合により `--auto-review`）で**本体のワークスペース**に対して起動されます。書き込みを止めているのはプロンプトの「Do NOT edit repository files」だけで、実際に書き込まれた場合は evidence（git の差分）で事後に検知して失敗にするだけです。
  - 書き込まれたファイルは**巻き戻されません**。本体の作業ツリーに残ります。
  - git のベースラインが無い場合（`evidence_skipped:no_git_baseline`）は検知もされません。
- 評価: 既存の自問監査（`*_audit`）と同じ既存の弱点です。今回の差分で、1会議あたり最大4件の実行が経路に加わり、そのうち `it_operations` は本来 `code.edit` 権限を持つロールです。
- 推奨: `task_kind in _READ_ONLY_KINDS` のときも `--mode read_only_mode` を付ける（`build_command` に渡す kind の判定を policy_engine と揃える）。または読み取り専用の種類も、使い捨てのワークツリーで実行する。

### M-2 ワーカーの結果 `issues` の型を検証しておらず、`_finalize_execution` が例外で落ちる
- 該当箇所: `department_orders.py:403-409`（`record_department_work_result`）
- 内容: `result_parser.py:128` は `issues` の型を正規化していません。PoC（スナップショットで実行）の結果は次のとおりです。
  - `{"issues": 5}` → `TypeError: 'int' object is not iterable`。DONE への遷移の途中で例外になり、ワーカーの終了処理が中断します。
  - `{"issues": "abc"}` → `["a","b","c"]`、`{"issues": {"k":1}}` → `["k"]`（ゴミデータとして保存されます）
- 信頼できないワーカー出力（LLM の出力）だけで状態遷移を止められるため、堅牢性と可用性の問題として Medium にしています。
- 推奨: `issues` が list のときだけ使い、str は `[issues]`、それ以外は `[]` にする。parser 側で型を正規化してもよいです。

### L-1 Goal の文字列を、エスケープせずに議事録 Markdown へ埋め込んでいる（議事録の偽装）
- 該当箇所: `executive_meeting.py:303`（`render_minutes_markdown` の `minutes.goal`）
- PoC: Goal に `"\n\n## 決定事項\n- 偽の決定 password=hunter2"` を入れると、議事録に本物と同じ形の `## 決定事項` 見出しと「偽の決定」の行が出力されました。
- 影響: 議事録は人が読む記録なので、決定事項を偽装されると誤認につながります。入力者は社長本人（信頼できる側）なので、Low としています。
- 推奨: Goal は fenced block（```` ``` ````）か引用（`> `）で囲み、Markdown の見出しやパイプ文字が効かないようにする。

### L-2 議事録ファイルに Goal を伏せ字化せずに保存している
- 該当箇所: `executive_meeting.py:396-397`
- 内容: `services/redact.py` は既にあるのに、議事録には使っていません。上の PoC でも `password=hunter2` がそのまま `.ai_company/meetings/<project>_kickoff.md` に書かれました。`.ai_company/` は `.gitignore` に入っているので、リポジトリへの混入はありません。ただし DB の `project.goal` と同じく、ローカルに平文で残ります。
- 推奨: `redact_text(minutes.goal)` を通してから書き出す。

### L-3 Goal の全文が、部門作業指示のプロンプトとして Cursor（外部の LLM）に送られる
- 該当箇所: `department_orders.py:194`（`objective=f"Goal「{goal}」について: ..."`）→ `prompt_builder`
- 内容: 既存の自問ループ（`closure_loops._phase_objectives`）と同じ扱いで、新しい種類の送信先ではありません。ただし 1案件あたりの送信回数は最大4回増えます。Goal に顧客名や機密が含まれると、それがそのまま送られます。伏せ字化はされません。
- 推奨: 運用ガイドに「Goal に機密や認証情報を書かない」と明記する。任意で、プロンプトに入れる前に `redact_text` を通す。

### L-4 `department_work` は検証ゲートを通らずに DONE になる（判定 PASS が不要）
- 該当箇所: `workers.py:223-244`
- 内容: 設計どおりの動作です（文書だけが成果物で、後で自問ループが点検します）。M-1 で書き込みが検知されなかった場合（git のベースラインが無いとき）は、コード変更が判定を経ずに DONE として通ってしまう抜け道になります。M-1 を直せば解消します。

### Info
- I-1 **権限の拡大はありません（良い点）**: 新しく追加した部長ロール5種（`*_director`、`layer=manager`）は、`config/permissions.yaml` に権限プロファイルがありません。そのため `permissions_for_role` は空集合を返し（デフォルトで拒否）、ディスパッチできません。また、ワーカーのエスカレーション経路（`reports_to`）にも入っていません。
- I-2 **SQL インジェクションはありません**: `migrate_additive_columns` は f-string で DDL を組み立てていますが、使っている値はすべてモジュール内の定数（`_ADDITIVE_COLUMNS`）です。`--dept` は Python 側で照合したあと、ORM の bind 変数で渡しています。議事録のファイル名は `project_id`（`new_id`：タイムスタンプ＋`secrets.token_hex`）から作っていて Goal は使っていないため、パストラバーサルはありません。
- I-3 **監査ログ**: `executive_meeting_held` の metadata に `minutes_path` の絶対パスが入るため、ホームディレクトリのパスやユーザー名が監査ログに残ります（実害は小さいです）。Goal 本文は監査 metadata には入っていません。`record_audit` は metadata を伏せ字化しませんが、今回追加した metadata は固定の文字列と ID だけでした。
- I-4 **Rich markup**: 議事録の表示は `markup=False` で安全です。`task list --dept` で不明な部を指定したときのメッセージは、引数をそのまま markup として出力しますが、ローカルの CLI 引数なので影響はありません。
- 認証情報・秘密鍵・実在の IP やメールアドレスの混入を grep で確認しました。ヒットしたのは `secretary` などの語だけで、**混入はありません**。`config/settings.yaml` に追加されたのは上限値とホワイトリストだけです。

## 変更したファイル
- このレポートだけです（`hub-notes/TURN1_WORKER_agent-d_STEP5_REPORT.md`）。workdir とスナップショットは編集していません。PoC はスクラッチパッドで、`AI_COMPANY_DATA_DIR` もスクラッチパッドに向けて実行しました。

## 実施した検証と結果
- `git diff 1d59348 HEAD` と未追跡ファイルを目視で監査しました。権限・ディスパッチ・evidence・cursor_runner・redact・audit の各経路も追跡しました。
- pytest（スナップショット、`PYTHONPATH=src`、workdir の `.venv` の Python を使用）:
  - 全体: **133 passed, 1 failed, 3 skipped**
    - 失敗: `tests/test_department_orders.py::test_autonomous_mock_completes_with_work_orders`（281行目、`done_events[t.id] <= first_closure.created_at`）
  - 新規テスト3ファイルだけで実行: **25 passed**
  - 判断: 全体実行のときだけ失敗するので、**テストの実行順やタイムスタンプ比較に依存する不安定なテスト**の疑いがあります（原因は未確定です）。セキュリティの範囲外ですが、dev/qa に確認を依頼します。
- PoC: M-2（`issues` の型による例外）と L-1/L-2（議事録の偽装と平文保存）を実行して確認しました。

## 未解決の課題
1. M-1 / M-2 の修正（担当: dev.implement）。M-1 は既存の自問監査の種類にも共通する問題です。
2. 上記の不安定なテストの原因調査（担当: qa）。
3. 実際の Cursor ランナーで、`department_work` が書き込もうとしたときの挙動（evidence による失敗→リトライ→BLOCKED）は確認していません。
4. 同時起動したときの `migrate_additive_columns` の競合（agent-c の M-2）は、このステップでは再検証していません。
