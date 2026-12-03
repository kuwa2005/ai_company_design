# Turn 4 worker `agent-b` step 1
ROLE: sec.audit
MODE: read

(report: TURN4_WORKER_agent-b_STEP1_REPORT.md)
# TURN4 agent-b STEP1 レポート（ROLE: sec.audit / MODE: read）— 1d59348 からの全差分の最終監査

## 結果（要約）
| 観点 | 判定 |
|---|---|
| 認証情報の混入 | **なし**。ヒットしたのはテスト用のダミー値（`sk-abcdef…`、`hunter2`、`s3cr3tvalue123`、PEM 断片）と、伏せ字用の正規表現だけ。実在の IP、メールアドレス、社名、個人名も無し。`.gitignore` の対象に DB や .env などの実データも無し |
| `config/permissions.yaml` / `config/budget.yaml` | **1d59348 から無変更**（`git diff 1d59348 --quiet` で確認。未追跡の差し替えも無し） |
| 権限の拡大 | **なし**。差分はすべて、権限を据え置くか絞る方向（下記） |
| 品質ゲート | pytest **357 passed, 3 skipped** / ruff All checks passed / mypy Success（46ファイル）（スナップショットのコピーで実行） |
| 未対応の指摘 | Medium 3 / Low 4 / 社長の判断待ち 3（一覧は下） |

## 監査の範囲
- 基準：`1d59348`。スナップショットの HEAD は stash コミット（`02ec246 WIP on main`）なので、**作業ツリーと 1d59348 の差分**と**未追跡ファイル**を対象にしました（hub-notes は除く）。
- 対象：追跡済みのファイル35本（+2265 / −92）と、未追跡のファイル33本（新規モジュール `org.py` / `executive_meeting.py` / `department_orders.py` / `head_briefs.py` / `decisions.py`、alembic `0002`、部長の prompts 4本、テスト23本）。合計68ファイル。

## 権限まわりの確認結果（拡大なし）
| 変更 | 判定 |
|---|---|
| `policy_engine._READ_ONLY_KINDS` に `department_work` / `head_brief` を追加、`infer_dispatch_action` が `code.read` を返す | 読み取り専用の範囲を広げただけ（縮小方向） |
| `cursor_runner`：`--mode <read_only>` を validation/judge だけでなく、`is_read_only_kind` の全種別（自問監査、部門作業、部長所見）に適用 | **強化**。以前は自問監査がプロンプトでしか縛られていなかった |
| `roles.py` に部長5ロール（layer=manager、reports_to=human_owner）を追加 | `permissions.yaml` にプロファイルが無いので、**Policy が dispatch を拒否する**（部長所見はテンプレートにフォールバック）。どのロールの `reports_to` の経路にも入っていない |
| `settings.yaml` に `role_capacity` の部長枠、`meeting_resolutions`、`executive_meeting.head_llm`（既定 false） | 上限値と機能フラグだけで、権限の定義は無い |
| `closure_loops.apply_closure_result`：監査 LLM の `proposed_tasks` は、ロールを `GAP_FIX_ROLES`（開発部の実装3ロール）に強制、最大5件、risk は critical → high に上限、本文は1行化・伏せ字化 | **強化**（TURN2 の H-1 で挙げた多重防御が入った） |
| `decisions`：社長の回答による改訂タスクは、元のロールのまま `kind=department_work`（読み取り専用）で起票 | 拡大なし |
| `db/__init__.migrate_additive_columns` の f-string による DDL | 表名と列名は定数辞書からだけ取る（外部入力なし） |

## 未対応の指摘（残りの一覧）

### Medium
1. **R-4 Goal の全文が、伏せ字なしで外部 LLM（Cursor）のプロンプトに入る**（TURN2 の agent-d R-4 → 未対応）
   - `department_orders.py:196`（`Goal「{goal}」について…`）、`closure_loops.py:161〜239`（自問監査11種の objective）、`prompt_builder.py:276`（部長所見の `Goal:` 行）、それに各タスクの `Constraints` の JSON（`goal`）。
   - 議事録と表示は伏せ字にしていますが、送信経路だけ平文で、扱いが一貫していません。社長が Goal に認証情報や顧客情報を書くと、そのまま外部に送られます。
   - 対応案：プロンプトを組み立てる時点（`build_task_prompt`）で、`redact_text` を objective と constraints にまとめて適用する。あわせて、使用説明書に「Goal に機密を書かない」と明記する。
2. **M-1 の残り：`approval list`（対話モード）が、タスク title の `[/]` で MarkupError になる**
   - `approval_flow.describe_approval_prompt` の `対象タスク: …「{title}」` が escape されずに、`console.print`（markup 有効）に渡されます。
   - title は、監査 LLM の提案（1行化・伏せ字化されているが escape されていない）や、部長の Work Order から来ます。
   - **PoC**：title `監査是正 [/] 対応` → `MarkupError: closing tag '[/]' … has nothing to close`（スナップショットのコピーで確認）。社長の承認画面が使えなくなります。
   - 対応案：`describe_approval_prompt` と `choice_result_message` の動的な値を `rich.markup.escape` に通す（`approval list` の表のほうは escape 済み）。
3. **T1-S6 の二次被害：並列 mock スレッドで例外が出ると、Worker の枠が漏れて案件が止まる**（未対応）
   - `scheduler.run_once` の mock バッチは、`job.ok=False` のときに `release_lease` するだけで、Worker の終了処理、予約予算の解放、タスクを再試行に戻す処理をしません。
   - ID 衝突は TURN2 で直したので頻度は下がりましたが、ほかの例外（DB のロックなど）では起こり得ます。セキュリティではなく可用性の問題です。

### Low
4. **伏せ字の漏れ：`postgresql://user:pass@host/db` が伏せ字にならない**
   - パターンが `(postgres|mysql|mongodb)://` なので、`postgresql://` に一致しません（`mysql://` は伏せ字になることを確認）。`redis://`、`amqp://` なども対象外です。
   - 対応案：`(postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://` にするか、`scheme://user:pass@` の一般形で判定する。
5. **ほかの parser のエラー文字列が、LLM の値を伏せ字なしで返す**
   - `result_parser.py:122/182/240/267/270`（`invalid_status:{status}`、`invalid_verdict:{verdict}`、`invalid_decision:{decision}`）。部長所見の parser は `_err_val` で対応済みですが、reviewer / judge / supervisor の経路は未対応で、監査ログに残り得ます。`_err_val` を通すだけで直ります。
6. **伏せ字化の前から DB に平文で保存されている constraints は、さかのぼって伏せ字にしていない**（agent-d が T2 で報告済み）。既存の DB を引き継ぐ場合の注意点です。
7. **自問監査の提案の objective は改行を残す**（agent-a T3 の注記）。このタスク自身のプロンプトでは複数行の指示になります。ほかのプロンプトに引用するときは、`single_line` にするか、行ごとに引用記号を付ける必要があります（今は title だけが引用されるので問題は無い）。

### 社長の判断待ち（セキュリティに関係するもの）
8. 部長の権限プロファイル（読み取り専用）を `permissions.yaml` に追加するか。追加すると、head_llm を有効にしたときに部長 LLM が動き、Goal（R-4）が部長のプロンプトにも送られます。追加する場合は、R-4 を先に直すことを推奨します。
9. 部門成果物をファイルとして書き込むか（`docs/<部>/` への書き込み権限の追加）。追加する場合は、allowed_paths の制限と、読み取り専用の種別との整合を、設計してから入れる必要があります。
10. hourly `max_runs` 40 → 60 にするか（暴走防止の上限。セキュリティへの影響は小さい）。

### 確認済み（対応済みの主な指摘）
- TURN2 の H-1（title の改行でデータ枠を抜ける）、M-1（`status` / `task list` のマークアップ）、M-2（議事録の行の偽装）、L-1（部長所見の parser のエラー文字列）、L-2（部長の出力を伏せ字で保存）、L-3（DOC_RULE）、R-2（PostgreSQL の DuplicateColumn）、R-3（日本語のキーの伏せ字）、ID 衝突（64bit 化）。
- 伏せ字の境界（agent-e の L-1 / L-2）：`access_key=` / `secret_key:` / `aws_secret_access_key=` / `client_secret=` / `暗証番号は1234` / `PIN 1234` / `パスワードはhunter2です` は、すべて伏せ字になることを確認しました。

## 変更したファイル
- このレポートだけです（`hub-notes/TURN4_WORKER_agent-b_STEP1_REPORT.md`）。workdir とスナップショットは編集していません。
- スナップショットは、開始時にスクラッチ領域へコピーしました（`/tmp/claude-1000/-home-ubuntu-workspace-ai-company-design/90c03188-fee4-4b99-81bf-3a5e07fe4ca1/scratchpad/t4s1/snap`）。テスト、PoC、grep はコピーの上で実行しました。

## 実施した検証と結果
| 実行 | 結果 |
|---|---|
| `git diff --quiet 1d59348 -- config/permissions.yaml config/budget.yaml` と `git status -- config/` | 無変更 |
| 追加行（追跡済みの差分の `+` 行）と未追跡ファイルの全文に対して、AKIA / ghp_ / xox / sk- / PRIVATE KEY / IPv4 / メールアドレス / 社名・個人名を grep | テスト用のダミーと正規表現だけ |
| `git status --ignored`（キャッシュ以外） | 該当なし |
| 権限関連の差分の目視（policy_engine、cursor_runner、roles、enums、settings、closure_loops、decisions、workers、db） | 上の表のとおり |
| `cli.py` の markup が有効な `console.print` を機械的に抽出し、動的な値を確認 | 大半は escape 済みか、値が固定。`approval_flow` の対話プロンプトだけ未対応（PoC で再現） |
| `redact_text` の境界ケース9件 | `postgresql://` だけ漏れる |
| `pytest -q`（コピー、`PYTHONPATH=src`） | **357 passed, 3 skipped**（183秒） |
| `ruff check --no-cache src tests` / `mypy src` | All checks passed / Success（46ファイル） |

## 未解決の課題
1. 上の Medium 1〜3 と Low 4〜5 の修正（担当: dev）。優先度は R-4 → approval の escape → postgresql の伏せ字 → parser の `_err_val` → mock スレッドの後始末。
2. 社長の判断待ち（8〜10）。
3. 実際の Cursor ランナーでの読み取り専用モード（`--mode ask`）の実効性と、PostgreSQL での移行は、どのステップでも実機では確認していません。
4. コミットはしていません。
