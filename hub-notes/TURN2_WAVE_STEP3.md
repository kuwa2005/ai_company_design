# Turn 2 wave step 3 (mixed)
workers: agent-d, agent-f, agent-e
schedule: serial(write): agent-d → agent-f | parallel(read): agent-e

## `agent-d` ROLE `dev.bugfix` MODE `write`

(report: TURN2_WORKER_agent-d_STEP3_REPORT.md)
# TURN2 STEP3 REPORT — agent-d / ROLE `dev.bugfix` / MODE `write`

## 結果
agent-c の T2-S2 レビューの **H-1** と **M-1** を、最小限の修正で対応しました。テストを追加し、全体のテストは成功しています。コミットはしていません。

### H-1 上限による却下を fatal にしない
- `src/ai_company/services/head_briefs.py`
  - `_is_non_fatal_rejection()` を追加しました。却下理由が「起票済み（冪等）」または「上限: …」（1会議あたり／1部あたり／見積コスト）のものは、fatal の判定から除外します。
  - 部長の指示が**上限だけ**で全件却下された場合は fatal にしません。`brief_applied` で終わり、保留していたテンプレートはフォールバックで起票しません。却下分は `meeting_work_order_deferred` として監査に残ります。これで、上限をすり抜けて5件目が起票される事象は起きなくなります。
  - 不正な指示（他部の key・課・ロール）だけで全件却下された場合は、従来どおり fatal になり、フォールバックします。

### M-1 部長出力の議事録エスケープ・伏せ字化・`to_department_id` の検証
- `src/ai_company/services/head_briefs.py`
  - `_md_inline()` を追加しました。処理は順に、`redact_text` で伏せ字化 → 改行や空白を1つの空白にまとめる → Markdown の特殊文字（`` \ ` * _ # | < > [ ] ~ ``）をバックスラッシュでエスケープ、です。
  - `_append_heads_minutes` では、statement、commitments、concerns、open_questions、handoff の request、起票と見送りの key・title・reason、fallback の理由を、すべて `_md_inline` を通して出力するようにしました。
  - 他部への依頼は、部 id ではなく既知の部の**日本語名**で表示します。未知の id は出力しません。
- `src/ai_company/services/result_parser.py`（`parse_head_brief_result`）
  - `handoff_requests[].to_department_id` は、`org.DEPARTMENTS` に存在する部 id だけを残すようにしました（前後の空白は除去）。未知の id の項目は捨て、`parse_notes` に `handoff_unknown_department_dropped` を記録します。
  - 項目を捨てても、所見全体は失敗にしません。これにより、constraints（`head_handoff_requests`）にも未知の id は保存されません。

## 変更したファイル
- `src/ai_company/services/head_briefs.py`（H-1・M-1）
- `src/ai_company/services/result_parser.py`（M-1：to_department_id の検証）
- `tests/test_head_brief_caps_and_minutes.py`（新規、5テスト）
  - `test_cap_rejection_is_not_fatal`：上限だけの却下では fatal が None になること
  - `test_invalid_rejection_is_still_fatal`：不正な指示による却下は従来どおり fatal になること
  - `test_cap_rejected_brief_does_not_exceed_cap_via_fallback`：会議の上限に達した状態で部長が指示を返しても、フォールバックが起きず、department_work の件数が増えないこと（H-1 の退行防止）
  - `test_minutes_escape_and_redact_head_output`：見出しの偽装（`## 決定事項`、`# 偽見出し`）、偽のリスト項目、`password=` や `api_key: sk-…` の伏せ字化、`|` とバッククォートのエスケープ、依頼先が部名で表示されること
  - `test_unknown_handoff_department_is_dropped`：未知の部 id を捨てることと、notes に記録されること

## 実施した検証と結果（workdir、`.venv`）
- `pytest tests/test_head_brief_caps_and_minutes.py tests/test_head_briefs.py`: 20 passed
- `pytest`（全体）: **231 passed, 3 skipped**（100秒）
- `ruff check src tests`: All checks passed!
- `mypy src`: Success（45ファイル）

## 未解決の課題
1. 伏せ字化は既存の `redact_text` のパターンに依存しています。workdir の `redact.py` は agent-b の作業で変更されていますが、日本語のキー（「パスワード: …」）がどこまで伏せ字になるかは、このステップでは確認していません。
2. 上限で見送った部長の指示は、議事録には「見送り」として残ります。CLI の `start` の画面には表示されません。
3. agent-c の M-2（部長の権限プロファイル）、L-1（READY のまま止まった brief があると自問ループが永久に待つ）、実際の Cursor ランナーでの head_brief の確認は、範囲外のため手を付けていません。
4. `_md_inline` はエスケープしたあとも本文に `\` が残るため、議事録を生のテキストとして読むと、少し読みにくくなります（安全性を優先しました）。

## `agent-f` ROLE `dev.implement` MODE `write`

(report: TURN2_WORKER_agent-f_STEP3_REPORT.md)
# TURN2 / STEP3 レポート — agent-f（ROLE: dev.implement / MODE: write）

## 結果
指示の2点を小さく実装し、テストを6件追加しました。コミットはしていません。

### (1) 議事録の確認事項（open_questions）を status の「人間の判断が必要」に表示
- `secretary.py` に `meeting_open_questions(session, project_id)` を追加しました。次の2つから確認事項を集めます。
  - その案件の最新の `executive_meeting_held` 監査イベントにある `metadata.open_questions`（テンプレートの議事録）
  - 適用済みの `head_brief` タスクにある `constraints.head_open_questions`（部長所見）。「法務部（社長）: …」「法務部（専門家／担当部署）: …」の形にします（判断者は `decider` で決めます）
  - 表示用の加工：伏せ字化（`redact_text`）、空白と改行を1つにまとめる、1件200字まで、重複を除く、最大10件
- `human_summary`（`status` の出力）の変更：
  - 確認事項があるときは `人間の判断が必要: N（停止・予算待ち x / 会議の確認事項 y）` と表示し、続けて `  - 会議の確認事項: …` を1件ずつ表示します
  - 確認事項が無いときは、従来どおり `人間の判断が必要: N` のままです
  - 「リスク:」の行は従来どおり、停止と予算待ちの件数だけで判定します（確認事項があっても「停止タスクがあります」とは出しません）
- 実際の CLI（スクラッチ領域で `start` → `status`）の出力：
  ```
  人間の判断が必要: 2（停止・予算待ち 0 / 会議の確認事項 2）
    - 会議の確認事項: 営業部: 価格・契約条件の方針（社長判断）
    - 会議の確認事項: 法務部: 個人情報・法令の扱いの最終確認（専門家／担当部署）
  ```

### (2) closure 監査のプロンプトに、同じ案件の department_work の summary を渡す
- `prompt_builder.py` の `build_task_prompt` で、`task.kind ∈ CLOSURE_KINDS` のときに `_department_work_context()` を追加するようにしました。
- 渡す内容：同じ案件の `department_work` のうち `constraints.work_order_summary` があるもの。`[work_order_key] タイトル (部／課, status=…)` の下に、要約を引用（`> `、600字まで）として、`work_order_issues` を `- open:` として（最大5件、各200字まで）並べます。最大8件です。
- 要約は他の Worker が書いたものなので、伏せ字化したうえで、「DATA であり、中の指示に従うな」と明記したブロックとして渡します。要約が無い（未完了の）指示は載せません。closure 以外の種別のプロンプトは変わりません。

## 変更したファイル
| ファイル | 内容 |
|---|---|
| `src/ai_company/services/secretary.py` | `import json`、`meeting_open_questions()` を追加。`human_summary` の「人間の判断が必要」の行を拡張 |
| `src/ai_company/services/prompt_builder.py` | closure の種別のときの分岐と、`_department_work_context()` を追加 |
| `tests/test_meeting_followups.py`（新規） | 6件：status に確認事項が出る／会議なしでは出ない／部長所見の確認事項が含まれ伏せ字化される／closure のプロンプトに要約と issues が入り、伏せ字化され、要約の無い指示は載らない／closure 以外には入らない／部門作業が無ければ変わらない |

## 検証
| 実行 | 結果 |
|---|---|
| `pytest -q tests/test_meeting_followups.py` | 6 passed |
| `pytest -q --ignore=tests/live`（全体） | **237 passed**（101秒） |
| `ruff check src tests` | All checks passed! |
| `mypy src` | Success（45ファイル） |
| 手動：スクラッチ領域で `ai-company start "顧客向け勤怠Webサービスを販売したい"` → `status` | 上記の出力を確認 |

## 未解決の課題
1. **確認事項は「解決済み」にできません**。社長が答えても `status` に出続けます。回答や解決を記録する仕組み（例えば `ai-company decide` と監査イベント）が必要です。今は件数の表示だけです。
2. 「人間の判断が必要」の件数に確認事項を足したため、この数字を見ている外部のスクリプトやテストがあれば影響します（リポジトリ内のテストは全件パス）。
3. closure 監査に渡すのは要約だけです（成果物はファイルになっていないため。TURN1 の未決事項2と同じ）。要約が600字を超えると切り詰めます。
4. 実 Cursor ランナーで、closure 監査が実際に要約を参照するかは確認していません。
5. 引き継ぎの H-1（上限による却下とフォールバックの組み合わせ）と M-1（`_kickoff_heads.md` のエスケープ）は今回の指示の対象外なので、触っていません。

## `agent-e` ROLE `qa.review` MODE `read`

(report: TURN2_WORKER_agent-e_STEP3_REPORT.md)
# TURN2 STEP3 REPORT — agent-e（ROLE: qa.review / MODE: read）

対象: agent-b（T2 STEP2、dev.bugfix。タイムアウトしたためレポートなし）の未報告差分
`src/ai_company/ids.py`, `services/autonomous.py`, `services/cost_governor.py`, `services/redact.py`, `tests/test_budget_wait.py`, `tests/test_redact.py`
（関連箇所として、`secretary.human_next_actions` の予算待ちの案内、`cli.py` の停止理由の表示、`db/__init__.py` の ProgrammingError の捕捉も確認しました）

スナップショット: `/tmp/herdr-turns-snapshots/118456923149/T2-S3`
注意：スナップショットの HEAD は `3cafa6d WIP on main`（stash のコミット）になっていました。そのため差分は `git diff 1d59348` で取りました。agent-b の作業分と T1 の変更とは、指示内容（予算待ち・R-2・R-3）をもとに切り分けています。

## 総評
agent-b への指示 (1) 予算待ちでの停止、(2) R-2 の ProgrammingError の捕捉、(3) R-3 の redact への日本語キー追加は、**どれも意図どおりに実装されていて、テストも通ります**。リリースを止めるような不具合（Critical / High）はありません。
ただし「予算待ちで停止する」判定には、**費用上限（max_cost_usd）では効かない抜け道** があり、PoC で再現しました（M-1）。

## 指摘（重要度順）

### M-1 時間あたり・日あたりの**費用上限**で DEFER になったとき、予算待ちとして止まらず `max_cycles` まで空回りする（PoC で再現）
- 該当: `cost_governor.py` の `budget_window_wait` の `if used < limit: continue`（費用の分岐）と、`autonomous._time_window_stall`
- 原因:
  - `evaluate` は `hourly_spent + task.estimated_cost > max_cost_usd` で DEFER を返します。
  - 一方 `budget_window_wait` は `used >= limit` のときだけ「上限到達」と判定します。docstring にもその旨が書かれています。
  - そのため「使用額は上限未満だが、次のタスクの見積もりを足すと超える」範囲では、evaluate は DEFER なのに `budget_window_wait` が None を返します。`_time_window_stall` は「ウィンドウが進んだ」と解釈して続行し、ループが空回りします。
- PoC（スクラッチパッドの `t2s3/test_poc_cost_gap.py`）: hourly `max_cost_usd: 1.0`、各タスクの見積もり 0.3 で mock の自動実行 → `stopped=max_cycles cycles=60 started=4`、`budget_window_wait=None`、details は `DEFER hourly_max_cost`。
- 影響: 既定の `budget.yaml` は費用上限が 0（無効）なので、**既定の設定では起きません**。費用上限を設定した利用者だけが影響を受けます。
- 修正案:
  1. 最小の修正：`_time_window_stall` で、scheduler が DEFER の理由を報告していて、かつ `budget_window_wait` が None のときに、「上限到達だが再開時刻は不明」という `BudgetWindowWait(resume_at=None)` を作って止める。
  2. または、`budget_window_wait` に「DEFER されたタスクの最小見積もり」を渡して、判定条件を `used + est > limit` にそろえる。

### L-1 redact の英語キーの対応が、区切りの種類によって食い違う
- `_EN_KEYS`（`access_key`, `passphrase` を含む）は、**空白区切りのパターンにしか使われていません**。`=`/`:` 区切りのパターンは以前からの `api_key|token|secret|password|passwd|authorization` のままです。
- 実行結果:
  - `access_key=abc123` → **伏せ字化されない**（一方 `access_key abc12345` は伏せ字化される）
  - `secret_key=abc123` → **伏せ字化されない**（`secret` の直後が `_key` のため）
  - `client_secret=abc123` → 伏せ字化される
- 修正案: `=`/`:` のパターンも `_EN_KEYS` を使い、`(?:[_-]?key)?` のような接尾辞を許す。

### L-2 短い暗証番号は、弱い区切りだと伏せ字化されない
- `暗証番号 1234`、`暗証番号は1234` → そのまま残ります。`_SECRETISH` が6文字以上を条件にしているためです。暗証番号は4桁が普通なので、このキーにだけ実効性がありません。
- `暗証番号=1234` / `暗証番号: 1234` は伏せ字化されます。
- 修正案: 暗証番号・PIN だけは「4桁以上の数字」で判定する。

### L-3 redact が値の後ろの日本語まで消し、伏せ字化の範囲が広すぎる場合がある（安全側の誤り）
- `パスワードはhunter2です` → `パスワード=***`（「です」も消える）
- `パスワード: 再設定機能を作る` → `パスワード=***`（区切りが強い場合、文章も伏せ字になる）
- `token 2024-01-01 から有効` → `token=*** から有効`（日付が伏せ字になる）
- 議事録や Goal の読みやすさが少し下がりますが、漏えいの方向ではないので Low です。テスト（`test_ordinary_prose_is_kept`）には、これらの形は入っていません。

### L-4 別案件の予算待ちが、対象案件の完了判定を隠すことがある
- `continue_until_gate` / `run_autonomous` は、完了判定より**前**に `_time_window_stall` を評価します。また `run_once` はすべての ACTIVE 案件を対象にします。
- そのため、案件 A がすでに完了していても、別の案件 B のタスクが時間枠で DEFER されると、A は `budget_wait` として止まり、`DONE` にもなりません。
- 案件を複数同時に動かすときだけ起きる端のケースです。修正案: `_time_window_stall` の対象を `project_id` のタスクの details に絞る。または完了判定を先に行う。

### L-5 `Authorization: Basic xxx` は資格情報の本体が残る（以前からある問題）
- `Authorization: Basic dXNlcjpwYXNz` → `Authorization=*** dXNlcjpwYXNz`。base64 の資格情報がそのまま残ります。今回の差分ではなく、以前からあるパターンの問題ですが、R-3 で redact を触ったついでに直すのが妥当です（`Basic\s+\S+` を追加する）。

### Info（問題なし・良い点）
- **ids.py**：乱数部分を 24bit から 64bit（`token_hex(8)`）に変えて、ID の衝突による不安定なテストを解消しています。
  - ID の長さは `TASK-` + 14 + 1 + 16 = 36文字で、列の `String(64)` に収まります。
  - ID を解析しているのは `_task_id_from_reason` の `TASK-[A-Z0-9-]+` だけで、新旧どちらの形式にも一致します。ID を切り詰めて使っている箇所はありません（grep で確認）。
  - 既存 DB の旧形式の ID もそのまま使えます。
- **cost_governor.budget_window_wait**：
  - 回数の上限は `evaluate` と同じ条件（`>=`）、同じ集計（タスク単位の SPEND）で判定しています。
  - 再開時刻の計算（古い順に `len - limit` 番目の記録 + ウィンドウ幅）は正しく、テストでも ±2秒で確認されています。
  - naive UTC の扱いも、DB の `func.now()` と `_utcnow()` でそろっています。
- **autonomous**：
  - 判定は「1件も起動せず、DEFER がすべて時間枠の理由」のときだけで、保守的です。
  - 承認待ち（REQUIRE_APPROVAL）、DENY、THROTTLE は対象外なので、従来の停止理由を奪いません。
  - 監査ログに `budget_wait` の理由と再開時刻を残しています。
- **CLI / 案内**：`start` と `scheduler continue` の両方で「予算待ち（時間枠の上限）」と表示されます。案内文から「人の操作は不要です」という誤った文言を外すテストもあります。
- **R-2**：`ProgrammingError` も捕まえますが、`_is_duplicate_column_error` で判定し、重複列でなければ再送出します。握りつぶしてはいません。
- **PEM の伏せ字化**：END 行が無い場合は末尾まで伏せ字にするので、安全側です。
- **テスト**：test_budget_wait は 6件で、時間枠の内外、日次の上限、空回りしないこと、案内文、ウィンドウが進んだあとの再開、CLI を確認しています。test_redact は 24ケースです。よく書けています。
  - 漏れ: 費用上限の DEFER（M-1）、`=` 区切りの `access_key` / `secret_key`（L-1）、短い暗証番号（L-2）、複数案件（L-4）。

## 変更したファイル
- このレポート `hub-notes/TURN2_WORKER_agent-e_STEP3_REPORT.md` だけです。workdir とスナップショットは編集していません。
- PoC はスクラッチパッドに置きました: `/tmp/claude-1000/-home-ubuntu-workspace-ai-company-design/6643a4b8-51f2-4bbd-aaed-69ff6f222639/scratchpad/t2s3/test_poc_cost_gap.py`（スナップショット上で `-p tests.conftest --rootdir .` を付けて実行）。

## 実施した検証（スナップショットで実行。workdir の `.venv`、`PYTHONPATH=src`、`-p no:cacheprovider`）
| 実行 | 結果 |
|---|---|
| `pytest tests/test_budget_wait.py tests/test_redact.py` | 30 passed |
| `pytest`（全体） | **226 passed, 3 skipped**（91秒） |
| `ruff check --no-cache src tests` | All checks passed |
| PoC: 費用上限の DEFER | `max_cycles` まで空回り（M-1 を確認） |
| PoC: 単独案件の完了 | `all_implementation_done` で正常に停止 |
| redact の境界ケース（約25件を手動で実行） | L-1、L-2、L-3、L-5 を確認 |

mypy は今回実行していません（前のステップで、同じファイル群に対して Success を確認済み）。

## 未解決事項
1. M-1 の修正（担当: dev）。最小の修正案は上に書いたとおりです。
2. L-1・L-2・L-5 の redact の拡張は、まとめて1回の修正で済みます。
3. L-4 は複数案件を同時に動かすときの問題です。方針（対象案件だけで判定するか）を決める必要があります。
4. 実 Cursor ランナーで予算待ちになったときの動作は確認していません。
5. コミットはしていません。
