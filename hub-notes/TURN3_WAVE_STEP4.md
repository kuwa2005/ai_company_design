# Turn 3 wave step 4 (mixed)
workers: agent-a, agent-g, agent-c
schedule: serial(write): agent-a → agent-g | parallel(read): agent-c

## `agent-a` ROLE `dev.bugfix` MODE `write`

(report: TURN3_WORKER_agent-a_STEP4_REPORT.md)
# TURN3 STEP4 REPORT — agent-a（ROLE: dev.bugfix / MODE: write）

## 結果

`hub-notes/TURN3_WORKER_agent-d_STEP3_REPORT.md` の Q-1〜Q-4 を修正し、テストを追加しました。pytest / ruff / mypy はすべて通っています。コミットはしていません。

| 指摘 | 修正内容 |
|---|---|
| **Q-1** objective / acceptance_criteria まで1行にしていた | `redact.py` に `multi_line()` を追加。CRLF・CR を `\n` に揃え、それ以外の制御文字（ESC・NUL・タブ・U+2028/2029）は空白に置き換える。各行の空白は1つに詰め、改行は残す。<br>監査からの提案の **objective / acceptance_criteria** は `multi_line` にし、手順や箇条書きの構造を保つ。**title** は、ほかのプロンプトや一覧に埋め込まれるため `single_line` のまま |
| **Q-2** 提案を伏せ字化せずに保存していた | title / objective / acceptance_criteria を、保存の前に `redact_text` に通す。I-1 もあわせて対応し、監査 metadata の `coerced_roles` も伏せ字にした |
| **Q-3** `prompts/maintenance.md` の見出しに「保守部・軽量」が残っていた | `# Maintenance（運用保守部／保守課・保守担当）` に修正。テストで prompts の旧名称（「保守部・軽量」「保守部（軽量）」「営業部（軽量）」「品質向上部」）も検査するようにした |
| **Q-4** 監査が critical を指定できた | 監査からの起票の risk は **high を上限**にした（`_RISK_LEVELS = low/medium/high`、`critical → high`）。上限で下げた提案の番号は、監査 `closure_loop_finished.risk_capped` に残す。critical は秘書・社長の判断に限る |

## 変更ファイル

- `src/ai_company/services/redact.py`：`multi_line()` を追加
- `src/ai_company/services/closure_loops.py`：Q-1、Q-2（I-1 を含む）、Q-4
- `prompts/maintenance.md`：Q-3（見出し）
- `tests/test_closure_proposal_routing.py`
  - 既存の1件を更新：objective / acceptance は改行を保ち、title は1行のまま
  - 新規4件：Q-1 構造を保ち制御文字を除去する／Q-2 title・objective・acceptance・監査の coerced_roles に秘密情報が残らない／Q-3 prompts の見出しに旧名称が無い／Q-4 CRITICAL は high になり `risk_capped` に記録される

## 検証

- `pytest tests/test_closure_proposal_routing.py` → 7 passed
- `.venv/bin/python -m pytest -q`（全体）→ **318 passed, 3 skipped**
- `.venv/bin/ruff check src tests` → All checks passed
- `.venv/bin/mypy src` → Success（46ファイル）
- 修正前のコードで新しいテストが失敗するかは、時間の都合で確認していません。agent-d の PoC は、修正前の挙動（1行化・平文・critical の採用）を再現済みです。

## 残課題・注意点

1. objective に改行を残したので、**このタスク自身のプロンプト**では複数行の指示として表示されます。データ枠を抜けられないようにする対策は、ほかのプロンプトに埋め込まれる title（1行化済み）で担保しています。将来 objective をほかのプロンプトへ引用する場合は、`single_line` にするか、行ごとに引用記号を付ける必要があります。
2. I-2（上限の切り詰めが、不正な要素を除く前に行われる）と I-4（文書系の不足もコード実装タスクとして開発部に回る）は、指示の範囲外のため未対応です。I-3（ROLE_JA の sales が「営業」のまま）も未対応です（実害は無いと判断）。
3. 実 Cursor ランナーでの確認はしていません。

## `agent-g` ROLE `dev.bugfix` MODE `write`

(report: TURN3_WORKER_agent-g_STEP4_REPORT.md)
# TURN3 STEP4 REPORT — agent-g（ROLE: dev.bugfix / MODE: write）

## 結果
agent-f の指摘 G-1・G-2・B-1・B-3 を修正し、テストを追加しました。コミットはしていません。

### G-1：社外向けの依頼でも、社内向けの目印があると営業部・マーケティング部が招集されない
- `org.EXTERNAL_MARKERS` を追加しました：社外、他社、外部公開、外部提供、外部に、顧客向け、お客様、取引先、外販、一般向け、一般公開、external。
- 社外向けの目印が1つでもあれば、`is_internal_goal` は False を返します（社外向けを優先）。`is_external_goal()` も追加しました。
- 「内製」を `INTERNAL_MARKERS` から外しました（作り方の話で、利用者が社内という意味ではないため）。
- 「社内報アプリを社外の取引先にも提供」のように、社外向けと判定されても該当するキーワードが無い依頼がありました。そのため、社外向けの目印（他社、社外、取引先、お客様、外部提供、外部公開、一般向け、一般公開）を**営業部の弱いキーワード**にも加えました。社外の利用者に出すものなら、届け方を考える営業部を呼ぶ、という扱いです。
- 「外部の」と「public」は目印に入れていません（「外部のAPIと連携する社内ツール」や「public API」で誤って社外向けと判定されるため）。

### G-2：強いキーワードの誤検知
- 営業部：「売れ」を「売れる」「売れた」に限定しました（「売れ筋」を除く）。「見積」「課金」は弱いキーワードに移しました。
- マーケティング部：「市場」「ブランド」を弱いキーワードに移しました。
- 英字のキーワードは、単語全体が一致したときだけ反応するようにしました（`_keyword_in`。前後が英数字でないことを確認）。`sales` が Salesforce に、`ops` が devops に反応しなくなります。日本語の文字との境界（「webアプリ」など）では従来どおり一致します。

### B-1：待機の上限 N で、配車の機会が N−1 回しかない
- 判定を `waited >= limit` から `waited > limit` に変えました。0 ＝ すぐ打ち切り、N ＝ N 回の配車の機会、になります。
- 既存テスト `test_ready_brief_falls_back_after_max_wait_cycles` の期待値を、新しい意味に合わせました（N=3 なら、READY のまま3回数えて、4回目に打ち切る）。
- docstring と `config/settings.yaml` のコメントも、同じ意味に直しました。

### B-3：リトライで READY に戻った所見の待機回数がリセットされない
- 所見が RUNNING の間は、`constraints.wait_cycles` を削除するようにしました。リトライで READY に戻った所見は、改めて N 回の機会を持ちます。

### 判定例（実行して確認済み）
| 依頼 | 営業・マーケの招集 |
|---|---|
| 社内勤怠システムをSaaS化して他社に提供 | 営業・マーケ（修正前：なし） |
| 内製化のための顧客向けポータル | 営業（修正前：なし） |
| 社内報アプリを社外の取引先にも提供 | 営業（修正前：なし） |
| 社内の売れ筋分析／見積作成／課金データ集計／Salesforce連携／市場データ分析／ブランドガイドライン管理 | なし（修正前：営業またはマーケ） |
| 外部のAPIと連携する社内ツール | なし |
| 顧客向けの勤怠管理Webサービスを作って販売したい | 営業・マーケ（従来どおり） |

## 変更したファイル
| ファイル | 内容 |
|---|---|
| `src/ai_company/org.py` | `EXTERNAL_MARKERS`、`is_external_goal()`、`_keyword_in()`（英字は単語全体で一致）を追加。「内製」を社内向けの目印から削除。営業部とマーケティング部のキーワードの強弱を見直し、社外向けの目印を営業部の弱いキーワードに追加 |
| `src/ai_company/services/head_briefs.py` | `settle_stalled_head_briefs` を `waited > limit` にした。RUNNING のときに `wait_cycles` をリセット。docstring を更新 |
| `config/settings.yaml` | `max_wait_cycles` のコメントを新しい意味（配車の機会の回数、0 ＝ すぐ戻す）に修正 |
| `tests/test_meeting_summon.py` | 13件追加（G-1 の4件と目印の判定、G-2 の6件、英字の単語境界） |
| `tests/test_head_brief_wait.py` | 既存テスト1件の期待値を修正し、2件追加（N=1 で1回の機会がある、RUNNING を経て READY に戻ると数え直す） |

## 検証（workdir、`.venv`）
| 実行 | 結果 |
|---|---|
| `pytest tests/test_meeting_summon.py tests/test_head_brief_wait.py` | 1回目は1件失敗（「社内ツールをお客様向けにも公開したい」で営業部が招集されない。社外向けとは判定されたが、該当する弱いキーワードが無かった）。「お客様」を営業部の弱いキーワードに加えて解消 |
| `pytest -q --ignore=tests/live`（全体） | **332 passed**（134秒） |
| `ruff check src tests` | All checks passed! |
| `mypy src` | Success（46ファイル） |

## 未解決の課題
1. 判定は部分一致のままです。「外部に」は「外部にログを送る社内ツール」で誤って社外向けと判定されます（G-3 と同じ種類の限界）。根本的には `start --internal` / `--external` のような明示的なフラグか、LLM による判定が必要です。
2. B-2（Worker の枠が埋まっていて起動できないサイクルも、待機回数に数えられる）は、指示の範囲外なので手を付けていません。
3. B-1 によって、既定の `max_wait_cycles: 3` の実際の待ち時間が、配車の機会1回分だけ長くなります（2回 → 3回）。設定の意味をコメントどおりにしたためです。
4. 欠席理由を書き分ける判定（`select_attendees` の「社内向けのため」）は、今も単純な部分一致（`k in goal.lower()`）で、英字の単語境界を見ていません。理由の文言が変わるだけで、招集の結果には影響しません。
5. 実際に CLI で手動確認はしていません（pytest のみ）。

## `agent-c` ROLE `qa.acceptance` MODE `read`

(report: TURN3_WORKER_agent-c_STEP4_REPORT.md)
# TURN3 STEP4 REPORT — agent-c（ROLE: qa.acceptance / MODE: read）

- 対象: スナップショット `/tmp/herdr-turns-snapshots/118456923149/T3-S4`
- 実行環境: workdir の `.venv` の Python に `PYTHONPATH=<snapshot>/src` を指定。`ai_company.__file__` がスナップショット側を指すことを確認済み。
- 設定: 既定の設定（スナップショットの `config/`）。`max_runs: 40`、head_llm オフ、部長プロファイル無し。T2-S6 と同じ条件です。
- データ: 案件ごとにスクラッチ領域へ分けました。
- **workdir とスナップショットは編集していません**。作ったファイルはこのレポートだけです。

## 結論（T2-S6 との比較）
- T2-S6 で残っていた課題のうち、次の3つは**解消**しました。
  - 社長の回答が後の作業に渡らない
  - 単独の `status` が予算待ちを案内しない
  - モックの部門作業が summary を返さない
- 表示名の問題（「品質向上部」「保守部（軽量）」）も直っています。
- 社長の要素は **○−→○** に上がりました。`decide` の回答は President Decisions として後の Worker のプロンプトに入り、関係する部の部門作業には改訂タスクが自動で起票されます。モックで最後まで実行できることを確認しました。
- **変わっていないもの**（方針の判断待ち）:
  1. 既定の上限 40 回では、SaaS の依頼が1回で完了しない（今回もちょうど 40/40 で予算待ち）
  2. 部長プロファイルが既定の設定に無く、head_llm もオフ
  3. E2E を `coding_worker` が担当している
- **新しく見つかった課題**（中×2、低×1）:
  - N-1: 予算待ちの案内どおりに `scheduler continue` を実行すると（`--project` を付けない）、全タスクが DONE になってもリリース候補が作られず、案件も「進行中」のまま残る。
  - N-2: 完了した案件に `decide` すると、改訂タスクは起票されるが、案件は「完了／リリース可」のまま。リリース候補が社長の回答より前のものになる。
  - N-3: 単独の `status` の再開案内は、モックで実行した案件でも `--runner cursor` と出る。

## 実行したコマンドと結果

| # | 案件 | コマンド | 結果 |
|---|---|---|---|
| 1 | 両方 | `init` | exit 0 |
| 2 | 社内ツール「社内向けの勤怠Webアプリを作る」 | `start … --autonomous --runner mock --max-cycles 300` | exit 0。**23サイクル・40回起動で完了**。リリース候補あり、案件は「完了」。会議の出席は秘書室・開発部・品質保証部・法務部（「勤怠」で法務部が招集される）。部門作業1件（法務事前点検）。確認事項1件。部門別の状況は7部13課がすべて完了。起動回数がちょうど上限の40回で、**余裕はゼロ** |
| 3 | SaaS「顧客向けの勤怠管理Webサービスを作って販売したい」 | 同上 | exit 0。**40回起動で予算待ち**（「直近1時間の実行回数上限（40 / 40）… 約60分後に再開」）。完了 40、実行待ち 1（品質向上レビュー #1）。start の画面に部門作業指示4件（営業2・マーケ1・法務1）と、部門別の状況が出るようになった |
| 4 | SaaS | `status`（単独） | exit 0。**予算待ちと再開時刻が案内されるようになった**（T2-S6 の課題3は解消）。ただし再開コマンドは `--runner cursor`（N-3） |
| 5 | SaaS | `decide 1 "月額1ユーザー300円…"` | exit 0。「解決済み #1」「反映先: 後続 Worker のプロンプト（President Decisions）、改訂タスク ×2（営業課・カスタマーサクセス課）」 |
| 6 | SaaS | `decide 1 "重複"` / `decide 9 "範囲外"` | どちらも exit 2（「解決済みです」「#9 はありません（1〜2）」） |
| 7 | SaaS | `decide 2 "パスワード: hunter2 は社労士に確認済み。[/]保存期間は3年"` | exit 0。改訂タスク1件（コンプライアンス課）。監査ログの answer は `パスワード=*** は…[/]保存期間は3年`（**伏せ字化され**、`[/]` でもクラッシュしない） |
| 8 | SaaS | `status` | 「人間の判断が必要: 0」。営業課・カスタマーサクセス課・コンプライアンス課に「進行中・待ち 1」が増えた |
| 9 | SaaS | プロンプトの確認（`build_task_prompt`） | 改訂タスクのプロンプトに社長の回答への参照と Department Work Order Context が入っている。**自問監査（品質向上レビュー）のプロンプトにも「300円」（社長の回答）と `[mock]` の部門作業の要約が入っている** |
| 10 | SaaS（コピー、上限 400 の設定） | `scheduler continue --runner mock` | 6回起動し、改訂3件と品質向上レビューが DONE（全 46 タスクが DONE）。改訂タスクの `work_order_summary` に決まった内容の mock の要約がある。**ところが停止理由は「実行できるタスクなし」で、案件は ACTIVE のまま、リリース候補も無い**（N-1） |
| 11 | 同上 | `status` | 状態「進行中」、フェーズ「リリース可（自問完了）」、「いま承認待ちも実行待ちもありません」。何をすればよいかの案内が無い |
| 12 | 同上 | `scheduler continue --runner mock --project <id>` | 1サイクルで「実装すべて完了」になり、リリース候補が作られた。**`--project` を付けたときだけ完了処理が走る**（`autonomous.continue_until_gate:388`。この条件は HEAD から変わっていない） |
| 13 | 社内ツール（完了済み） | `status` → `decide 1 "社内利用のみ…"` → `status` | 改訂タスク1件が READY で起票された。しかし案件は「完了」、フェーズは「リリース可」のまま（N-2）。予算待ちの案内は出る |
| 14 | — | `org` | 旧表示名「品質向上部」「保守部（軽量）」は無くなった（「品質監査（品質向上レビュー）（quality_auditor）」） |
| 15 | — | スナップショットで `pytest -q --ignore=tests/live` | **314 passed**（138秒） |

## 要素ごとの判定（T2-S6 → T3-S4）

| 要素 | T2-S6 | T3-S4 | 根拠／残っている不足 |
|---|---|---|---|
| 社長 | ○− | **○** | 確認事項の表示、`decide`、監査ログ、伏せ字化に加えて、**回答が後の作業に渡るようになった**（President Decisions のプロンプト、関係する部の部門作業の改訂タスク、自問監査のプロンプト）。モックで改訂タスクの完了まで確認した（#5〜#10）。残り: 完了後の回答で案件の状態が戻らない（N-2）、回答の取り消しができない |
| 秘書 | ○ | ○＋ | 単独の `status` でも予算待ちと再開時刻を案内する。start の画面に部門作業と部門別の状況が出る。残り: 案内の `scheduler continue` に `--project` が無く、完了処理が走らない（N-1）。再開案内の runner が固定（N-3） |
| 重役会議 | △ | △ | 変化なし。議事録の部長発言は固定文。招集はキーワードの部分一致（社内ツールでも「勤怠」で法務部が出席。これは妥当） |
| 部長 | △＋ | △＋ | 変化なし（既定でプロファイル無し・head_llm オフ。社長の判断待ち）。今回は部長プロファイル入りの再確認はしていない（T2-S6 の #10 で確認済み） |
| 部（7部） | ○ | ○ | 変化なし |
| 課 | ○ | ○ | 変化なし。改訂タスクにも部/課が付いている（営業部／営業課など） |
| 専門職 | △ | △＋ | 表示名は修正された。**ただし「E2E / 受け入れ確認」は今も `coding_worker` の担当**（DB で確認。検証は test_reviewer と security_reviewer が別に付く） |
| 部門の成果物 | △＋ | **○−** | モックの部門作業が決まった内容の要約を返すようになった。要約が DB に保存され、自問監査のプロンプトに入ることを **E2E で確認した**。残り: 成果物はファイルではなく要約だけ（社長の判断待ちの3） |
| 全体の完走（既定設定） | △ | △ | 変化なし。社内ツールは 40 回でぎりぎり完了、SaaS は 40/40 で予算待ち。1時間後に再開する運用だが、そのとき案内どおり `--project` を付けずに実行すると完了処理が走らない（N-1）。そのため、**既定の手順だけでは SaaS の依頼をリリース候補まで持っていけない** |

## 新しく見つかった課題
- **N-1【中】`scheduler continue` を `--project` なしで実行すると、リリース候補が作られない。**
  - `continue_until_gate` は、`project_id` があるときだけ `_project_complete` → DONE とリリース候補の作成を行います。
  - 予算待ちの案内（`human_next_actions`）と停止後の案内は、`ai-company scheduler continue --runner …` を `--project` 無しで示しています。
  - そのため、案内どおりに再開すると、全タスクが DONE でも案件が「進行中」のまま残ります。`status` も「いま承認待ちも実行待ちもありません」と出るだけです。
  - 対応案: (a) 案内に `--project <id>` を付ける。(b) `project_id` が無いときは、DONE の条件を満たした案件ごとに完了処理を行う。
- **N-2【中】完了した案件に `decide` すると、改訂タスクは起票されるが、案件の状態とリリース候補が古いまま。**
  - 案件は DONE、フェーズは「リリース可」、リリース候補は回答の前のもの、のまま残ります。
  - 対応案: 改訂を起票したら案件を ACTIVE に戻す（またはリリース候補を「要更新」にする）。完了後の回答は記録だけにする、という方針もあり得ます。
- **N-3【低】単独の `status` の再開案内が `--runner cursor` で固定。** モックで動かした案件でも cursor と案内されます。直近の実行の runner（executions.runner_kind）から推定するとよいです。

## 変更したファイル
- このレポートだけです。workdir とスナップショットは編集していません。
- スクラッチ領域: `/tmp/claude-1000/-home-ubuntu-workspace-ai-company-design/5a78497d-8090-42ed-bab7-d0f80c089878/scratchpad/t3s4/`
  - `logs/` に各コマンドの出力
  - `internal/` は社内ツールの案件、`saas/` は SaaS の案件（どちらも既定設定）
  - `saas_raised/` は SaaS をコピーして上限 400 にしたもので、設定は `cfg_raised/`
  - `ac.sh` は実行用のラッパー

## 未解決の課題（優先度順）
1. **【高・社長の判断待ち】** `hourly.max_runs` 40 のままでは、SaaS が1回で完了しない（今回 40/40）。社内ツールも 40 回ちょうどで、余裕がない。
2. **【中】N-1**: 予算待ちから案内どおりに再開すると、リリース候補まで行かない。
3. **【中】N-2**: 完了後の `decide` で、案件の状態が戻らない。
4. **【社長の判断待ち】** 部長プロファイルと head_llm（部長が実際に審議するか）、部門の成果物をファイルにするか。
5. **【低】** E2E を test_reviewer（検証課の専門職）に割り当てる件。N-3。
6. 実 Cursor ランナーでの確認はしていません（モックのみ）。1時間待ってからの実時間での再開も確認していません（上限を上げたコピーで代わりに確認しました）。
