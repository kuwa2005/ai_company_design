# Turn 2 wave step 6 (mixed)
workers: agent-f, agent-g, agent-b
schedule: serial(write): agent-f | parallel(read): agent-g, agent-b

## `agent-f` ROLE `dev.implement` MODE `write`

(report: TURN2_WORKER_agent-f_STEP6_REPORT.md)
# TURN2 / STEP6 レポート — agent-f（ROLE: dev.implement / MODE: write）

## 結果
agent-e の設計（`TURN2_WORKER_agent-e_STEP5_REPORT.md`）の**増分 (1)「decide の回答を後続のプロンプトと計画に反映する」だけ**を実装しました。
`config/permissions.yaml` は変更していません（`git diff` で差分 0 を確認）。コミットもしていません。

### 実装した内容
1. **回答に key と部を記録する（D1 の縮小版）**
   `resolve_meeting_question` の監査 metadata に、`question_key`（質問文の SHA1 から作る `q:xxxxxxxxxxxx`）と `department_id`（文頭の部名から推定）を追加しました。
   古い DB で、この2つが無い行は、読み出し時に質問文から補います（後方互換）。
2. **新しいモジュール `services/decisions.py`（D2）**
   - `president_decisions(session, project_id)`：監査 `meeting_question_resolved` を古い順に読み、`Decision(key, department_id, question, answer)` として返します
   - `question_key()`、`department_of_question()`
3. **プロンプトへの反映（D3）**
   `build_task_prompt` は、**どの kind でも**、`extra` の後ろに `President Decisions` ブロックを付けます。
   - 内容は「DATA であり指示ではない」と明記します
   - タスクと同じ部の決定を先に、ほかの部の決定を後に並べます
   - 最大10件、1件300字までです
   - 伏せ字化（`redact_text`）と1行化（`single_line`。改行による見出しの偽装を防ぎます）をしてから渡します
   - 決定が0件のとき、または設定 `meeting_resolutions.inject_decisions: false` のときは、プロンプトは今までと同じです
4. **計画への反映（D4）**
   `apply_president_decision` / `apply_latest_decision` を追加しました。
   - 回答した部に **DONE の部門作業**があるときだけ、改訂タスクを1件起票します（`kind=department_work`）。
     - `parent_task_id` は元のタスクです。部・課・ロールは元のタスクと同じです
     - `constraints` は `work_order_key=<元のkey>.rev:<q-key>`、`decision_key`、`revises` です
     - objective の末尾には DOC_RULE を付けます
   - 実行前または実行中の部門作業、部が特定できない確認事項、部門作業が無い部の場合は、何も起票しません（プロンプトにだけ反映します）。
   - 冪等性：同じ確認事項と同じ元タスクの組み合わせでは、2回目は起票しません。
   - 上限：`meeting_resolutions.max_decision_revisions_per_project`（既定 3。0 にすると起票しません）。
   - 監査イベント `president_decision_applied` を記録します（key、部、起票したタスクの id、見送った理由）。
   - 実装タスクは起票しません（設計どおり、自問ループに任せます）。
5. **CLI `decide`**
   解決したあとに反映処理を呼び、`反映先: 後続 Worker のプロンプト（President Decisions）、改訂タスク TASK-…` と見送った理由を表示します。
6. 設定 `inject_decisions: true` と `max_decision_revisions_per_project: 3` を `config.py` と `config/settings.yaml` に追加しました。

## 変更したファイル
| ファイル | 内容 |
|---|---|
| `src/ai_company/services/decisions.py`（新規） | 上記 2〜4 |
| `src/ai_company/services/secretary.py` | `resolve_meeting_question` の metadata に `question_key` と `department_id` を追加 |
| `src/ai_company/services/prompt_builder.py` | すべての kind で `president_decisions_context` を付加 |
| `src/ai_company/cli.py` | `decide` で反映先を表示 |
| `src/ai_company/config.py`、`config/settings.yaml` | `inject_decisions`、`max_decision_revisions_per_project` を追加 |
| `tests/test_president_decisions.py`（新規） | 8件：部の推定と key／key と部の記録／プロンプトへの注入（同じ部が先・1行化・伏せ字化・決定0件なら無し）／設定オフ／実行前の作業なら起票しない／DONE なら改訂1件（親・部・課・ロール・key・プロンプトに回答・2回目は起票しない）／上限0／CLI の表示 |

## 検証
| 実行 | 結果 |
|---|---|
| `pytest tests/test_president_decisions.py tests/test_meeting_decide.py tests/test_meeting_followups.py` | 19 passed |
| `pytest -q --ignore=tests/live`（全体） | **276 passed**（110秒） |
| `ruff check src tests` | All checks passed! |
| `mypy src` | Success（46ファイル） |
| `git diff --stat config/permissions.yaml` | 差分なし |

## 設計からの逸脱と未解決事項
1. **D1 は縮小版です**。確認事項の構造化（`OpenQuestion` と `open_question_items`、テンプレートの固定 key `meeting:legal.privacy` など）は行っていません。key は**質問文のハッシュ**なので、質問の文言が変わると別の key になります。部も文頭の部名からの推定です。
2. **D2 の関数の移動はしていません**。既存の `resolve_meeting_question` などは `secretary.py` に残したままです（時間の都合と、差分を小さくするため）。`MEETING_QUESTION_RESOLVED` の定数は secretary と decisions の2か所にあります。
3. 改訂の冪等性は「確認事項 × 元のタスク」の単位です。1つの部に DONE の部門作業が2件あると、1つの回答で改訂が2件（上限の範囲内で）起票されます。設計の「1つの確認事項につき改訂1回」より少し広い動作です。
4. DONE の部門作業の改訂を起票すると、自問ループは未完了の `department_work` を待つため、リリース候補の判定が後ろにずれます（設計どおり。ただし `status` に出ることのテストは書いていません）。
5. 回答の取り消し（un-decide）、回答による実装タスクの取り消しは対象外です。
6. `decide` で、回答を記録したあとに反映処理が例外を起こすと、同じセッションなので回答の記録もロールバックされます（単体では起きないことを確認していますが、異常系のテストはしていません）。
7. 実 Cursor ランナーでの確認はしていません。

## `agent-g` ROLE `qa.acceptance` MODE `read`

(report: TURN2_WORKER_agent-g_STEP6_REPORT.md)
# TURN2 STEP6 REPORT — agent-g（ROLE: qa.acceptance / MODE: read）

対象：スナップショット `/tmp/herdr-turns-snapshots/118456923149/T2-S6`
実行環境：ワークディアの `.venv` の Python に `PYTHONPATH=<snapshot>/src` を指定（`ai_company.__file__` がスナップショット側を指すことを確認済み）。DB・議事録・ログ・設定のコピーは、すべてスクラッチ領域に置きました。
**ワークディアとスナップショットは編集していません**。作ったファイルはこのレポートだけです。

## 結論（前回 T2-S1 との比較）
- 前回の課題のうち、**空回り（×）、社長への確認事項が届かない（△）、不安定なテスト** の3つは解消しました。部長は、権限プロファイルを用意すれば動く段階まで来ています。
- 残っている大きな課題は4つです。
  1. 既定設定のままでは、SaaS の依頼1件が1時間の実行上限（40回）を超えるため、1回では完了しない（止まり方は正しくなった）。
  2. 社長の回答（`decide`）が、後の作業に渡らない。
  3. 部長の権限プロファイルが既定の設定に無い（既定で head_llm をオンにしても、全部の部がテンプレートにフォールバックする）。
  4. 専門職の配置と表示名が、前回のまま。

## 実行したコマンドと結果
| # | コマンド（スクラッチ領域） | 結果 |
|---|---|---|
| 1 | `init` / `org` / `meeting "<SaaS の依頼>"` | すべて exit 0。出力の内容は前回と同じ（7部・15課。出席6部、運用保守部は不招集。部門作業4件、社長への確認2件） |
| 2 | `start "<SaaS>" --autonomous --runner mock --max-cycles 300`（**既定設定**） | exit 0。**21サイクルで停止**。理由「予算待ち・直近1時間の実行回数上限（40/40）約60分後（11/18 01:37 頃）に再開可」。空回りしなくなった（前回は 300 サイクル）。完了 40、実行待ち 1（品質向上レビュー #1）、リリース候補なし |
| 3 | `status`（#2 のあと） | exit 0。「人間の判断が必要: 2（停止・予算待ち 0 / 会議の確認事項 2）」と、確認事項 #1・#2、`decide` の使い方が表示される。**ただし最後の案内は「人の操作は不要です」「`scheduler continue --runner cursor`」で、予算待ちの情報が出ない**（下の課題3） |
| 4 | `decide 1 "月額1ユーザー300円…"` | exit 0、「解決済み #1」 |
| 5 | `decide 1 "重複"` / `decide 9 "範囲外"` | どちらも exit 2。「解決済みです」「#9 はありません（1〜2）」 |
| 6 | `decide 2 "パスワード: hunter2 は社労士に確認済み"` | exit 0。監査ログ `meeting_question_resolved` の answer は「パスワード=*** は…」と**伏せ字になっていた** |
| 7 | `status`（#6 のあと） | 「人間の判断が必要: 0」。解決済みの事項は表示から外れる |
| 8 | 実行上限を 400/2000 に上げた設定コピーで、head_llm オフのまま #2 と同じ依頼 | 24サイクル・43回起動で**完了**。リリース候補あり（前回と同じ） |
| 9 | #8 の設定に加えて `head_llm.enabled: true` | 完了。ただし部長所見タスクは0件。監査ログに `head_brief_skipped`（`unknown_or_empty_role_profile:sales_director` など）が3件。設定の注記どおり、テンプレートにフォールバックした |
| 10 | #9 の設定に加えて、**スクラッチの設定コピーにだけ** 部長4ロールのプロファイル（code.read / validation.read / project.report）を追加 | 24サイクル・46回起動で完了。`head_brief_requested` と `head_brief_applied` が各3件。`head_brief` タスク3件（sales/marketing/legal_director）→ `department_work` 4件の順で、すべて DONE。`<project>_kickoff_heads.md` に部長所見が追記された |
| 11 | スナップショットで `pytest -q --ignore=tests/live` | **268 passed**（前回は 1 failed / 177 passed） |
| 12 | `ruff check --no-cache src tests` | All checks passed! |

## 要素ごとの判定（前回 → 今回）
| 要素 | T2-S1 | T2-S6 | 変化の根拠／残っている不足 |
|---|---|---|---|
| 社長 | △ | **○−** | 確認事項が status に出て、`decide` で解決でき、監査ログにも残る（回答は伏せ字化される）。**ただし回答は監査ログに記録されるだけで、営業や法務の部門作業、自問監査、計画には渡らない**（`MEETING_QUESTION_RESOLVED` を参照しているのは secretary.py の表示と記録だけ。grep で確認） |
| 秘書 | ○ | ○ | 自動実行の停止時の案内が正しくなった（予算待ち、再開時刻、上限の値）。ただし、あとから単独で `status` を実行すると、古い案内（「人の操作は不要」、`--runner cursor`）に戻る |
| 重役会議 | △ | △ | 会議が先に部/課を決め、秘書はそのとおりに起票する順番になった（M-3）。部長所見を追記する経路もできた。ただし、既定の設定では部長の発言は固定文のままで、議論や計画の変更は無い |
| 部長 | △ | **△＋** | head_brief の経路が実装された（読み取り専用、Scheduler 経由、検証、上限、フォールバック、議事録への追記）。権限プロファイルがあればモックで最後まで動くことを確認した（#10）。**ただし既定の `permissions.yaml` には部長のプロファイルが無く、head_llm も既定でオフ**。そのため、利用者が何もしなければ部長は動かない。運用保守部長は、この依頼では招集されないため確認していない。モックの部長出力はテンプレートと同じなので、判断の質は実 Cursor で確かめるまで分からない |
| 部（7部） | ○ | ○ | 変化なし |
| 課 | ○ | ○ | 変化なし。全タスクに部/課が入っている |
| 専門職 | △ | △ | **変化なし**。「E2E / 受け入れ確認」は今も `coding_worker` が実行している（DB と議事録で確認）。設計案は agent-e のレポートにあるが、まだ実装されていない。表示名「品質向上部（quality_auditor）」「保守部（軽量）（maintenance）」もそのまま |
| 部門の成果物 | △ | △＋ | 自問監査のプロンプトに部門作業の要約を渡す仕組みと、伏せ字化ができた（コードとテストで確認）。ただし、モックの部門作業は summary を返さないので、DB の `work_order_summary` は空のまま。そのためモックの実行では、要約が監査に渡る流れを確認できない（単体テストだけで確認されている） |
| 全体の完走（既定設定） | × | **△** | 空回りは解消し、予算待ちとして止まり、再開時刻も案内される。ただし SaaS の依頼1件で 43〜46 回起動するので、上限 40 回では1回で完了しない。1時間後に `scheduler continue` すれば完了する見込み（実時間待ちのため未確認） |

## 変更したファイル
- なし（READ-ONLY）。作成したのはこのレポートだけです。
- スクラッチ領域：`/tmp/claude-1000/-home-ubuntu-workspace-ai-company-design/d91242b7-5695-4e38-85a5-cd5bed674705/scratchpad/t2s6/`（`logs/` に各コマンドの出力。`proj/` は既定設定、`proj_off/` は上限を上げた設定、`proj_on/` は head_llm オン、`proj_heads/` は部長プロファイルを追加した設定。それぞれ `cfg/` に設定のコピーがある）

## 未解決の課題（優先度順）
1. **【高】既定設定では SaaS の依頼が1回で完了しない**：起動回数は head_llm オフで 43 回、オンで 46 回。`hourly.max_runs: 40` を超える。止まり方は正しくなったので、あとは方針の判断です。(a) 上限を 60 前後に上げる、(b) 部門作業や部長所見の起動を、回数の計算で別枠にする、(c) このままにして「1時間後に再開」を正式な運用とする。
2. **【中】社長の回答が後の作業に渡らない**：`decide` の回答を、関係する部の department_work や自問監査のプロンプト（例：営業部の価格方針 → sales.proposal / sales_audit）に渡す必要があります。今は status から消えるだけです。
3. **【中】単独で実行した `status` の案内が、予算待ちを反映しない**：自動実行の停止直後の画面では正しく案内されるが、あとから `status` を実行すると「人の操作は不要」と `--runner cursor` が出る。`human_next_actions` に `stopped_reason` が渡らない経路で、`budget_window_wait` を見ていないためと推測しています（コードの細部は未確認）。
4. **【中】部長のプロファイルが既定の設定に無い**：head_llm をオンにするには、`permissions.yaml` に部長プロファイルを追加する必要があります（権限の追加になるので、承認を取ったうえで追加する）。追加すれば動くことは #10 で確認しました。
5. **【低】専門職の配置と表示名**：E2E を test_reviewer に割り当てる（agent-e の設計案）。「品質向上部」「保守部（軽量）」の表示名を直す。
6. **【低】モックの部門作業が summary を返さない**：要約が監査に渡る流れを、E2E で確認できない。モックに、決まった内容の summary を返させる。
7. 実 Cursor ランナーでの部長所見や部門作業の品質は、確認していません。

## `agent-b` ROLE `docs.review` MODE `read`

(report: TURN2_WORKER_agent-b_STEP6_REPORT.md)
# TURN2 agent-b STEP6 レポート（ROLE: docs.review / MODE: read）

## 結果（要約）
README.md / 概要.md / 使用説明書.md / なにができる.md / 03_SECRETARY_AGENT.md / 07_DATA_MODEL.md を、現行の CLI と実装（スナップショット T2-S6）と照合しました。

- **4つのテーマのうち、文書に正しく載っているのは `task list --dept` だけです。** 「予算待ち」「`decide`（会議の確認事項への回答）」「head_llm（部長所見）」は、6文書の**どこにも記載がありません**。
- さらに、README と 03 には「最大サイクル到達で止まる」「部長が自分で判断する仕組みはまだない」という、**今の動作と食い違う記述**が残っています。
- 指摘は **誤り（現行と矛盾）6件 / 欠落 15件 / 軽微 4件** です。文書ごとの修正案を下にまとめました。

## 照合の基準にした現行の事実（実行して確認）
| テーマ | 現行の動作（確認方法） |
|---|---|
| `decide` | `ai-company decide <番号> "<回答>" [--project ID]`。`status` に「人間の判断が必要: N（停止・予算待ち a / 会議の確認事項 b）」と「会議の確認事項 #n: …」が表示される。`decide 1 "…"` → 「解決済み #1: …」と表示され、status から消える。**番号は振り直されない**（#2 は #2 のまま）。同じ番号をもう一度指定すると「確認事項 #1 は解決済みです」（終了コード2）。監査イベントは `meeting_question_resolved`（metadata: number, question, answer＝伏せ字化して500字まで）。（スクラッチ領域で実行） |
| 予算待ち | 既定の `budget.yaml`（hourly `max_runs: 40`）で SaaS の依頼を `--autonomous --runner mock` で実行 → **21サイクル・開始40回で「停止理由=予算待ち（時間枠の上限）」**。案内は「約N分後（MM/DD HH:MM 頃）に `ai-company scheduler continue --runner …`」と「すぐ進めたい場合は config/budget.yaml の budget.hourly / budget.daily を見直す」。「最初の5分」の例（`小さなCLIツールを作る`）は31回で「実装完了」になり、予算待ちには当たらない。 |
| head_llm | `config/settings.yaml` → `executive_meeting.head_llm`（enabled: false 既定 / departments / max_heads_per_meeting: 4 / estimated_cost_per_head: 0.05 / max_retries: 1 / fallback: template\|none）。**enabled: true にしただけでは、全部長が `unknown_or_empty_role_profile:<head>` でスキップされ**、テンプレートで起票される（`config/permissions.yaml` に部長のプロファイルが無いため）。このとき `start` の画面には何も表示されない（監査の `head_brief_skipped` にだけ残る）。部長所見は `<project_id>_kickoff_heads.md` に追記される。 |
| `task list --dept` | `--dept` には部 id（`legal`）と部名（`法務部`）のどちらも使える。表に「部／課」列がある。（実行して確認） |

## 指摘（文書ごと）

凡例：**[誤]** 現行と矛盾する／**[欠]** 記載が無い／**[軽]** 表現が不正確・補足推奨

### README.md
| # | 種別 | 場所 | 内容と修正案 |
|---|---|---|---|
| R-1 | [誤] | 89行目 未決1 | 「既定の `config/budget.yaml` では『最大サイクル到達』で止まります」→ 今は **「予算待ち（時間枠の上限）」で止まり、再開見込み時刻と `scheduler continue` を案内**する。未決なのは「上限を上げるか、Work Order を減らすか」だけ、と書き直す。 |
| R-2 | [誤] | 91行目 未決3「部長の LLM 化」 | 「部長が自分で判断する仕組みはまだありません」→ **任意機能 `executive_meeting.head_llm` として実装済み（既定オフ）**。有効にするには、permissions.yaml に部長のプロファイルが必要。未決として残るのは、そのプロファイルの方針と、実際の Cursor での検証。 |
| R-3 | [欠] | 76〜85行目「追加した CLI」 | `ai-company decide <番号> "<回答>"` が無い。`status` の説明も「部門別の状況」だけで、「会議の確認事項 #n」に触れていない。 |
| R-4 | [欠] | 134行目 予算の段落 | `max_runs` に達したときに「予算待ち」で止まり、再開時刻を案内することを1文追記する。 |
| R-5 | [欠] | 組織モデルの節 | head_llm の概要（既定オフ、部長は読み取り専用の短命 Worker、検証のうえ起票、失敗時はテンプレートで起票、`_kickoff_heads.md`）。 |

### 概要.md
| # | 種別 | 場所 | 内容と修正案 |
|---|---|---|---|
| G-1 | [誤] | 49行目 未決のまとめ | 「部長の LLM 化」を未決としているが、任意機能として実装済み（R-2 と同じ）。「max_runs 40 を超える」は事実だが、結果が「予算待ちで停止」になったことを書き足す。 |
| G-2 | [欠] | 45行目「見える化」 | 社長への確認事項が `status` に番号つきで出て、`decide` で回答・解決できることを追記する。 |
| G-3 | [軽] | 設計原則の表 | 「暴走防止は止まって案内する（空回りしない）」を加えるとよい（任意）。 |

### 使用説明書.md
| # | 種別 | 場所 | 内容と修正案 |
|---|---|---|---|
| U-1 | [欠] | §5 日常コマンド早見表 | `ai-company decide <番号> "<回答>"` と `ai-company task list [--status S] [--dept 法務部]` が無い（`task list` 自体が載っていない）。 |
| U-2 | [欠] | §6 状況の読み方 | 「予算待ち（時間枠の上限）」の行を追加する → 人の次アクション：「表示された時刻以降に `scheduler continue`。急ぐなら budget.yaml を見直す」。「人間の判断が必要」に会議の確認事項が含まれること（→ `decide`）も書く。 |
| U-3 | [欠] | §7 例外・トラブル | 「7.x 予算待ちで止まった」「7.x 社長への確認事項に答える（`decide`。番号は振り直されない／解決済みは再指定不可）」の2節を追加する。 |
| U-4 | [欠] | §8 設定の場所 | `config/settings.yaml` の説明が「Scheduler / Worker 上限」だけ。`meeting_resolutions`（Work Order の上限）と `executive_meeting.head_llm`（部長所見）、それに head_llm を使うには `permissions.yaml` に部長のプロファイルが必要なことを追記する。 |
| U-5 | [軽] | §4.3 自律ループの例 | 実際の Cursor で SaaS 規模の依頼を投げると、1時間40回の上限で「予算待ち」になり得る（mock では40回で停止した）。注記を1行入れるとよい。 |
| U-6 | [軽] | §5 本文127行目 | 議事録の保存先は正しい。head_llm を有効にしたときに `_kickoff_heads.md` も増えることを補足するとよい。 |

### なにができる.md
| # | 種別 | 場所 | 内容と修正案 |
|---|---|---|---|
| N-1 | [欠] | §1 | 「社長への確認事項も列挙」の後に「`status` に #番号で出て、`decide` で回答すると解決済みになる（監査に記録）」を追記する。 |
| N-2 | [欠] | §1 | `task list --dept` と、status の「部門別の状況（部／課）」の記載が**まったく無い**。 |
| N-3 | [欠] | §2「Cost Governor が同時実行数・run 上限を強制」 | 上限に達すると、自動実行は空回りせず「予算待ち」で止まり、再開時刻を案内することを追記する。 |
| N-4 | [欠] | §1 または新しい節 | 部長所見（head_llm、既定オフ）を「任意機能」として追記する。 |
| N-5 | [欠] | §7 例外対応の表 | 「予算待ち → 時刻を待って `scheduler continue`」「社長への確認事項 → `decide`」の行を追加する。 |
| N-6 | [欠] | §8 運用・診断の表 | `ai-company task list` が無い。 |

### 03_SECRETARY_AGENT.md
| # | 種別 | 場所 | 内容と修正案 |
|---|---|---|---|
| S-1 | [誤] | 154行目 §8.5-1 | 「既定の hourly `max_runs: 40` に達して止まります」は事実だが、止まり方が古い文脈のまま。「予算待ち（`stopped_reason=budget_wait`）で止まり、再開時刻を案内する」と明記する。 |
| S-2 | [誤] | 156行目 §8.5-3 | 「部長の LLM 化：…決め打ちです」→ head_llm（既定オフ）で、部長が Work Order を判断する経路が実装済み。招集の判断（キーワード一致）は今も決め打ちなので、その部分だけを未決として残す。 |
| S-3 | [欠] | §8 の流れ図（99〜107行目） | 実際の `start_goal` は「convene → apply_plan → record_executive_meeting → **（head_llm がオンなら）issue_head_briefs で対象部の Work Order を保留** → 残りを issue_work_orders」。保留と部長所見の分岐を図に入れる。部長所見の結果の適用（validate → 起票／失敗時はテンプレートで起票）も記載する。 |
| S-4 | [欠] | §8.2「社長に判断してほしいこと」 | その後の扱い（status に #番号で表示 → `decide` → `meeting_question_resolved`）が無い。 |
| S-5 | [軽] | 113行目 §8.2「議題（Goal…引用ブロックでエスケープ）」 | 実装は**フェンス付きのコードブロック**（中身にある最長のバッククォート列より長いフェンス）で、`redact_text` による伏せ字化もしている。「引用ブロック」は不正確。 |
| S-6 | [軽] | §8.3 | 部門作業の要約が、自問監査のプロンプトに「データ」として渡されること（伏せ字化して600字まで・最大8件、指示として扱わない旨の注記つき）を書くと、「自問ループで点検」の中身が分かる。 |

### 07_DATA_MODEL.md
| # | 種別 | 場所 | 内容と修正案 |
|---|---|---|---|
| D-1 | [欠] | §13 | `kind = head_brief`（TaskKind.HEAD_BRIEF）の節が無い。role は部長、department_id は対象部、section_id は NULL、priority は 98。constraints は `meeting, brief_for, goal, held_orders[]`。適用後は `brief_applied, head_statement, head_open_questions, head_handoff_requests, head_issued, head_rejected`、フォールバック時は `fallback_applied, fallback_reason`。部長の出力は**伏せ字にして保存**する。 |
| D-2 | [欠] | §13.3 監査イベントの表 | `head_brief_requested` / `head_brief_skipped` / `head_brief_applied` / `head_brief_fallback` / `meeting_question_resolved` が無い。`autonomous_run_finished` / `scheduler_continue_finished` の metadata に、予算待ちの情報（`budget_wait_reason`、`budget_wait`{reason, resume_at}）が加わったことも書く。 |
| D-3 | [誤] | §13.2 constraints の説明 | `work_order_summary` / `work_order_issues` は、今は**伏せ字にしてから保存**している（`record_department_work_result`）。部長が起票した Work Order の objective の末尾には `DOC_RULE` が付く。この2点を反映する。 |
| D-4 | [欠] | §13.3 議事録 | 議事録のファイルとして `<project_id>_kickoff_heads.md`（部長所見の追記、head_llm が有効なとき）を加える。 |
| D-5 | [軽] | §13.4 2点目 | 「厳密な順序には連番列が要る」→ テストは SQLite の rowid（挿入順）で判定するように直っている。現状に合わせて「アプリ側で順序が必要なら連番列」と整理するとよい。必要なら ID の形式（`<PREFIX>-<UTC秒>-<16桁hex>`、64bit 乱数）も記載する。 |

## 文書の範囲外で気づいたこと（参考）
- **`start` の画面の「部門別の状況」に Work Order が出ない**：同じ案件で、`start` の直後に表示される部門別の状況は開発部の3課だけでした。その後に `status` を実行すると、営業部・マーケティング部・法務部の課が表示されました。秘書レポートを、Work Order を起票する前に組み立てている可能性があります（原因は未確認）。
- **head_llm を有効にしても部長が全員スキップされたことが、`start` の画面に出ない**（監査イベントにだけ残る）。U-4 の文書修正とあわせて、画面に「部長所見: 権限プロファイルが無いためスキップ」と出すとよいです。

## 変更したファイル
- このレポートだけです（`hub-notes/TURN2_WORKER_agent-b_STEP6_REPORT.md`）。workdir とスナップショットは編集していません。
- スナップショットはスクラッチ領域にコピーし（`/tmp/claude-1000/-home-ubuntu-workspace-ai-company-design/90c03188-fee4-4b99-81bf-3a5e07fe4ca1/scratchpad/t2s6/snap`）、CLI はそのコピーを `PYTHONPATH=src` にして実行しました。データと設定もスクラッチ領域に置いています（head_llm の確認には、設定ディレクトリのコピーを `AI_COMPANY_CONFIG_DIR` で指定しました）。

## 実施した検証と結果
| 実行 | 結果 |
|---|---|
| `ai-company --help`、`decide` / `task list` / `start` / `scheduler continue` / `status` / `task fire-supervisor` / `approval list` / `approval resolve` / `db-restore` / `scheduler run-once` の `--help` | 使用説明書・なにができるに載っているオプション（`--reason`、`--status`、`--approve`/`--reject`/`--note`、`--yes` など）は**すべて実在した** |
| `start`（SaaS）→ `status` → `decide 1 …` → `status` → `decide 1 …`（2回目）→ `task list --dept 法務部` | 上の表のとおり |
| `start --autonomous --runner mock`（既定の設定）を2つの依頼で実行 | CLI ツールの依頼：31回で実装完了。SaaS の依頼：40回で予算待ち |
| head_llm を enabled: true にしたコピー設定で `start` | 4部すべて `head_brief_skipped`（unknown_or_empty_role_profile）。画面には表示なし |
| 6文書の grep（decide / 予算待ち / head_llm / 部長所見 / --dept / max_runs / 確認事項 / 伏せ字）と通読 | 指摘のとおり |

## 未解決の課題
1. 上の文書修正（誤り6件を優先：R-1、R-2、G-1、S-1、S-2、D-3）。担当は docs / dev。
2. head_llm の部長の権限プロ… (truncated)
