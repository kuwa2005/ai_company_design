# Turn 1 worker `agent-d` step 5
ROLE: sec.audit
MODE: read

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
