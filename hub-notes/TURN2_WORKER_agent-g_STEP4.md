# Turn 2 worker `agent-g` step 4
ROLE: dev.bugfix
MODE: write

(report: TURN2_WORKER_agent-g_STEP4_REPORT.md)
# TURN2 STEP4 REPORT — agent-g（ROLE: dev.bugfix / MODE: write）

## 結果
agent-e のレポートで指摘された M-1 と、L-1 / L-2 / L-5 を最小の変更で修正し、テストを追加しました。コミットはしていません。

### M-1：費用上限で DEFER になると、予算待ちで止まらず空回りする
- 原因：`evaluate` は `使用額 + 次のタスクの見積もり > 上限` で DEFER を返します。一方 `budget_window_wait` は `使用額 >= 上限` のときしか「上限到達」と判定していませんでした。そのため両者の判定がずれ、「上限には届いていないが、次のタスクを足すと超える」範囲で空回りしていました。
- 修正（レポートの修正案2を採用）：
  - `cost_governor.budget_window_wait` に、キーワード引数 `next_cost`（既定 0.0）を追加しました。
    - `next_cost > 0` のとき、費用上限の判定を `used + next_cost <= limit` にして、`evaluate` と同じ条件にそろえました。
    - 再開時刻は、古い支出から順に差し引いていき、次のタスクが上限内に収まった時点のものを返します。
    - `next_cost` が上限そのものより大きい場合は、時間がたっても収まらないので、再開時刻を `None`（不明）にしたまま予算待ちとして止めます。
    - `next_cost=0` のときは従来どおり `>=` で判定します。status 表示（`secretary.py`）からの呼び出しは変わりません。
  - `autonomous._time_window_stall` で、そのサイクルに DEFER されたタスクの見積もりのうち最小のものを、`next_cost` として渡すようにしました。
- 回数上限の判定は変えていません。

### L-1：`=` / `:` 区切りのとき、一部の英語キーが伏せ字にならない
- `=` / `:` 区切りのパターンでも `_EN_KEYS`（`access_key`, `passphrase` を含む）を使うようにしました。キーの後ろに `_key` / `-key` が付く形も許します。
- これで `access_key=…`、`secret_key=…`、`AWS_SECRET_ACCESS_KEY=…`、`passphrase: …` が伏せ字になります。

### L-2：短い暗証番号が伏せ字にならない
- 「暗証番号」と大文字の「PIN」に限り、区切りが空白や「は」でも、4桁以上の数字なら伏せ字にするようにしました。
- 誤検知を避けるため、PIN は大文字だけを対象にし、`\b` で単語の始まりに限定しています。

### L-5：`Authorization: Basic xxx` の資格情報が残る
- Authorization ヘッダーで、方式名（Basic / Bearer / Digest / Token）の後ろにある値まで含めて伏せ字にするパターンを、既存のパターンより先に評価するように追加しました。

## 変更したファイル
| ファイル | 内容 |
|---|---|
| `src/ai_company/services/cost_governor.py` | `budget_window_wait(…, next_cost=0.0)`。費用上限の判定を `evaluate` と同じ条件にし、再開時刻を計算 |
| `src/ai_company/services/autonomous.py` | `_time_window_stall` で、DEFER されたタスクの最小見積もりを渡す |
| `src/ai_company/services/redact.py` | Authorization の方式名つきの値、`_EN_KEYS` と `_key` 接尾辞を使う `=`/`:` パターン、暗証番号・PIN の4桁以上の数字 |
| `tests/test_budget_cost_gap.py`（新規） | 2件。`next_cost` で判定が変わること（上限未満なら None、次のタスクを足すと超えるなら待ち、再開は約10分後、上限より大きいタスクなら再開時刻は不明）と、PoC と同じ条件（時間あたりの費用上限 1.0、各タスク 0.3）で自動実行が10サイクル未満で `budget_wait` / `hourly_max_cost` で止まること |
| `tests/test_redact.py` | 伏せ字になるべきケースを11件、そのまま残るべき文章を3件追加（「暗証番号の再設定画面」「PIN番号を入力する画面」「secret key rotation policy」） |

## 検証（workdir、`.venv`）
| 実行 | 結果 |
|---|---|
| `pytest tests/test_redact.py tests/test_budget_cost_gap.py tests/test_budget_wait.py` | 45 passed |
| `pytest -q --ignore=tests/live`（全体） | **252 passed**（103秒） |
| `ruff check src tests` | 1回目に B023（クロージャがループ変数を参照）が出たので、既定引数で値を固定して修正し、その後 All checks passed! |
| `mypy src` | Success（45ファイル） |

※ 全体の pytest は、ruff の修正（`_fits` の既定引数の追加のみ）の**前**に実行しました。修正のあとは、関係するテスト（test_budget_cost_gap と test_budget_wait の8件）、ruff、mypy を再実行して、すべて通っています。

## 未解決の課題
1. L-3（伏せ字の範囲が広すぎる。安全側の誤り）と、L-4（複数案件を同時に動かすと、別案件の予算待ちが対象案件の完了判定を隠す）は、指示の範囲外なので手を付けていません。
2. DEFER されたタスクの見積もりが毎回違う場合、最小値で判定しています。より高いタスクだけが DEFER された回でも、その中の最小値で判定するので正しく止まります。ただし再開時刻は「最小のタスクが収まる時刻」です。
3. 新しい redact パターンは `(?i)` で、`authorization` / `passphrase` などに `_key` が付く形にも一致します。過剰に一致するのは安全側ですが、文章中の「`token: 2024-01-01`」のような値も、以前と同じく伏せ字になります。
4. 実 Cursor ランナーでの確認はしていません。
