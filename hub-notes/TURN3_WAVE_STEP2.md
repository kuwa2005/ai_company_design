# Turn 3 wave step 2 (mixed)
workers: agent-b, agent-g, agent-c, agent-d
schedule: serial(write): agent-b → agent-g | parallel(read): agent-c, agent-d

## `agent-b` ROLE `dev.bugfix` MODE `write`

(report: TURN3_WORKER_agent-b_STEP2_REPORT.md)
# TURN3 agent-b STEP2 レポート（ROLE: dev.bugfix / MODE: write）

## 結果
agent-a T3-S1 の残課題3「head_brief が READY のまま残ると、自問ループが待ち続ける」を修正しました。コミットはしていません。

- **原因**：`closure_loops.maybe_spawn_closure_loop` は、`open_head_briefs`（DONE / CANCELLED 以外の所見）が1件でも残っていると自問ループを起票しません。一方、`settle_stalled_head_briefs` が閉じるのは BLOCKED / FAILED / DEFERRED_BUDGET だけでした。そのため、Scheduler に起動してもらえない所見（Policy の拒否、Cost の DENY、ロールの枠など）は READY のまま残り、**自問ループもリリースも永久に止まる**状態でした。
- **修正**：`settle_stalled_head_briefs` は、実装が完了して自問ループに入る直前のチェックで、Scheduler の1サイクルにつき1回呼ばれます。ここで次のように扱います。
  - BLOCKED / FAILED / DEFERRED_BUDGET → 従来どおり、すぐにテンプレートへフォールバックして CANCELLED にする（指示にあった「DEFER」はここに含まれます）。
  - **READY / WAITING / BACKLOG → `constraints.wait_cycles` を1つ増やす。`head_llm.max_wait_cycles`（既定 3）に達したら、テンプレートへフォールバックして CANCELLED にする**（監査の reason は `stalled_waiting:READY:<n>cycles`）。
  - RUNNING → 数えない（Worker が担当中のため。lease やゾンビの回収は既存の cleanup の担当）。
- 数え始めるのは「実装が完了した後」からです。実装中に部長所見が並行して走っている間は数えないので、正常に動いている部長を早まって打ち切ることはありません。
- `max_wait_cycles: 0` にすると、自問ループ直前に未着手の所見があれば、すぐにフォールバックします。

## 変更したファイル
- `src/ai_company/services/head_briefs.py`：`_WAITING` を追加し、`settle_stalled_head_briefs` に待機サイクルの計数とフォールバックを追加
- `src/ai_company/config.py`：`HeadLLMConfig.max_wait_cycles: int = 3`（0 以上）
- `config/settings.yaml`：`executive_meeting.head_llm.max_wait_cycles: 3`（コメント付き）
- 新規 `tests/test_head_brief_wait.py`（5件）
  - READY の所見は1回目・2回目は待ち（`wait_cycles` が 1、2 と増える）、3回目でフォールバックしてテンプレートの Work Order を起票する。その部門作業が DONE になれば、自問ループが起票される
  - RUNNING の所見は数えない
  - `max_wait_cycles=0` ならすぐにフォールバックする
  - 実装中（自問ループのゲートの手前）は数えない
  - **E2E**：部長所見を起票した後に部長のプロファイルを外し、Policy に拒否され続ける状態を作る → `run_autonomous`（mock）がリリース候補まで完走し、所見はすべて CANCELLED、部門作業はすべて DONE

## 検証（実施したもの）
- `pytest tests/test_head_brief_wait.py` → 5 passed
- **修正が効いていることの確認**：E2E テストのしきい値を `max_wait_cycles=10000`（＝事実上フォールバックしない）にして実行すると、`release_candidate_id is None` で**失敗**しました（修正前の症状）。確認後、元の値（2）に戻しています。
- `pytest -q`（全体）→ **293 passed, 3 skipped**
- `ruff check src tests` → All checks passed
- `mypy src` → Success（46ファイル）
- 実際の Cursor ランナーと CLI の手動 E2E は実施していません（mock の自動実行の E2E はテストで確認しています）。

## 未解決の課題
1. 待機を数える単位は「自問ループのゲートを確認した回数」（＝実装完了後の Scheduler のサイクル数）で、実時間ではありません。実際の Cursor ではサイクルの間隔が長いので、既定の 3 で十分と見ていますが、運用で見直す余地があります。
2. 実装が完了する前から所見が永久に READY のままでも、実装中は何も知らせません（数え始めるのは実装完了後）。必要なら status に「部長所見が未着手のまま N 件」を出すとよいです。
3. 部長のプロファイルが無いために所見が起票されない件（head_llm を有効にしてもスキップされる件）は、社長の判断待ちのまま（T3-S1 の判断待ち 1）で、今回の範囲外です。
4. 文書（使用説明書の §8、07 の head_brief の節）への `max_wait_cycles` の追記は未着手です。
5. コミットはしていません。

## `agent-g` ROLE `dev.implement` MODE `write`

(report: TURN3_WORKER_agent-g_STEP2_REPORT.md)
# TURN3 STEP2 REPORT — agent-g（ROLE: dev.implement / MODE: write）

## 結果
重役会議の招集キーワードを「強いキーワード」と「弱いキーワード」に分けました。社内ツールの依頼では、営業部・マーケティング部が招集されなくなりました。コミットはしていません。

### 方針
- `Department` に `weak_keywords` を追加しました。弱いキーワードは、社内ツールの依頼でも出てきやすいあいまいな語です。依頼文に社内向けの目印（`INTERNAL_MARKERS`）があるときは、弱いキーワードでは招集しません。
  - 社内向けの目印：社内、社員向け、社員用、自社用、自社内、部内、内部向け、内製、internal、in-house
- 強いキーワード（`keywords`）は、社内向けの依頼でも招集します。営業部の強いキーワードは「売る意図」を表す語だけにしたので、「社内ツールを作って外部にも販売したい」では営業部が招集されます。
- 「売」1文字のキーワードは削除しました（「売上集計」に誤って反応していたため）。

| 部 | 強いキーワード（常に招集） | 弱いキーワード（社内向けの依頼では無視） |
|---|---|---|
| 営業部 | 営業、販売し、販売す、外販、売って、売る、売れ、売り出、商談、見積、有料、課金、sales | 販売、顧客、提案、契約、customer、saas、サービス |
| マーケティング部 | マーケ、市場、集客、広報、ブランド、ランディング、商品企画、marketing | 企画、ユーザー、saas、サービス |

- 招集の判定は、`org.summon_hits(dept, goal)` と `org.is_internal_goal(goal)` に分けました。`executive_meeting.select_attendees` はこれを使います。
- 弱いキーワードには一致したが、社内向けのため招集しなかった部は、欠席の理由を「社内向けの依頼のため招集せず（完了前の自問ループでは点検する）」と明記します。
- 法務部・運用保守部・開発部・品質保証部のキーワードは変えていません。

### 判定例（実行して確認済み）
| 依頼 | 営業 | マーケ |
|---|---|---|
| 社内用のCLIツールを作る | × | × |
| 社内向けの売上集計ツールを作る | × | × |
| 社内のユーザー管理サービスを作る | ×（社内向けのため） | ×（社内向けのため） |
| 社員向けの顧客管理ツール（提案履歴つき） | ×（社内向けのため） | × |
| 社内用の販売管理システムを作る | × | × |
| 社内ツールを作って外部にも販売したい | ○ | × |
| 顧客向けの勤怠管理Webサービスを作って販売したい | ○ | ○（従来どおり） |
| ユーザー向けの家計簿アプリ | × | ○ |

## 変更したファイル
| ファイル | 内容 |
|---|---|
| `src/ai_company/org.py` | `Department.weak_keywords`、`INTERNAL_MARKERS`、`is_internal_goal()`、`summon_hits()` を追加。営業部・マーケティング部のキーワードを強い／弱いに分け、「売」1文字を削除 |
| `src/ai_company/services/executive_meeting.py` | `select_attendees` で `summon_hits` を使うようにした。社内向けの依頼で招集しなかった部には、その理由を書く |
| `tests/test_meeting_summon.py`（新規） | 17件。社内ツールの依頼9件で営業・マーケが招集されないこと。社外向けや販売の意図がある依頼6件で、期待どおりの部が招集されること。欠席理由の文言。強いキーワードと弱いキーワードが重複しないことと、「売」1文字を使わないこと |

## 検証（workdir、`.venv`）
| 実行 | 結果 |
|---|---|
| `pytest tests/test_meeting_summon.py` | 1回目は1件失敗。「新サービスのランディングページを作る」で営業部も招集されたため。社外向けの新サービスなので営業部が出席するのは妥当と判断し、テストの期待値を `{sales, marketing}` に直した。修正後は 17 passed |
| `pytest -q --ignore=tests/live`（全体） | **310 passed**（132秒）。既存の会議・部門作業・head_brief のテストに影響なし |
| `ruff check src tests` | All checks passed! |
| `mypy src` | Success（46ファイル） |

## 未解決の課題
1. 判定はまだ部分文字列の一致です。「社内」を含む社外向けの依頼（例：「社内SEの方々に販売する」）は、強いキーワードで営業部が招集されるので問題ありません。一方「社内報アプリをユーザーに提供」のような文は、社内向けとしてマーケティング部を呼びません。完全な判定には、LLM か明示的なフラグ（例：`start --internal` / `--external`）が必要です。
2. 法務部の「契約」「勤怠」などや、運用保守部の「権限」は、社内ツールでも招集されます（社内でも法務・運用の論点はあるため、意図どおりにしています）。
3. 自問ループの営業監査・保守監査は、招集の判定とは関係なく動きます（`skip_phases` の設定で省略できる）。社内ツールでは営業監査を自動で省略する、といった連動は範囲外のため入れていません。
4. 実際に CLI の `meeting` を手で実行しての確認はしていません（pytest で `select_attendees` と既存の CLI テストが通ることは確認済み）。

## `agent-c` ROLE `sec.audit` MODE `read`

(report: TURN3_WORKER_agent-c_STEP2_REPORT.md)
# TURN3 STEP2 REPORT — agent-c（ROLE: sec.audit / MODE: read）

## 結論
- 監査対象: スナップショット `/tmp/herdr-turns-snapshots/118456923149/T3-S2` の `src/ai_company/cli.py` のうち、ask / debug / status / task 系と、それらが出力する文字列を作る関数（`secretary.py`、`debug_trace.py`）。
- **Worker 由来の文字列が、rich の markup として解釈される箇所が多数残っています。** 対策済みなのは次の3つだけです。
  - `task list` の Title 列（`escape(single_line(...))`）
  - `status` の会議の確認事項（`escape(q)`）
  - `markup=False` を付けた11か所（start の部長所見や部門作業、org、meeting、decide）
- **実測した結果：**
  - 括弧を含む文字列だけで、`status` / `status --debug` / `debug stuck` / `debug task` / `ask` / `approval list` の6コマンドが `MarkupError` で**異常終了**しました。例: `Fix [/login] route` という、ごく普通のタスク名。
  - `[conceal]…[/conceal]` や `[link=…]` などのタグは、エラーにならずに**黙って解釈され**、文字が消えたりリンクに化けたりします。
  - 悪意が無くても、`list[str]` や `配列 [i]` は `list` / `配列 ` と**文字が欠けて**表示されます。
- 重要度: **High**（日常の運用コマンドが、Worker の出力1つで使えなくなる。DB を直さない限り続く）。
- 編集はしていません。

## 何が起きるか（rich 15.0.0 で実測）
| 入力（Worker 由来の文字列） | 表示 |
|---|---|
| `Fix [/login] route` / `[/api/users] 修正` | **MarkupError**（閉じタグに対応する開きタグが無い）→ コマンドが exit 1 |
| `[/]x` | **MarkupError**（閉じるものが無い） |
| `list[str] 型` / `配列 [i] の境界` / `tests [x] done` | `list 型` / `配列  の境界` / `tests  done`（文字が消える） |
| `[conceal]秘密[/conceal]` | 文字が見えなくなる（端末によって異なる） |
| `link [link=https://evil.example]here[/link]` | `here` が OSC8 のハイパーリンクになる（フィッシングに使える） |
| `[bold red]承認済み[/bold red]` | 装飾が付く（表示の偽装） |
| `:warning:` | 絵文字 ⚠ に置き換わる（影響は小さい） |

Worker 由来の文字列が入る主な経路（コードで確認済み）:
- **タスク名**: 自問ループの `proposed_tasks`（`closure_loops.py:461`。`single_line` だけで括弧はそのまま）、判定の repair タスク、部長所見の Work Order（`result_parser.py:449`。`single_line` だけ）
- **承認理由**: `escalation.py:106` が `title={task.title}` を埋め込む。`validation.py:749` が判定の reasons を埋め込む
- **ValidationResult.findings**（レビュー Worker の出力）、**JudgeDecision.reasons**（判定 Worker の出力）、**監査の metadata**（Worker の出力を含む）

## 一覧（コマンド × 出力元 × 箇所）

実測の凡例: ✗ = 解釈される／MarkupError になる、✓ = 文字どおり表示される（安全）。

| # | コマンド | `cli.py` の行 | 出力する関数 | 解釈される Worker 由来のフィールドと位置 | 実測 |
|---|---|---|---|---|---|
| 1 | `status` | 345 | `human_summary` | 自問タスク名 `secretary.py:841`、案件名・目標 `:795/:797`（社長の入力） | ✗ 異常終了 |
| 2 | `status` | 348 | `human_next_actions` | 停止・予算待ち・実行待ち・検証待ち・実行中のタスク名 `:1209/:1232/:1238/:1245/:1253`、承認理由の説明 `_explain_block_reason`（`r[:120]` を埋め込む `:1109`）`:1270` | ✗ |
| 3 | `status --debug` / `debug stuck` | 351 / 364 | `stuck_trace` | `responsibility_digest` のタスク名 `secretary.py:977-1031`、承認の説明 `:1043`、`debug_trace.py:204`（承認の説明）`:221`（FAILED のタスク名）`:250`（residual のタスク名） | ✗ 異常終了 |
| 4 | `debug task` | 373 | `task_trace` | `debug_trace.py:65` タスク名、`:93` findings、`:104` 判定の reasons、`:120` 承認の説明、`:160` 監査の metadata | ✗ 異常終了（ZZTITLE / ZZAPPR / ZZAUDIT / ZZFIND / ZZJUDGE がすべて解釈された） |
| 5 | `ask` | 456 | `answer_question` → `human_summary` | #1 と同じ | ✗ 異常終了 |
| 6 | `approval list` | 856 | Table の `r.reason[:80]` | 承認理由（タスク名と判定の reasons を含む） | ✗ 異常終了 |
| 7 | `start`（表示部） | 269-272 | 計画タスクの一覧 | `t.title`（秘書のテンプレートなので今は安全。ただし `markup=False` が無い） | 未実測（低） |
| 8 | `start` | 225 | 案件名 | `result.project.name`（社長の Goal 文から作る） | 社長の入力（低） |
| 9 | `start --autonomous` / `--dispatch` | 311, 313, 329 | `human_summary` / `human_next_actions` | #1、#2 と同じ | ✗（同じ関数） |
| 10 | `task handoff-manager` | 579 | `human_next_actions` | #2 と同じ | ✗（同じ関数） |
| 11 | `task fire-supervisor` | 615 / 620 | `root.title` を直接埋め込む＋ `human_next_actions` | タスク名 | ✗（コード上） |
| 12 | `scheduler run-once` / `continue` | 652 / 705 | `human_next_actions` | #2 と同じ | ✗（同じ関数） |
| 13 | `exception_digest`（status の「例外」欄） | — | `secretary.py:1060`（停止タスク名）、`:1064`（`a.reason[:80]`） | タスク名・承認理由 | ✗（#1 の出力に含まれる） |

**安全と確認したもの:**
| コマンド | 理由 |
|---|---|
| `task list` | Title を `escape(single_line())` している（実測 ✓）。`部／課` 列は固定の組織名 |
| `validation status` | dict を `console.print(dict)` で表示 → rich の Pretty で表示され、markup として解釈されない（実測 ✓） |
| `audit list` | 時刻・イベント名・actor・target だけを表示し、metadata は出さない（実測 ✓） |
| `scheduler run-once` の `console.print(d)` | `d` は dict → Pretty で表示（コード上 ✓） |
| `org` / `meeting` / `decide` / start の部長所見・部門作業 | `markup=False` |
| `status` の会議の確認事項 | `escape(q)`（`secretary.py:863`） |

**cli.py の中で、社長自身の入力を markup として扱っている箇所**（Worker 由来ではないので参考）:
- `task list --dept` のエラー表示 `cli.py:524`（`{dept}`）
- `decide` のエラー `cli.py:436`（`{exc}`。中身は番号の文字列だけ）

## 推奨する修正（実装は別のステップ）
1. **最小で効果が大きい修正**: 文章の要約を返す関数の出力には、markup が意図的に含まれていません。そこで、`cli.py` のうち `human_summary` / `human_next_actions` / `stuck_trace` / `task_trace` / `answer_question` / `org_chart_text` を出力する `console.print` に、すべて `markup=False` を付けます（cli.py の 283, 311, 313, 329, 345, 348, 351, 364, 373, 379, 456, 579, 620, 652, 705, 884 付近）。
   - 注意: `secretary.py:863` の `escape(q)` は、`markup=False` にするとバックスラッシュが文字どおり表示されます。`escape` を外すか、`markup=False` に統一する必要があります。
2. `approval list` の Table のセル（`r.reason[:80]`）、`fire-supervisor` の `root.title`、`start` の計画タスク一覧（269-272）には、`escape()` を付けるか、`Text(...)` で渡します。
3. 再発を防ぐテスト: タスク名・承認理由・findings・判定の reasons・監査の metadata に `Fix [/login] route` と `[conceal]X[/conceal]` を入れ、上の各コマンドが exit 0 で、文字どおり表示されることを確認する（下の PoC をそのままテストにできます）。
4. 根本対策の案: `Console(markup=False)` を既定にして、色を付けたい箇所だけ `Text.from_markup` を使う。差分は大きくなりますが、漏れを防げます。

## 実施した検証
| 実行 | 結果 |
|---|---|
| cli.py の `console.print` 91 か所と `Table.add_row` を、関数ごとに一覧にした（awk） | 上の一覧 |
| PoC（spoof）: 10個のフィールドに `[conceal]ZZ<field>[/conceal]` を入れ、10コマンドを CliRunner で実行 | status は GOAL / TITLE / CLOSURE / READYT / APPR / DEFER、`status --debug` は加えて AUDIT / FIND / JUDGE が解釈された。task list / validation status / audit list は安全 |
| PoC（crash）: 同じフィールドに `[/]ZZ<field>` を入れた | status / `status --debug` / debug stuck / debug task / ask（2種）/ approval list が **exit 1（MarkupError）** |
| rich を直接呼んだ確認（`python -I`） | 上の「何が起きるか」の表のとおり |

- PoC は `/tmp/claude-1000/-home-ubuntu-workspace-ai-company-design/5a78497d-8090-42ed-bab7-d0f80c089878/scratchpad/t3s2/test_poc_markup.py` にあります（スナップショットで `-p tests.conftest --rootdir=. -c /dev/null` を付けて実行）。
- 実行環境: workdir の `.venv`、`PYTHONPATH=<snapshot>/src:<snapshot>`。

## 変更したファイル
- このレポートだけです。workdir とスナップショットは編集していません（PoC はスクラッチ領域）。

## 未解決の課題
1. 上の修正 1〜3 の実装（担当: dev）。
2. 調査の範囲は cli.py 経由の表示です。`progress.emit` は `print()` で出しているので、rich は通りません（安全）。ただし、制御文字の扱いは `single_line` に依存しています。ANSI エスケープの直接出力は今回の対象外です。
3. `doctor` の Table（`c.detail`）は環境やパスの文字列で、Worker 由来ではないため対象外にしました。
4. 実際の端末で OSC8 のリンクを表示する確認はしていません（rich の仕様上、リンクになります）。

## `agent-d` ROLE `qa.review` MODE `read`

(no report file; screen tail)
    更）をレビューし重要度付き報告。編集禁止。
  When done, write your report for the leader
  to /home/ubuntu/workspace/ai_company_design/h
  ub-notes/TURN3_WORKER_agent-d_STEP2_REPORT.md
  (markdown: result, files changed,
  verification run and outcome, open issues).
  The runner reads that file, not your screen.
  Do not commit unless asked.

  Ran 5 shell commands

● レビューを続けています。テスト・ruff・mypy
  をスナップショットで実行します。

  Ran 1 shell command

● テストの完了を待っています。

  Read 1 file, ran 2 shell commands

● スナップショットでの全テスト実行と、修正の効果
  を確かめる再現スクリプトがバックグラウンドで動
  いています。終わったら結果を確認し、報告書を書
  きます。

✻ Churned for 2m 51s · done 0:59 · 1 shell still
  running

────────────────────────────────────────────────
❯
────────────────────────────────────────────────
  ⏵⏵ auto mode on · 1 shell · ↓ to manage
