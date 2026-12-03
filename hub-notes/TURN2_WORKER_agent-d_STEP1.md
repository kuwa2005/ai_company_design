# Turn 2 worker `agent-d` step 1
ROLE: qa.review
MODE: read

(report: TURN2_WORKER_agent-d_STEP1_REPORT.md)
# TURN2 STEP1 REPORT — agent-d / ROLE `qa.review` / MODE `read`

## 結果（要約）

- 対象: スナップショット `/tmp/herdr-turns-snapshots/118456923149/T2-S1`
  - HEAD は stash コミット `91f9db0 "WIP on main"` でした。そのため `git diff 1d59348 HEAD`（28ファイル、+702/-24）と、未追跡のファイル10件（`org.py`、`executive_meeting.py`、`department_orders.py`、`alembic/versions/0002_task_org_units.py`、テスト6件）を T1 の成果として通しでレビューしました。
- **ブロッカー（Critical/High）: なし。** pytest、ruff、mypy はすべて成功しました。
- T1 の監査指摘の状況:

| ID | 内容 | 状況 |
|---|---|---|
| M-1 | read-only kind の Cursor 実行が書き込み可能 | **対応済み**。`policy_engine.is_read_only_kind` を共通化し、`cursor_runner.build_cursor_command` が `--mode read_only_mode` を付けるようになった（`replan` は従来どおり `plan`）。テストあり |
| M-2 | `issues` の型が不正だと例外になる | **対応済み**。`result_parser.normalize_issues` を追加し、parser と `record_department_work_result` の両方で使う。テストあり |
| L-1 | Goal の Markdown で議事録が偽装できる | **対応済み**。`quote_goal_block` で、中身より長い fence を使って囲む。PoC でも閉じられないことを確認 |
| L-2 | 議事録が平文で保存される | **一部対応**。`redact_text` を通すようになった。ただし日本語のキーなどは素通りする（下の R-3） |
| L-3 | Goal の全文が Cursor（外部 LLM）に送られる | **未対応**（R-4） |
| L-4 | `department_work` が検証ゲートなしで DONE になる | **リスク低減**。M-1 で実行時の書き込みを禁止したため。設計上の判断として残っている（R-5） |
| agent-c M-1/M-2/M-3 | backfill の条件、ALTER の競合、会議と DB の部/課のずれ | **対応済み**。テストあり（`test_migration_paths.py`） |

## 指摘（重要度順）

### Medium

**R-1 自問監査系もすべて Cursor の `ask` モードで動くようになった。挙動の変更が大きく、実ランナーでは未検証**
- `src/ai_company/services/cursor_runner.py:51`
- M-1 の修正で、`department_work` だけでなく `still_needed`、`project_health`、`test_audit`、`quality_audit` などの自問監査もすべて `read_only_mode`（既定は `ask`）で起動されるようになりました。これまでは agent モードで、`--auto-review` も付いていました。
- 懸念点
  - (a) `test_auditor` は権限プロファイルに `test.execute` を持っていますが、`ask` モードではシェルを実行できない可能性が高く、「テストを実行して妥当性を見る」監査ができなくなります。いまのプロンプト（`prompts/test_auditor.md`）には実行の指示がないため、影響は小さい見込みです。
  - (b) `ask` モードでも、`--output-format` の構造化 JSON が安定して返るかを確認できていません。validation と judge では従来から使っているので、おそらく問題はありません。
- 推奨: 実際の Cursor で、自問の種類を1つと `department_work` を1回ずつ動かして確認する。テストの実行が必要な監査を残すなら、その種類だけ別のモード（またはワークツリー）で動かす。

**R-2 `migrate_additive_columns` が競合時に無視する例外が SQLite 前提になっている**
- `src/ai_company/db/__init__.py`（`except OperationalError` と `_is_duplicate_column_error`）
- `init_db` は DB の URL を区別せずに `migrate_additive_columns` を呼びます。PostgreSQL では、カラムの重複は `ProgrammingError`（DuplicateColumn）として返るため捕捉されません。同時に起動すると、片方の起動が例外で失敗します。
- 単独で起動する場合は影響がありません。PostgreSQL 向けのテストはスキップされています。推奨: `(OperationalError, ProgrammingError)` を捕捉する。PostgreSQL では `ADD COLUMN IF NOT EXISTS` を使ってもよいです。

### Low

**R-3 伏せ字のパターンが英語の `key=value` 形式だけ**
- `src/ai_company/services/redact.py` と `executive_meeting.quote_goal_block`
- PoC の結果: `password=abc` は `***` になりました。一方、`パスワード: hunter2` と `PASSWORD hunter3`（区切り文字なし）は**平文のまま**議事録に残りました。日本語で入力する前提の製品なので、主な入力が漏れることになります。
- 推奨: `パスワード|暗証番号|APIキー|トークン|秘密鍵` などの日本語キーと、区切りが空白だけの形を伏せ字パターンに加える（ログや結果 JSON にも同じように効きます）。

**R-4（L-3 の続き）Goal の全文を伏せ字にせずプロンプトへ渡している**
- `department_orders._from_template`：`objective=f"Goal「{goal}」..."` の部分です。`closure_loops` も同じ作りです。
- 議事録は伏せ字にしたのに、DB の `project.goal` と `task.objective`、Cursor への送信は平文のままで、扱いが一貫していません。推奨: プロンプトを組み立てる時点で `redact_text` を通す。少なくとも、使用説明書に「Goal に機密や認証情報を書かない」と明記する。

**R-5（L-4 の続き）`department_work` の成果を誰も判定しない**
- `workers.py` の `department_work` 分岐
- 結果が `status=completed` なら、中身が空（`summary=""`）でも DONE になります。後で自問ループが点検する設計ですが、その自問ループは成果（`constraints.work_order_summary`）を入力として受け取っていません。点検できているかは未確認です。
- 推奨: summary が空なら失敗としてリトライする。closure の prompt に、同じ案件の work order の summary を渡す。

**R-6 `department_work` が BLOCKED になったときの行き先が実装マネージャー**
- 前回からの持ち越しです（agent-g の未解決事項3）。法務や営業の文書作業が失敗すると、エスカレーション先が engineering_manager になります。組織の考え方（部長が統括する）とずれています。

### Info

- **I-1** `apply_plan` は会議の決定を `task_title` をキーにして引き当てます。計画に同じタイトルが2件あると、後の方の決定で上書きされます。`understand_goal` が同じタイトルを出さない前提で動いています。
- **I-2** `quote_goal_block` は `\r\n` を正規化しています。fence の長さは中身にある最長のバッククォート列より1つ長くしており、PoC で fence が破れないことを確認しました。
- **I-3** agent-e が設計した「部長 Worker が HeadBrief を返す」仕組みはまだ実装されていません。会議の発言は固定のテンプレートで、部長が実際に審議するわけではありません。コンセプト（重役会議）を実現するうえで、最大の残課題です。
- **I-4** 文書（`07_DATA_MODEL.md`、`03_SECRETARY_AGENT.md`、`README.md`、`概要.md`、使用説明書）は更新されていました。前回の未解決事項 T13 は解消しています。

## 変更したファイル
- このレポートだけです（`hub-notes/TURN2_WORKER_agent-d_STEP1_REPORT.md`）。workdir とスナップショットは編集していません。

## 実施した検証と結果（スナップショットで実行。`PYTHONPATH=src`、`AI_COMPANY_DATA_DIR` はスクラッチパッドを指定）
- `pytest tests`: **178 passed, 3 skipped**（66秒）
  - 前回不安定だった `test_autonomous_mock_completes_with_work_orders` も、今回は成功しました。1回しか実行していないので、不安定さが解消したかは断定できません。
- `ruff check src tests`: All checks passed!
- `mypy src`: Success（44ファイル）
- PoC: `quote_goal_block` に fence の破壊、見出しの偽装、日本語と英語の秘密情報を入れて試しました。fence は破れず、英語の `password=` は伏せ字になりました。日本語キーと区切りなしの形は伏せ字になりませんでした（R-3）。

## 未解決の課題
1. R-1: 実際の Cursor ランナーで、`ask` モードの自問監査と `department_work` を確認する（未実施）。
2. R-2〜R-6 の対応方針を決める。修正の優先度は R-3 → R-1 → R-2 を推奨します。
3. HeadBrief（部長による実際の審議）の実装の要否（I-3）。
4. CLI の E2E（`start --no-meeting`、`--all-departments`、`task list --dept`）を手動で確認していません。
5. コミットはしていません。
