# Turn 2 wave step 1 (mixed)
workers: agent-a, agent-d, agent-g
schedule: serial(write): agent-a | parallel(read): agent-d, agent-g

## `agent-a` ROLE `dev.implement` MODE `write`

(FAILED: TimeoutError: timed out waiting for agent-a after prompt (saw_work=True, timeout_ms=600000))
(no report file; screen tail)
      230 +            console.print(
      231 +                f"部長所見: {l
          +en(result.head_brief_tasks)}件
          +（{depts}）"
      232 +                "— 部長 Worker
          + の判断後にその部の部門作業を
          +起票",
      233 +                markup=False,
      234 +            )
      235          console.print(f"作成し
           たタスク: {len(result.tasks)}"
           )
      236          console.print(f"人員依
           頼: {len(result.staffing)}")
      237          console.print(f"検証提
           案: {len(result.validation_req
           uests)}")
  ⎿  (timeout 5m 20s)
  ⎿  Allowed by auto mode

● Now the report.

✢ Choreographing… (9m 35s · ↓ 40.8k tokens)
  ⎿  Tip: Use /btw to ask a side question
     without interrupting Claude



────────────────────────────────────────────────
❯
────────────────────────────────────────────────
  ⏵⏵ auto mode on · esc to interrupt


## `agent-d` ROLE `qa.review` MODE `read`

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

## `agent-g` ROLE `qa.acceptance` MODE `read`

(report: TURN2_WORKER_agent-g_STEP1_REPORT.md)
# TURN2 STEP1 REPORT — agent-g（ROLE: qa.acceptance / MODE: read）

対象：スナップショット `/tmp/herdr-turns-snapshots/118456923149/T2-S1`
実行環境：ワークディアの `.venv` の Python に `PYTHONPATH=<snapshot>/src` を指定（`ai_company.__file__` がスナップショット側を指すことを確認済み）。DB・議事録・ログはスクラッチ領域にだけ書いています。
**ワークディアとスナップショットは編集していません**。作ったファイルはこのレポートだけです。

## 結論（要約）
- 組織の骨格（社長 → 秘書 → 重役会議 → 部 → 課 → 担当）は、表示・記録・タスクの所属まで一通り揃っています。
- ただし **既定設定のままでは、販売向けの依頼（SaaS）が最後まで完了しません**。時間あたりの実行上限（40回）に引っかかり、自動実行が空回りしたまま最大サイクルで止まります。今回の部門作業指示で実行回数が 39 → 43 回前後に増えたことが引き金と見ています（推測）。**最優先で直すべき点です**。
- 会社像との差は主に3点です。(1) 部長が実際には何もしない（発言は固定文）。(2) 社長への確認事項がどこにも上がってこない。(3) 部門作業の成果がどこにも残らず、後の監査にも渡らない。

## 実行したコマンドと結果
| # | コマンド | 結果 |
|---|---|---|
| 1 | `init` | exit 0 |
| 2 | `org` | exit 0。7部・15課・担当ロールを表示。組織図の不整合の警告なし |
| 3 | `meeting "顧客向けの勤怠管理Webサービスを作って販売したい"` | exit 0。出席6部（運用保守部は不招集、理由つき）。割り当て表・部門間の引き継ぎ・自問の順番・部門別追加タスク4件・社長への確認2件を出力 |
| 4 | `start "<同上>" --autonomous --runner mock --max-cycles 300`（**既定設定**） | exit 0 だが **未完了**。完了 40・実行待ち 1（品質向上レビュー #1）。サイクル 21〜300 で `budget_denied: DEFER hourly_max_runs` が 280 回。停止理由は「最大サイクル到達」、リリース候補なし |
| 5 | `status`（#4 のあと） | exit 0。フェーズは「実装キュー空／自問ループ中」。部／課ごとの件数を表示 |
| 6 | #4 と同じ依頼を、`budget.yaml` の hourly/daily `max_runs` を 400/2000 に上げた**設定コピー**で実行 | exit 0。24 サイクル・43 回起動で完了。リリース候補 `ART-…32D896` |
| 7 | `status`（#6 のあと） | 状態「完了」、フェーズ「リリース可（自問完了）」。全14課の件数を表示 |
| 8 | `start "社内用のCLIツールを作る" --autonomous --runner mock`（設定は #6 と同じ） | exit 0。出席は秘書室・開発部・品質保証部だけ。部門別追加タスクは0件。20 サイクル・31 回起動で完了 |
| 9 | スナップショットで `pytest -q --ignore=tests/live` | 1回目：**1 failed / 177 passed**（`test_department_orders.py::test_autonomous_mock_completes_with_work_orders`）。2回目：178 passed。このテストだけを6回単独で実行すると全部 pass。**不安定なテスト（flaky）** |

#6 で作られた DB の確認（`sqlite3` で読むだけ）：
- タスク 43 件。すべてに `department_id` / `section_id` が入っている（NULL は0件）。
- `department_work` 4件はすべて DONE で、部/課は正しい。ただし `work_order_summary` は空（モックが summary を返さないため）。
- 起動された担当ロール：実装、バックエンド、フロントエンド、テスト検証、セキュリティ検証、判定、各監査ロール、営業、カスタマーサクセス、商品企画、法務・コンプライアンス、情報システム、保守。
- **部長ロール（sales/marketing/legal/qa/operations_director、technical_director）と実装マネージャーは、一度も Worker として起動されていません**。仕様検証・設計検証・例外検証のロールも、この依頼では起動されていません。

## 要素ごとの判定
判定の目安：○ ＝ 会社像どおりに動く／△ ＝ 形はあるが中身や連携が不足／× ＝ 既定のままでは成立しない

| 要素 | 判定 | 根拠（確認した事実） | 足りないもの |
|---|---|---|---|
| 社長 | △ | `start` / `meeting` / `status` / `ask` で依頼・確認ができる。人の判断が要るものは承認待ちとして上がる仕組みがある | 議事録の「社長への確認事項」（価格方針、法務の最終確認）が status にも承認待ちにも出てこない。status は「人間の判断が必要: 0」。`open_questions` は議事録以外で使われていない（grep で確認） |
| 秘書 | ○ | 計画の起票、会議の招集、議事録の保存（`meetings/<project>_kickoff.md`）、秘書レポート、部／課ごとの状況表示、次にやることの案内まで揃っている | 計画は依頼文のキーワードで選ぶ固定テンプレート（決定論的）。#4 では、予算待ちで止まっているのに「人の操作は不要」と案内している（下の課題1） |
| 重役会議 | △ | 依頼文で出席する部を選ぶ。欠席の部には理由を書く。担当がある部は必ず出席させる。決議から部門作業指示を起票し、上限を超えた分は見送りとして残す | 部長の発言は部ごとの**固定文**で、議論ではない。計画が会議の**前に**決まっているため、会議で計画は変わらない。部長同士の調整や反対意見もない |
| 部長 | △ | 7部すべてに部長ロールがある。議事録に出席者として載る。エスカレーションの経路は変えていない（意図どおり） | 部長として一度も実行されない。部長用のプロンプトも権限プロファイルも無い（prompts/ に director 系のファイルが無い）。設計(2)が未実装のため |
| 部（7部） | ○ | 秘書室・開発・品質保証・営業・マーケティング・法務・運用保守。営業・マーケ・法務・運用保守の部も、部門作業と自問ループで実際に仕事をしている | 経営・経理系の部（予算・原価）は無い。Cost Governor が代わりを務めている。要否は判断が必要 |
| 課 | ○ | 15課。全タスクに部/課が入り、status に課ごとの件数が出る。開発部の設計・開発・検証も分かれている | — |
| 専門職 | △ | 役割の種類は多く、課への所属も一意になっている | (a) 設計課の担当は汎用の「実装（coding_worker）」で、設計の専門職がいない。(b)「E2E / 受け入れ確認」は検証課に置かれているが、実行するのは **coding_worker（実装者）** で、検証課のメンバー（test_reviewer / edge_case_reviewer）ではない。(c) 表示名が組織と合っていない：品質保証部／品質監査課の「品質向上**部**（quality_auditor）」、保守課の「保守**部**（軽量）」 |
| 部門の成果物 | △ | 部門作業4件が起票され、自問ループより前に完了する（#6、DB で確認） | 成果は `constraints` の summary だけで、ファイルは残らない（権限の判断待ち）。モックでは summary が空。**後で動く監査（sales_audit / compliance_audit 等）のプロンプトに部門作業の成果が渡されていない**（`work_order_summary` を読むのは department_orders.py だけ）。そのため「後の監査で品質を担保する」という設計が、まだつながっていない |
| 全体の完走（既定設定） | × | #4 のとおり。SaaS の依頼1件で約 43 回起動するが、hourly の上限は 40 回 | 下の課題1 |

## 変更したファイル
- なし（READ-ONLY）。作成したのはこのレポートだけです。
- スクラッチ領域（リポジトリの外）：`/tmp/claude-1000/-home-ubuntu-workspace-ai-company-design/d91242b7-5695-4e38-85a5-cd5bed674705/scratchpad/t2s1/`（`logs/` に各コマンドの出力、`proj*/` に DB と議事録、`proj2/cfg/` に上限を上げた設定のコピー）

## 未解決の課題（優先度順）
1. **【高】既定設定では SaaS の依頼が完了しない**
   - `budget.yaml` の `hourly.max_runs: 40` に対して、実際の実行は 43 回。
   - 自動実行は DEFER を受けても待機も停止もせず、1秒以内に何百サイクルも空回りし、最後は「最大サイクル到達」で止まる。
   - 最後の案内は「人の操作は不要」「`scheduler continue` を一度実行」となっているが、1時間たつまでは同じ結果になる（推測）。
   - 対応案：(a) 上限を見直す、(b) 部門作業を実行回数の計算から外すか上限を調整する、(c) 自動実行が `hourly_max_runs` の DEFER を検知したら「予算待ち（〇分後に再開可）」として止まり、そう案内する。実時間で動く Cursor ではそれほど起きない可能性もあるが、モックでの受け入れ確認は既定のままでは通らない。
2. **【高】不安定なテスト**：`test_autonomous_mock_completes_with_work_orders` が全体実行で1回失敗しました（2回中1回）。失敗時のトレースは取れていません。このテストは budget の上限を上げていないので、**実行回数が上限 40 付近を前後して失敗する可能性が高い**と見ています（推測・未確定）。テストでも budget の上限を上げるか、課題1を直せば解消する見込みです。
3. **【中】社長への確認事項が社長に届かない**：`open_questions` を承認待ちや「人間の判断が必要」に載せる仕組みが必要です。
4. **【中】部門作業の成果が後の監査に渡らない**：自問ループのプロンプトに、同じ部の `department_work` の summary を渡す必要があります。モックの `department_work` にも、決まった内容の summary を返させると確認しやすくなります。
5. **【中】部長が何もしない**（設計(2)の未実装）。会議が議論になっておらず、計画を変える力も無い。
6. **【低】専門職の配置**：E2E を検証課の担当（test_reviewer）に割り当てる。設計課に設計担当のロールを置くか検討する。表示名「品質向上部」「保守部（軽量）」を課・担当の名前に直す。
7. 実 Cursor ランナーでの確認はしていません（モックのみ）。
