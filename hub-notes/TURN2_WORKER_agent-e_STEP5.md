# Turn 2 worker `agent-e` step 5
ROLE: design.architecture
MODE: read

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
