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
2. head_llm の部長の権限プロファイルを既定で用意するのか、利用者が追加するのか。方針が決まらないと、文書に手順を書けない（U-4、R-2）。
3. 範囲外で気づいた2点（`start` の部門別表示、head スキップの表示）は、dev 側での確認が必要。
4. 今回の対象外の文書（OPERATING_FLOW.md、02、09 など）は確認していません。
5. コミットはしていません。
