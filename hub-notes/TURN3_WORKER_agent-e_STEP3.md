# Turn 3 worker `agent-e` step 3
ROLE: dev.bugfix
MODE: write

(report: TURN3_WORKER_agent-e_STEP3_REPORT.md)
# TURN3 STEP3 REPORT — agent-e（ROLE: dev.bugfix / MODE: write）

agent-c T3S2 の推奨修正 1〜3（rich markup の解釈・クラッシュ対策）を実装し、PoC を回帰テストにしました。**コミットはしていません。**

## 結果

### 修正1：要約を返す関数の出力に `markup=False` を付けた（cli.py の16か所）
`human_summary` / `human_next_actions` / `stuck_trace` / `task_trace` / `answer_question` / `org_chart_text` と `result.summary` を `console.print` するすべての呼び出しに `markup=False` を付けました（`start`、`status`、`status --guide/--debug`、`debug stuck`、`debug task`、`org`、`ask`、`task handoff-manager`、`task fire-supervisor`、`scheduler run-once`、`scheduler continue`、`approval resolve`）。
- 付け漏れを防ぐため、「`console.print(` の第1引数が上の関数で始まる呼び出し」を括弧の対応で機械的に探して付与しました（16件）。

### 修正2：表・一覧・直接埋め込みのエスケープ
| 箇所 | 対応 |
|---|---|
| `approval list` の Table | 4列とも `escape()`。Reason は `escape(single_line(r.reason)[:80])` |
| `start` の計画タスクの一覧 | `markup=False` を付与（ステータスの `[…]` は文字どおりで表示が同じ） |
| `start` の案件名（Goal 由来） | `escape(result.project.name)` |
| `task fire-supervisor` の `root.title` | `escape(single_line(root.title))` |
| `task list --dept` の不明な部のエラー | `escape(dept)` |

### 修正：secretary.py:863 の escape を整理
`human_summary` の「会議の確認事項 #n」で行っていた `escape(q)` を外しました。CLI 側が `markup=False` で出力するようになったため、残すとバックスラッシュがそのまま表示されてしまいます。未使用になった `from rich.markup import escape` も削除しました。

### 修正3：回帰テスト `tests/test_cli_markup_safety.py`（新規、4件）
- PoC と同じデータを使います。タスク名（停止・READY・予算待ち・自問）、Goal、承認理由、監査 metadata、findings、判定の reasons に、`[conceal]…[/conceal]`（偽装）と `[/]`（クラッシュ）を入れます。
- 10コマンド（status / status --debug / debug stuck / debug task / ask×2 / task list / validation status / audit list / approval list）について、次を確認します。
  - すべて **exit 0** であること
  - 出力に出てきたフィールドは、**markup 付きのまま文字どおり**表示されていること
  - 主なフィールド（TITLE / APPR / FIND / JUDGE）が実際に文字どおり表示されていること
- `approval list` の Reason が文字どおり表示されること、`task list --dept "[/]bad"` が終了コード2で、文字どおり表示されること。

## 変更したファイル
- `src/ai_company/cli.py`（`markup=False` を16か所に付与、escape を5か所に追加）
- `src/ai_company/services/secretary.py`（確認事項の `escape(q)` を外し、未使用の import を削除）
- `tests/test_cli_markup_safety.py`（新規）
- `hub-notes/TURN3_WORKER_agent-e_STEP3_REPORT.md`（このレポート）

## 実施した検証（workdir、`.venv`）
| 実行 | 結果 |
|---|---|
| `pytest tests/test_cli_markup_safety.py` | 4 passed |
| `pytest -q --ignore=tests/live`（全体） | **314 passed**（136秒）。既存の `test_meeting_followups` / `test_meeting_decide` / `test_injection_minutes_and_markup`（確認事項の文字どおり表示）も通過 |
| `ruff check src tests` | All checks passed!（途中で出た E501 と F401 を修正済み） |
| `mypy src` | Success（46ファイル） |

## 未解決事項
1. **修正前のコードで新しいテストが失敗することは、時間の都合で確認していません。** agent-c の PoC は、修正前のコードで同じデータを使い、exit 1 と解釈を再現しています。
2. 根本対策（推奨4：`Console(markup=False)` を既定にして、色を付ける箇所だけ `Text.from_markup` にする）は未実施です。今後、`console.print(f"...{worker由来}...")` を新しく書くと、同じ問題が再発し得ます。
3. `doctor` の Table、`budget` の表示、`validation status`（dict を Pretty で表示）は、Worker 由来の文字列を markup として出さないので対象外にしました。
4. 実際の端末での表示（OSC8 のリンクなど）は確認していません。CliRunner の出力だけで判定しています。
