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
  2. 実装系の kind で、課の `chief_role` があるとき → 課長（§2.2）
  3. それ以外 → `supervisor_of(task.role_required)`（今までどおり）
- 部長の次の段は `roles.py` の `reports_to="human_owner"` のまま。部長の上申回数（`manager_max_replans`）を使い切ったら、**社長への承認**になる（今の「上申の連鎖を使い切ったら社長へ」と同じ）。部長を `reports_to` の連鎖には**入れない**（`roles.py:56` の意図を保つ）。上申経路は「タスク単位で上書き」するだけ。
- 部長がディスパッチできない場合（既定）は、今までどおり secretary 経由。既定の挙動は変わらない。

### 3.2 部長の判断を「repair」ではなく部門作業の再実行にする（F9 の穴を塞ぐ）
`workers.py` で replan の結果を適用する箇所（`:290-340`）で、親タスクの kind が `department_work` のときは次のようにする:
- RETRY / REASSIGN → **kind=`department_work` の再実行タスク**を起票する。同じ部/課・同じ `work_order_key`＋`.retry<n>`、objective に部長の指示を付け、`department_id` は明示する。`repair` は作らない。REASSIGN の振り先は**同じ部の課の担当ロール**に限る（部をまたがない）。
- ESCALATE → `escalate_blocked_task(... reason="supervisor_requested:<head>:…")` → 社長への承認になる
- これで、部門作業の失敗から作られるタスクは、読み取り専用・検証ゲートなし・code.read のまま保たれる。

部長の replan タスクは kind=`replan` なので、読み取り専用（`_READ_ONLY_KINDS`）で、Cursor は supervisor_mode になる。プロンプトには `supervisor.md` に加えて、部長の role prompt を使う（`load_role_prompt(head_role)`。今の4ファイル）。

### 3.3 前提条件
- F11：部長ロールのプロファイル（code.read / task.create / validation.read）を `permissions.yaml` に追加する。追加しても head_llm が既定オフである点は変わらないが、プロファイルができると部長の replan はディスパッチできるようになる。そのため **(3) は設定 `escalation.department_head_route: false`（既定オフ）で切り替える**ことを推奨。オンにしたときだけ 3.1 の 1 番目のルールが効く。
- `role_capacity` の部長枠は各1で、設定済み（settings.yaml:46-49）。

---

## 4. 小タスクへの分解（依存関係・順序つき）

`→` は依存先です。

| # | タスク | 担当（部/課） | 依存 | 完了条件 |
|---|---|---|---|---|
| A1 | `escalation.supervisor_for_task` を追加（課長・部長のルール。部長ルールは設定 `department_head_route` で切り替え、既定オフ）。`escalate_blocked_task` の最初の上申先として使う | 開発部／開発課 | — | 単体テスト：既定では今と同じ上申先。オンなら department_work → 部長。実装系 kind × 課長あり → 課長 |
| A2 | 部長ロールの権限プロファイルを追加（F11）。`department_head_route` の設定モデル | 開発部／開発課 | — | doctor と validate_org が通る。head_llm オフの既存テストが緑 |
| B1 | `design_engineer` ロール：roles / org / permissions / settings / プロンプト / ui_ja / prompt_builder の対応表 | 開発部／設計課 | — | validate_org が通る。`department_label("design_engineer")` が「開発部／設計課」 |
| B2 | 計画の雛形：設計2件を `design_engineer` に変更し、人員要請を追加 | 開発部／開発課 | B1 | 勤怠の依頼で設計課の担当が design_engineer になる |
| B3 | `test_reviewer` の専用プロファイル（code.edit を追加）。ゲートでは書き込めないことの回帰テスト | 開発部／開発課 | — | validation kind では `role_allows_writes=False`、Cursor の `--mode` が read_only のまま |
| B4 | E2E を `test_reviewer` に変更。検証計画で「実装したロールと同じレビュー種別」を差し替える一般則 | 開発部／開発課 | B3 | E2E の検証計画に `test` が入らない。mock の自動実行が完走する |
| B5 | `role_capacity.test_reviewer` を 3 に | 開発部／開発課 | B4 | — |
| B6 | E2E の失敗が課長（engineering_manager）に上がる（judge には行かない） | 開発部／検証課 | A1, B4 | 失敗の注入テスト |
| C1 | replan の適用：親が department_work なら、再実行も department_work（repair にしない）。REASSIGN は同じ部の担当に限る | 開発部／開発課 | — | 部門作業の失敗 → RETRY で kind=department_work が起票され、検証ゲートに入らない |
| C2 | department_work の BLOCKED → 部長の replan → (RETRY / ESCALATE) の結合テスト（route オン／オフの両方） | 品質保証部／独立検証課 | A1, A2, C1 | オフ：secretary 経由（今と同じ）。オン：sales_director の replan → 社長への承認まで |
| D1 | 確認事項の構造化（key / department_id）と、監査の `open_question_items`。`resolve` に key を記録し、key 優先・文字列で後方互換 | 開発部／開発課 | — | 古い DB（key なし）でも `decide` と `status` が動く |
| D2 | `services/decisions.py`（`president_decisions`。既存の decide 関連関数を移し、再エクスポート） | 開発部／開発課 | D1 | 既存の test_meeting_decide / followups が緑 |
| D3 | `prompt_builder._president_decisions_context` と設定 `inject_decisions` | 開発部／開発課 | D2（＋H-1 の1行化関数） | 部の決定が先に並ぶ、件数と長さの上限、伏せ字化、改行の偽装ができない |
| D4 | `apply_president_decision`（DONE の部門作業の改訂を起票。上限と冪等性）。CLI `decide` の表示 | 開発部／開発課 | D2, C1 | 改訂は1つの確認事項につき1回まで、案件全体の上限、オフで今と同じ |
| D5 | (1) の結合テスト：decide → 次の部門作業／自問監査のプロンプトに回答が入る | 品質保証部／独立検証課 | D3, D4 | — |
| E1 | 文書：`03_SECRETARY_AGENT.md`、`07_DATA_MODEL.md`（監査 metadata・constraints の key）、`使用説明書.md`（decide の効果、部長経路の有効化手順） | 秘書室／推進課 | B〜D | 差分レビュー |

**並行できるもの**: A1・A2 / B1・B3 / C1 / D1 は互いに独立。推奨の順序は、A1・C1（穴塞ぎ）→ B 系 → D 系 → E1。

---

## 5. 影響範囲（変更するモジュールと、既存の挙動への影響）

| モジュール | 変更 | 既定の挙動への影響 |
|---|---|---|
| `roles.py` | design_engineer を追加 | 無し（新ロール） |
| `org.py` | 設計課の担当に追加 | 設計タスクの部/課は今と同じ（設計課） |
| `config/permissions.yaml` | design_engineer、test_reviewer（専用）、部長4ロールを追加 | test_reviewer：ゲートは kind で読み取り専用のまま（B3 で保証）。部長：route オフなら使われない（head_llm オンのときだけ部長所見が実際に動くようになる。**副作用**：agent-c の M-2 で「スキップされる」としていたテストの前提が変わる） |
| `config/settings.yaml` / `config.py` | role_capacity、`escalation.department_head_route`、`meeting_resolutions.inject_decisions` / `max_decision_revisions_per_project` | 無し |
| `services/secretary.py` | 計画のロールの変更、decide 関連を decisions.py へ移す | **計画のロールが変わる**（設計2件、E2E）。タスク件数は同じ |
| `services/validation.py` | 実装したロールと同じレビュー種別の差し替え | E2E の検証計画だけが変わる |
| `services/escalation.py` | supervisor_for_task | 既定では、E2E（実装系 × 課長あり）だけ上申先が judge → engineering_manager に変わる。coding_worker などは課長＝reports_to と同じなので変化なし |
| `services/workers.py` | 親が department_work の replan 適用 | 部門作業の失敗だけ（今は repair になっていた穴を塞ぐ） |
| `services/prompt_builder.py` | 社長の決定の文脈 | decide が0件ならプロンプトは変わらない |
| `services/executive_meeting.py` | 確認事項の構造化（metadata の追加） | 議事録の表示は同じ |
| `cli.py` | decide の表示 | 表示の追加だけ |
| テスト | `test_org_meeting` / `test_task_org_units`（ロールのアサーション）、`test_head_briefs`（プロファイルが無い前提のテスト）、`test_meeting_decide` | **更新が必要になる見込み**（特に、計画タスクのロールを固定しているアサーション） |
| DB | スキーマ変更なし（監査 metadata と constraints の JSON だけ） | 移行は不要 |

---

## 6. 変更したファイル
- 無し（READ-ONLY）。作成したのはこのレポート `hub-notes/TURN2_WORKER_agent-e_STEP5_REPORT.md` だけです。

## 7. 実施した検証
- スナップショットのソースを読み、§0 の F1〜F12 を行番号つきで確認しました。
- 実装済みロールの `reports_to` と `layer` は、スナップショットの `roles.ROLES` を Python で読み込んで確認しました（sales / customer_success / compliance_auditor / product_planner / maintenance → secretary、it_operations → technical_director、test_reviewer → judge）。
- pytest は実行していません（設計作業のみ）。直前のステップでは、agent-c が 257 passed / 3 skipped と報告しています。

## 8. 未解決事項・リーダーの判断が必要な点
1. **E2E の担当**：指示どおり `test_reviewer`（権限の拡張・上申先・独立性の3点の手当てが必要）にするか、専用の `e2e_engineer` を新設するか。本設計は前者で書いています。
2. **部長への上申の既定値**：本設計は「既定オフ」です。オンにすると、部長4ロールのプロファイルが必要になり、head_llm の挙動（スキップ → 実際に動く）とテストの前提にも影響します。
3. **decide の計画への反映範囲**：DONE の部門作業の改訂だけを自動で起票します。実装タスクは自問ループ経由です。社長の回答で実装方針を直接変えたい（例：「本番環境なし」→ 運用タスクを取り消す）場合は、取り消しの経路も含めて別に設計する必要があります。
4. 回答の取り消し（un-decide）は、今回の設計にも含めていません。
5. F9 の穴（部門作業の失敗から repair が作られる）は**今の既定の設定でも起きます**。(3) とは独立して C1 だけ先に直すことを推奨します。
6. 実 Cursor ランナーでの確認は、どの増分についても未実施です。
