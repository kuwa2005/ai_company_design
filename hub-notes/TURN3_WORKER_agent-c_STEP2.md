# Turn 3 worker `agent-c` step 2
ROLE: sec.audit
MODE: read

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
