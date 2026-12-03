# Turn 4 wave step 3 (mixed)
workers: agent-e, agent-g
schedule: serial(write): agent-g | parallel(read): agent-e

## `agent-e` ROLE `qa.review` MODE `read`

(report: TURN4_WORKER_agent-e_STEP3_REPORT.md)
# TURN4 STEP3 REPORT — agent-e（ROLE: qa.review / MODE: read）

対象（スナップショット `/tmp/herdr-turns-snapshots/118456923149/T4-S3`）:
- **agent-d T4-S2（未報告）**：`services/redact.py` の URI の伏せ字化（Low 4）、`result_parser._err_val` の適用（Low 5）、`secretary.human_next_actions` の自問ループ中の予算待ち案内（R-1）、`tests/test_redaction_and_closure_status.py`
- **agent-c T4-S2**：`prompt_builder` のプロンプト全体の伏せ字化（R-4）、`approval_flow` の escape、`scheduler` の mock スレッドの後始末、`tests/test_goal_redaction_and_mock_cleanup.py`

## 総評
どちらも指示どおりに実装されていて、追加テストも通ります。ただし、**agent-d が追加した汎用の URI パターンは処理時間が入力長の2乗に増える（二乗時間）**ことを見つけました。Worker（LLM）の出力が伏せ字化を通る経路（result_json の保存、parser のエラー文字列、プロンプトの組み立て）で、数十KBの細工した文字列が1回あたり数十秒〜数分の停止を起こします（M-1）。修正は1行で済みます。
そのほかは Low です。

## 指摘（重要度順）

### M-1【agent-d】汎用の URI パターンが二乗時間で、Worker の出力で処理を長時間止められる（PoC で再現）
- 該当: `redact.py` の `(?i)\b([a-z][a-z0-9+.\-]*://)[^\s:/@]+:[^\s/@]+@`
- 原因: `\b` は `.` や `-` の前後ごとに一致を開始できます。そのため `a.a.a.…`（または `aa-bb-cc-…`）のような長い連続部分では、開始位置ごとに `[a-z0-9+.\-]*` が末尾まで走査され、O(n²) になります。パターンごとの計測で、遅いのはこの1本だけでした（ほかのパターンは線形）。
- 計測（スナップショットで `redact_text` を直接実行）:
  | 入力 | 時間 |
  |---|---|
  | `"a."*5000`（1万字） | 0.70秒 |
  | 4万字 | 10.8秒 |
  | 8万字 | 39.9秒 |
  | base64 6万字、ファイルパスの列 4.3万字 | 0.03秒（現実的な入力では問題なし） |
- 影響する経路（どれも Worker / LLM が値を決められる）:
  - `workers.py:865` `result_json = redact_obj(result_json)`：Cursor の結果 JSON 全体。PoC では summary 4万字で 9.5秒。
  - `result_parser._err_val`：**伏せ字化してから切り詰めている**（`single_line(redact_text(str(value)))[:limit]`）。PoC では不正な `status` 4万字で `parse_structured_result` が 11.5秒。
  - `prompt_builder`（R-4 で、全タスクのプロンプトを組み立てるたびに通るようになった）、`closure_loops` / `department_orders` / `head_briefs` の伏せ字化。
- 普通の出力では起きません。ただし、プロンプト・インジェクションや暴走した LLM の出力で、Scheduler や終了処理を数分単位で止められます（可用性）。
- 修正案（どちらか、両方が望ましい）:
  1. パターンを線形にする：`\b` を `(?<![a-z0-9+.\-])` に変え、スキームの長さを `{0,31}` に制限する。例：`(?i)(?<![a-z0-9+.\-])([a-z][a-z0-9+.\-]{0,31}://)[^\s:/@]+:[^\s/@]+@`
  2. `_err_val` は**切り詰めてから**伏せ字化する（例：`str(value)[:200]` → redact → single_line → `[:limit]`）。
  - 回帰テストとして、`redact_text("a."*20000)` が1秒未満であることを加える。

### L-1【agent-d】DB/ブローカーの URI は、資格情報が無くても全体が `***` になり、その後ろの文字も消える
- `redis://localhost:6379/0 を使う` → `redis://*** を使う`、`ldap://dc.example.local` → `ldap://***`。資格情報の無い接続先まで隠れます。
- R-4 でプロンプトも伏せ字化されるようになったため、**Worker が受け取る仕様**（「Redis は redis://localhost:6379 を使う」など）からも消えます。安全側の誤りですが、作業の品質に影響し得ます。
- `[^\s]+` が引用符や読点の後ろまで飲み込みます：`"postgresql://u:p@h/d"` → `"postgresql://***`（閉じ引用符が消える）、`postgresql://u:p@h/d,次へ` → `postgresql://***`（「,次へ」が消える）。
- 修正案：資格情報（`user:pass@`）があるときだけ隠す汎用パターンに一本化する。または値の終端を `[^\s"'<>,、。]+` にする。

### L-2【agent-d】自問ループ中の予算待ちの判定は、費用上限で「次のタスクの見積もり」を考慮しない
- `human_next_actions` の `budget_window_wait(session)` は `next_cost` を渡していません。T2 で agent-g が追加した `next_cost` を使わないため、費用上限で DEFER されているが「使用額は上限未満」の範囲では、予算待ちと判定されません（既定の費用上限は 0 なので、既定の設定では起きない）。
- 回数上限（既定で効くもの）は正しく判定されます。テスト `test_status_shows_budget_wait_during_closure_loop` で確認されています。

### L-3【agent-c】mock スレッドの例外は、サーキットブレーカーの失敗回数に数えられない
- `_recover_unfinalized_mock_job` は再試行と BLOCKED の扱いはしますが、`cg.record_failure_and_maybe_trip` を呼びません。例外が続いても回路は開かず、再試行の上限（既定2回）でタスクごとに BLOCKED になるだけです。DB のロックが続くような状況での暴走防止としては、呼ぶほうが一貫します。

### L-4【agent-c】R-4 の伏せ字化で、仕様の説明文の一部も変わる（agent-c も注意点として記載）
- 例：objective に `token: JWT を使う` と書くと、Worker には `token=*** を使う` と見えます。T2 の L-3（伏せ字の範囲が広すぎる）が、プロンプトにも及ぶようになりました。安全側の動作なので Low です。使用説明書に「Goal に機密を書かない」とあわせて、伏せ字化される書き方の例を載せると誤解が減ります。

### Info（以前からの問題・今回の範囲外）
- `scheduler._try_prepare`：`cg.reserve_budget` のあとで `assert_dispatch_allowed` が PermissionError を出すと、リースは解放しますが**予約予算を解放しません**（以前からのコード）。拒否が続くと予約が積み上がり、`monthly_spent` の見積もりが膨らみます（費用上限 0 の既定の設定では判定に影響しない）。

### 問題なし・良い点
- **agent-c 修正3**：
  - 並列実行の前に `session.commit()` → `expire_all()` をしているので、後始末の `session.get(Task)` はスレッドが書いた最新の状態を読みます。DONE / CANCELLED は上書きしません。
  - スレッドのセッションのコミット時の例外（DB のロック）も `exec=` が付かないので、後始末の対象になります。
  - Worker の FAILED、予約の解放、retry の加算、上限を超えたら BLOCKED（孤児停止の経路でマネージャーへ移管）、伏せ字化した監査、という流れで一貫しています。
- **agent-c R-4**：Constraints は `json.loads` → `redact_obj` → `json.dumps` で、JSON の形を保っています。伏せ字化は何度かけても同じ結果になる（冪等）ので、伏せ字化済みの President Decisions を二重に通しても問題ありません。プロンプトは `cursor_runner` から `build_task_prompt` だけで組み立てられるので、送信経路が1か所に揃っています。
- **agent-c approval**：`describe_approval_prompt` は `markup=False`、`choice_result_message` は色のタグを残して ID だけを escape しています。
- **agent-d Low 5**：reviewer / judge / supervisor / coding の parser のエラー5か所すべてに `_err_val` が適用されています（M-1 の順序の問題を除く）。
- **agent-d R-1**：`stopped_reason in (None, "closure_running")` のときも予算待ちを判定します。上限未満のときは「自問ループ中」のまま、というテストもあります。
- **agent-d URI**：`https://host:8080/path` や `mailto:` など、資格情報の無い一般の URL は変更されません。`scheme://user:pass@` は、host を残して資格情報だけを隠します（`https://***:***@example.com/x`）。

## 変更したファイル
- このレポート `hub-notes/TURN4_WORKER_agent-e_STEP3_REPORT.md` だけです。workdir とスナップショットは編集していません（計測はスナップショットのソースを `python -I` で読み込んで実行）。

## 実施した検証（スナップショット、workdir の `.venv`、`PYTHONPATH=src:.`、`-p no:cacheprovider`、`PYTHONDONTWRITEBYTECODE=1`）
| 実行 | 結果 |
|---|---|
| `pytest tests/test_redaction_and_closure_status.py tests/test_goal_redaction_and_mock_cleanup.py tests/test_redact.py` | 62 passed |
| `redact_text` のパターンごとの計測（`"a."*5000`） | パターン6（汎用の URI）だけが 2.7秒、ほかは 0.05秒未満 |
| `redact_text` の入力長と時間（1万/4万/8万字） | 0.70秒 / 10.8秒 / 39.9秒（二乗時間） |
| `parse_structured_result`（status 4万字） | 11.5秒 |
| `redact_obj({"summary": 4万字})` | 9.5秒 |
| 現実的な入力（base64 6万字、パスの列 4.3万字） | 各 0.03秒 |
| URI の伏せ字化の実例14件 | L-1 のとおり |
| 全体の pytest | 実行していません（リーダーが 382 passed を確認済み） |

## 未解決事項
1. **M-1 の修正（担当: dev、優先）**：パターンの線形化と、`_err_val` を切り詰めてから伏せ字化する順序への変更。回帰テストに処理時間の上限を加える。
2. L-1（資格情報の無い URI まで隠す、終端の飲み込み）の方針決め。
3. L-2、L-3 は小さな修正で済みます。
4. Info の予約予算の漏れ（以前からの問題）は、別の課題として起票することを推奨します。
5. 実 Cursor ランナーでの確認はしていません。

## `agent-g` ROLE `docs.write` MODE `write`

(report: TURN4_WORKER_agent-g_STEP3_REPORT.md)
# TURN4 STEP3 REPORT — agent-g（ROLE: docs.write / MODE: write）

## 結果
`README.md`・`使用説明書.md`・`09_CLI_AND_USER_EXPERIENCE.md` に、次の内容を反映しました。
- decide（社長の回答）と、完了した案件の再開
- 招集キーワードの強弱（社内向け／社外向けの目印）
- 「Goal に機密・顧客名を書かない（伏せ字化はパターン依存）」という注意
- 社長の判断待ち3件

**コードは変更していません**。コミットもしていません。

### 反映した内容と場所
| 項目 | README.md | 使用説明書.md | 09_CLI_AND_USER_EXPERIENCE.md |
|---|---|---|---|
| Goal に機密・顧客名を書かない（伏せ字化はパターン依存。DB には入力どおりに保存） | 「まず読む」の直下に注意の囲みを追加 | §4.2（`start` の直後）に注意の囲み。匿名化の書き方の例と、書いてしまった場合の失効・再発行・報告の案内つき | 「現在のCLI」の直下に注意の囲み |
| 招集キーワードの強弱、社内向け／社外向けの目印 | 組織表の「招集」列に注記し、「招集の判断（キーワードの強弱）」を新設 | T3 で書いた §5.1 のまま（変更なし） | 「重役会議の招集」節を新設 |
| decide と完了した案件の再開 | decide の説明に「完了済みの案件の再開」を追加 | T3 で書いた §7.7・§7.8 のまま（変更なし） | 「社長の確認事項（decide）と再開」節を新設（status の表示例つき） |
| 社長の判断待ち3件（①部長の権限プロファイル、②hourly `max_runs` 40→60、③部門の成果物を `docs/<部>/` に書き込む） | 「社長の判断待ち（3件）」の表を新設。既存の「未決事項」の各項目に、対応する番号を付けた | §8.1「社長の判断待ちの設定（3件）」の表を新設（判断しない場合の動作と、変更する場合に必要なこと） | 「社長の判断待ち（設定・3件）」の一覧と、§8.1 への参照 |

- 09 では「将来CLI」にあった `status` / `ask` を、実装済みなので「現在のCLI（社長の操作）」に移しました。「将来CLI」には `tell` / `pause` / `resume` / `stop` だけが残っています。
- 判断待ち3件の内容は、`hub-notes/TURN4_WORKER_agent-a_STEP1_REPORT.md`（社長の判断待ち事項）と `agent-b_STEP1_REPORT.md`（8〜10）に合わせました。①には、agent-b の注記（追加すると Goal が部長のプロンプトにも送られる）も入れています。

## 変更したファイル
- `README.md`
- `使用説明書.md`（§4.2 に注意を追加、§8.1 を新設）
- `09_CLI_AND_USER_EXPERIENCE.md`
- `hub-notes/TURN4_WORKER_agent-g_STEP3_REPORT.md`（このレポート）

## 検証
| 確認 | 結果 |
|---|---|
| 伏せ字化の記述を、現在のコードで実行して確認（`redact_text`） | `postgresql://app:…@db` → `postgresql://***`、`暗証番号は1234` → `暗証番号=***`、`APIキー: AKIA…` → 伏せ字、`トークン abcd-…` → 伏せ字。**`山田商事向けの勤怠SaaS` はそのまま**（顧客名は伏せ字にならない、という記述のとおり） |
| CLI のコマンドとオプションの存在 | `ai-company --help` に org / meeting / decide がある。`--no-meeting` と `--all-departments` が cli.py にある |
| 現在の設定値 | `config/budget.yaml` の hourly `max_runs: 40`。`permissions.yaml` に部長ロールのプロファイルは無い（technical_director だけ）。判断待ちの「いまの動作」の記述と一致 |
| コードフェンスの対応 | 3ファイルとも ``` の数が偶数 |
| pytest / ruff / mypy | 実行していません（コードは変更していないため） |

## 未解決の課題
1. 「DB には入力どおりに保存される」は agent-c T4S2 の報告（DB の objective と constraints には秘密が入っていることを確認済み）に基づいています。DB 側も伏せ字にするかどうかは設計上の課題として残っています（文書では、`db-backup` のファイルにも残ると注意しました）。
2. agent-a T4S1 の R-1（自問ループ中に予算待ちになっても、単独で実行した `status` は「人の操作は不要」と案内する）は、まだ修正されていないため文書には書いていません。修正されたら §7.6 を見直す必要があります。
3. O-1（decide による改訂のあと、自問監査はもう一度は回らない）は設計判断の待ちです。文書には書いていません。
4. `OPERATING_FLOW.md` や `概要.md` など、ほかの文書は指示の範囲外なので更新していません。
5. 実際の端末で CLI を動かしての表示の確認はしていません（`--help` とコードの文言で確認しました）。
