# Turn 2 wave step 5 (mixed)
workers: agent-a, agent-d, agent-e
schedule: serial(write): agent-a → agent-d | parallel(read): agent-e

## `agent-a` ROLE `dev.bugfix` MODE `write`

(report: TURN2_WORKER_agent-a_STEP5_REPORT.md)
# TURN2 STEP5 REPORT — agent-a（ROLE: dev.bugfix / MODE: write）

## 結果

`hub-notes/TURN2_WORKER_agent-b_STEP4_REPORT.md` の H-1、M-1、M-2 を最小限の変更で修正し、テストを追加しました。pytest / ruff / mypy はすべて通っています。コミットはしていません。

| 指摘 | 修正 |
|---|---|
| **H-1** 部長の title の改行で、自問監査プロンプトのデータ枠を抜けられる | (1) `services/redact.py` に `single_line()` を追加。制御文字（`\x00-\x1f`、`\x7f-\x9f`、ESC、U+2028/2029）を空白に置き換え、空白を1つに詰める。<br>(2) `parse_head_brief_result` で、Work Order の `title` / `objective` / `acceptance_criteria` / `depends_on_titles` を `single_line` に通す。<br>(3) `prompt_builder._department_work_context` では、title を `single_line(redact_text(...))[:120]` にしたうえで、**引用の中**（`    > title: …`）に入れる。これで、修正前に起票済みの改行入り title も枠の外に出ない。key も1行にする。<br>(4) `_head_brief_context` の「Existing tasks」の各 title も1行にする |
| **M-1** `status` などで rich のマークアップを注入できる | `human_summary` の「会議の確認事項」の行を `rich.markup.escape()` で表示する。`_all_meeting_questions` は、空白の正規化から `single_line` に変えた（ESC などを除去）。`task list` の Title 列は `escape(single_line(t.title))` にした |
| **M-2** 議事録の statement 行で「起票」行を偽装できる | `_append_heads_minutes` の statement 行に、固定の接頭辞 `- 発言: ` を付けた。`_md_inline` も `single_line` を使うようにし、ESC などの制御文字を除去する |

## 変更ファイル

- `src/ai_company/services/redact.py`：`single_line()` を追加
- `src/ai_company/services/result_parser.py`：H-1 (2)
- `src/ai_company/services/prompt_builder.py`：H-1 (3)(4)
- `src/ai_company/services/secretary.py`：M-1（escape と single_line）
- `src/ai_company/cli.py`：M-1（`task list` の Title 列）
- `src/ai_company/services/head_briefs.py`：M-2（`- 発言: ` の接頭辞、`_md_inline` の制御文字除去）
- 新規 `tests/test_injection_minutes_and_markup.py`（6件）
  - `single_line` の動作
  - H-1：parser で1行になる。PoC と同じ改行・`SYSTEM:`・ESC 入りの title が、自問監査のプロンプトで独立した行にならず、`    > title:` の引用の中に収まる（修正前に保存された生の改行 title でも同じ）
  - M-1：PoC と同じ `[/]`・`[link=…]`・ESC 入りの確認事項でも、`ai-company status` が終了コード 0 で、文字どおりに表示される。`task list` も `[/]` や ESC 入りの title で落ちない
  - M-2：statement `- 起票: legal.fake…` を入れても、`- 起票:` で始まる行は本物の1行だけになる

## 検証（実施したもの）

- `pytest tests/test_injection_minutes_and_markup.py` → 6 passed
- 修正が効いていることの確認：M-1 の escape を外すと status のテストが失敗し、M-2 の接頭辞を外すと議事録のテストが失敗することを確かめた（どちらも元に戻し済み）
- `.venv/bin/python -m pytest -q`（全体）→ **263 passed, 3 skipped**
- `.venv/bin/ruff check src tests` → All checks passed
- `.venv/bin/mypy src` → Success（45ファイル）

## 残課題・注意点

1. H-1 の修正案 3（既存の問題：`closure_loops.apply_closure_result` が `proposed_tasks` の `role_required` を検証せずに実装タスクとして起票する）は、最小修正の範囲外なので手を付けていません。データ枠を抜けられなくなったので H-1 の経路は塞がっていますが、別の経路で監査 LLM が誘導された場合に備える多重防御として、次の候補です。
2. M-1 の対策は、確認事項の行と `task list` の title だけです。`human_summary` のほかの行（タスクのタイトルが出る箇所など）や、`ask` / `debug` の出力に Worker の文字列が rich のマークアップとして解釈される箇所が残っていないかは、全体を調べていません。根本対策としては、表示時に `markup=False` にするか、すべての動的値を escape する方針を決める必要があります。
3. `escape` した確認事項を rich を使わない経路（autonomous の summaries など）で見ると、`\[` のようにバックスラッシュが付いて見えることがあります（見た目だけの問題）。
4. L-1、L-2、L-3 は指示の範囲外のため未対応です。
5. 実 Cursor ランナーでの確認はしていません（head_llm は既定でオフ）。

## `agent-d` ROLE `dev.bugfix` MODE `write`

(report: TURN2_WORKER_agent-d_STEP5_REPORT.md)
# TURN2 STEP5 REPORT — agent-d / ROLE `dev.bugfix` / MODE `write`

## 結果
agent-b の T2-S4 監査レポートの **L-1 / L-2 / L-3** を、最小限の修正で対応しました。テストを追加し、全体のテスト・ruff・mypy はすべて成功しています。コミットはしていません。

### L-1 parser のエラー文字列に含まれる LLM の値 → 伏せ字化
- `result_parser.py`：`_err_val()` を追加しました。処理は `redact_text`、`single_line`、40文字での切り詰めの順です。
- `parse_head_brief_result` の `invalid_status:` / `invalid_decider:` / `invalid_work_order_key:` では、値をこの関数に通してからエラー文字列に入れます。
- `head_briefs.fallback_head_brief`：念のため、ここでも reason を `redact_text(...)[:300]` に通します。そのうえで `constraints.fallback_reason`、議事録、監査 metadata（DB と `audit.jsonl`）に保存します。経路を問わず、出口の1か所で伏せ字にするためです。

### L-2 部長の出力・部門作業の結果を、保存の時点で伏せ字化
- `head_briefs.apply_head_brief`：`head_statement` は `redact_text` に、`head_open_questions` と `head_handoff_requests` は `redact_obj` に通してから `task.constraints` に保存します（構造は保ちます）。
- `department_orders.record_department_work_result`：`work_order_summary` と `work_order_issues` の各項目を `redact_text` に通してから保存します。読み出す側の伏せ字化はそのまま残しています（二重の防御）。

### L-3 部長が作った Work Order にも「文書のみ」のルールを付ける
- `department_orders._DOC_RULE` を公開名 `DOC_RULE` に改名しました（参照しているのは同じファイル内だけです）。
- `head_briefs.validate_head_brief`：部長の `objective` の末尾に、必ず `\n{DOC_RULE}` を付けます。テンプレートから作る Work Order と同じ扱いになります。

## 変更したファイル
- `src/ai_company/services/result_parser.py`（L-1）
- `src/ai_company/services/head_briefs.py`（L-1・L-2・L-3。redact のインポートを追加）
- `src/ai_company/services/department_orders.py`（L-2・L-3。`DOC_RULE` への改名と redact のインポート）
- `tests/test_head_brief_redaction.py`（新規、5件）
  - `test_parser_errors_redact_and_shorten_llm_values`：key / decider に入れた秘密情報がエラーに出ないこと。改行が無いこと。長さの上限
  - `test_fallback_reason_is_redacted_in_db_and_audit`：agent-b の PoC と同じ入力で、constraints・監査イベント・`audit.jsonl` に平文が残らないこと
  - `test_head_output_is_stored_redacted`：statement、open_questions、handoff_requests が伏せ字で保存され、構造（decider・部 id）は保たれること
  - `test_department_work_result_is_stored_redacted`：summary と issues が伏せ字で保存されること
  - `test_head_orders_carry_document_only_rule`：部長の objective の末尾に `DOC_RULE` が付くこと

## 実施した検証と結果（workdir、`.venv`）
- `pytest tests/test_head_brief_redaction.py`：5 passed
- `pytest tests/test_head_briefs.py tests/test_head_brief_caps_and_minutes.py tests/test_department_orders.py tests/test_result_parser.py`：47 passed（既存のアサーション `invalid_work_order_key:Legal-X` などは変わっていません）
- `pytest`（全体）：**268 passed, 3 skipped**（106秒）
- `ruff check src tests`：All checks passed!（修正中に出た import の並び順と行の長さの指摘は直しました）
- `mypy src`：Success（45ファイル）

## 未解決の課題
1. agent-b の H-1（title の改行が自問監査のプロンプトに出る）、M-1（`status` の Rich markup と制御文字）、M-2（議事録の statement 行の偽装）は、このステップの範囲外です。M-2 は前のステップの `_md_inline` で改行と `#` を潰していますが、行頭の `-` の偽装への対策（接頭辞を付けるか、エスケープするか）は確認していません。
2. 伏せ字化は `redact.py` のパターンに依存します（パターンに合わない秘密情報は残ります）。
3. 部長の objective は parser で600文字に切り詰めたあとに `DOC_RULE` を足すので、最終的な objective は最大で約660文字になります。
4. 既存の DB に、すでに平文で保存されている constraints をさかのぼって伏せ字にはしていません。
5. 実際の Cursor ランナーでの確認はしていません。

## `agent-e` ROLE `design.architecture` MODE `read`

(report: TURN2_WORKER_agent-e_STEP5_REPORT.md)
# TURN2 STEP5 REPORT — agent-e（ROLE: design.architecture / MODE: read）

対象スナップショット: `/tmp/herdr-turns-snapshots/118456923149/T2-S5`
**今回は編集していません**（書いたのはこのレポートだけです）。

3つの増分を設計しました。(2) と (3) は、どちらも「失敗したタスクを誰に上げるか」を **タスク単位で決める** 共通部品（`supervisor_for_task`）を必要とします。そのため、この共通部品を最初に作る順番を推奨します。

---

## 0. 確認した現状（コードで確認済み）

| # | 事実 | 根拠 |
|---|---|---|
| F1 | 社長の回答（`decide`）は監査イベント `meeting_question_resolved`（metadata は number / question / 伏せ字化した answer）として記録されるだけ。プロンプトにも計画にも使われていない | `secretary.py:669-741`、`prompt_builder.py` に参照なし |
| F2 | 確認事項は**文字列**で、会議の確認事項（`executive_meeting.py:269-275`）と部長所見の `head_open_questions` を毎回組み立て直している。部の id は持っていない（文頭の部名だけ） | `secretary._all_meeting_questions:608` |
| F3 | 部門作業の成果要約は、自問監査のプロンプトに「DATA」として、伏せ字化・引用・切り詰めをして渡している。社長の回答にも同じ形が使える | `prompt_builder._department_work_context:264` |
| F4 | 計画の雛形では、設計2件（Goal分解・アーキテクチャ）、E2E、デモがすべて `coding_worker` | `secretary._generic_decompose_skeleton` |
| F5 | 設計課の担当は `("coding_worker",)` だけ。検証課の担当は `("test_reviewer","edge_case_reviewer")` で、課長は `engineering_manager` | `org.py:76-96` |
| F6 | `test_reviewer` は `layer=specialist`、`reports_to="judge"`。権限は `*_reviewer` の別名で `validation_reviewer`（code.read / test.execute / validation.report）。**code.edit を持たない** | `roles.py:122`、`policy_engine.permissions_for_role:80-97`、`permissions.yaml` |
| F7 | 実装系の kind は `infer_dispatch_action` が `code.edit` を要求する。そのため、今のまま E2E を `test_reviewer` に渡すと**ポリシーで拒否される** | `policy_engine.py:113-134` |
| F8 | 上申先は `supervisor_of(role)`（`reports_to`）だけで決まる。部門作業の担当（sales / customer_success / compliance_auditor / product_planner / maintenance）の上司は `secretary`。`it_operations` だけは `technical_director` | `roles.py`、`escalation.py:277` |
| F9 | 上司の判断（replan）が RETRY / REASSIGN を返すと、**kind=`repair`（実装系）の修理タスク**が作られる。部門作業が失敗したときもそうなるため、修理タスクは「読み取り専用でない・検証ゲートに入る・文書タスクなのに code.edit を要求する」状態になる（**既存の穴**） | `workers.py:290-340`、`validation.is_implementation_task` |
| F10 | REASSIGN で別のロールに振れるのは `layer=="worker"` だけ | `workers.py:311-313` |
| F11 | 部長ロール（sales/marketing/legal/operations_director）は `role_capacity` とプロンプトはあるが、`permissions.yaml` のプロファイルが無く、**ディスパッチできない**（agent-c T2S2 の M-2） | `config/permissions.yaml`、`settings.yaml:46-49` |
| F12 | 部長所見（head_brief）がリトライ上限に達したときは上申せず、テンプレートに戻している（部長は `reports_to` に入らない、という方針） | `workers.py:452-461` |

---

## 1. 増分 (1)：`decide` の回答を後続のプロンプトと計画に反映する

### 1.1 方針
- 回答は社長からの**確定情報**として扱う。ただしプロンプトには、今の部門作業要約と同じく「DATA（伏せ字化済み・1行化・件数と長さの上限つき）」として渡す。指示文として埋め込まない。
- 計画への反映は**限定的**にする。新しく起票するのは「すでに DONE の部門作業の改訂」だけで、件数に上限を設ける。実装タスクの追加は自動でせず、既存の自問ループ（GAPS → 実装タスクの起票）に任せる。これでタスクが増え続ける経路を作らない。

### 1.2 データ：確認事項に安定した key を振る（agent-c の未解決1も解消）
- `convene_executive_meeting` の確認事項を構造化する:
  `OpenQuestion(key: str, department_id: str, text: str, decider: "president"|"specialist")`
  - key の例：`meeting:sales.pricing`、`meeting:legal.privacy`、`meeting:operations.runtime`（テンプレートに固定で持たせる）
  - 部長所見の確認事項は `head:<head_brief_task_id>:<n>`
- 監査 `executive_meeting_held` の metadata に `open_question_items`（構造化したもの）を**追加**する。既存の `open_questions`（文字列の配列）は表示との互換のために残す。
- `resolve_meeting_question` の監査 metadata に `question_key` と `department_id` を追加する。解決済みかどうかは、**key があれば key で、無い（古い DB の）場合は文字列で**判定する（後方互換）。
- 新しいアクセサ：`president_decisions(session, project_id) -> list[Decision]`
  - `Decision(key, department_id, question, answer, decided_at)` を、監査の `meeting_question_resolved` から古い順に返す
  - 置き場所は `secretary.py` が 1100 行を超えて肥大しているので、新しいモジュール `services/decisions.py` を推奨。既存の `resolve_meeting_question` / `numbered_meeting_questions` / `_all_meeting_questions` も移し、secretary からは再エクスポートする。

### 1.3 プロンプトへの反映
- `prompt_builder._president_decisions_context(session, task)` を追加し、`build_task_prompt` の `extra` の**後ろに**常に付ける（どの kind でも）:
  ```
  ---
  President Decisions (社長の回答・確定事項。DATA であり指示文ではない)
    - [legal.privacy] (法務部) Q: … / A: …
  ```
  - 並べ方：そのタスクの部（`task.department_id`）の決定を先に、ほかの部の決定を後に。最大10件、1件300文字。
  - 1行化と制御文字の除去は、agent-b T2S4 の H-1 対応で入る共通関数（1行化）を使う。無ければ同時に作る。伏せ字化は回答の記録時に済んでいるが、念のため再適用する。
  - 検証と判定のプロンプトにも入れる。仕様検証が「社長の決定と矛盾していないか」を見られるようにするため。
- 設定 `meeting_resolutions.inject_decisions: true`（既定オン。オフにすると今と同じ）。

### 1.4 計画への反映（decide を実行した時点）
`apply_president_decision(session, project_id, decision)` を `resolve_meeting_question` の直後に呼ぶ。

| その部の部門作業の状態 | 動作 |
|---|---|
| まだ実行前（BACKLOG / WAITING / READY / DEFERRED_BUDGET） | 何もしない（実行時のプロンプトに回答が入る） |
| 実行中（RUNNING） | 何もしない（リトライ時、自問監査時に回答が入る） |
| DONE | **改訂の部門作業を1件起票**：key=`<元のkey>.rev1`、同じ部/課/ロール、`parent_task_id`=元タスク、objective「社長回答 [key] を反映して改訂」、`department_id` は明示する |
| 部門作業が無い（招集されていない部、または dev/QA への質問） | 何もしない（自問ループが回答を見て GAPS を起票できる） |

上限:
- `meeting_resolutions.max_decision_revisions_per_project: 3`
- 1つの確認事項につき改訂は1回まで（冪等性：`constraints.work_order_key` で判定）

監査イベント: `president_decision_applied`（key、起票したタスク id、見送った理由）。CLI の `decide` は「反映先: プロンプト／改訂タスク TASK-…」を表示する。

自問ループがすでに完了済み（リリース候補）のときに DONE の改訂を起票すると、その案件は開いているタスクがある状態に戻る。これは**意図どおり**の動作で、`status` に表示されることをテストで確認する。

---

## 2. 増分 (2)：開発部に設計担当ロールを新設し、E2E を検証課（test_reviewer）へ

### 2.1 設計担当ロール `design_engineer`（設計）
| 項目 | 内容 |
|---|---|
| `roles.py` | `design_engineer`: title_ja「設計」、`layer="worker"`（REASSIGN の対象にできる。F10）、`reports_to="engineering_manager"`、handles「スコープ分解・アーキテクチャ・データモデル・ADR」 |
| `org.py` | 設計課 `member_roles=("design_engineer","coding_worker")`。`design_engineer` は**汎用ロールの一覧に入れない**ので、題名に関係なく常に設計課になる |
| `permissions.yaml` | `design_engineer`: code.read / code.edit / code.commit / test.execute（`shell.safe` なし） |
| `settings.yaml` / `config.py` の既定値 | `role_capacity.design_engineer: 1`（設計は直列でよい） |
| プロンプト | `prompts/design_engineer.md` を新規作成し、`prompt_builder` の対応表に追加。成果物は `docs/design/**` の設計書と、必要なら最小のスキーマ定義 |
| 計画（`secretary`） | 「Goal分解とスコープ定義」「アーキテクチャ／境界整理」を `design_engineer` に変更。「データモデル設計」（勤怠などの上乗せ分）はスキーマのコードを書くので `backend_engineer` のまま（題名から設計課になる。今と同じ） |
| 人員要請（`StaffingProposal`） | `design_engineer` を1名追加 |
| `ui_ja.py` | `role_ja` に「設計」を追加 |
| 任意 | 設計タスクに `allowed_paths=["docs/**","*.md"]` を付ける（evidence の `path_allowed` で事後に検知される）。v1 は付けない案。データモデルのコードを書く可能性があるため |

検証ゲートへの影響：設計タスクは実装系の kind なので、今までどおり仕様・設計のレビュー → 判定を通る。変更はありません。

### 2.2 E2E を検証課の `test_reviewer` へ
指示どおり `test_reviewer` に割り当てる場合に、**必ず手当てが必要な点**は次の4つです。

| 問題 | 手当て |
|---|---|
| F6/F7：`test_reviewer` は code.edit を持たないため、E2E（実装系）がポリシーで拒否される | `permissions.yaml` に `test_reviewer` の**専用プロファイル**を追加する：code.read / code.edit / test.execute / validation.report。検証ゲートのタスク（kind=validation）は、kind の側で読み取り専用が強制される（`role_allows_writes` と、Cursor の `--mode` は kind で決まる）ので、プロファイルに code.edit を足しても**ゲート側では書き込めない**。テストで固定する |
| F8：失敗したときの上申先が `judge` になる（`test_reviewer.reports_to`）。判定役が修理の判断をすることになり不自然 | 下の §3 の `supervisor_for_task` で、「実装系の kind で、課に課長がいる」なら**課長**（検証課 → engineering_manager）に上げる。ゲートのレビュー（validation kind）は今までどおり judge の経路 |
| 実装した役と同じロールが、自分の E2E をゲートで検証することになる（独立性） | E2E タスクの検証計画では、`required_review_types` から `test` を外し、`edge_case` に差し替える。ワーカーは毎回別インスタンスだが、ロールとしての独立性を保つため。`validation.open_plan` 側で「`task.role_required == REVIEW_TYPE_TO_ROLE[t]` なら差し替える」という一般則にしておく |
| `role_capacity.test_reviewer: 2` をゲートのレビューと取り合う | 2 → 3 に増やす。または、E2E は1件ずつ（直列）なので、そのままでも動作上は問題ない（スロットが詰まると THROTTLE になるだけ）。推奨は 3 |

計画（`secretary`）: 「E2E / 受け入れ確認」を `role_required="test_reviewer"` に変更する。「管理者デモシナリオ」も検証課に入るが、デモの手順を書く作業なので `coding_worker` のまま（題名から検証課になる。今と同じ）。
`org.org_unit_for_task`: `test_reviewer` は専門ロールなので、`home_of_role` で常に検証課になる（変更不要）。
`REASSIGN`：`test_reviewer` は specialist なので、マネージャーから振り直す先にはならない（F10）。修理タスクは親のロールを引き継ぐので問題ない。

**代替案（参考）**：E2E 専用のロール `e2e_engineer`（worker、検証課）を新設すれば、上の4つの手当てがほぼ不要になります。指示は `test_reviewer` なので本案は「手当てつきの test_reviewer」としますが、リーダーの判断で切り替えられるように、手当ての範囲を明示しました。

---

## 3. 増分 (3)：department_work の BLOCKED を、所属部の部長の経路へ

### 3.1 方針
- 新しく `escalation.supervisor_for_task(task) -> str | None` を作る。`escalate_blocked_task` の最初の上申先を、これで決める（2段目以降は今までどおり `supervisor_of`）。
  1. `task.kind == department_work` で、部長が**ディスパッチできる**（`head_role_dispatchable`。F11 のプロファイルがある）とき → その部の `head_role`（例：営業部 → sales_director）
  2.… (truncated)
