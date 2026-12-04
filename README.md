# AI Company / Cursor Workforce Orchestrator

人間は1つの常勤AIだけを操作し、その常勤AIが必要に応じて複数のCursor Coding Agentを短期雇用・指揮・終了するための基盤です。

## インストール（ワンライン）

Linux / WSL2 / macOS で、Python 3.12 以上と git があれば次の1行で入ります（sudo 不要）。

```bash
curl -fsSL https://raw.githubusercontent.com/kuwa2005/ai_company_design/main/install.sh | bash
```

- 最新のリリース（タグ）を `~/.local/share/ai-company` に取得し、専用の Python 仮想環境に入れて、`~/.local/bin/ai-company` にコマンドを置きます。シェルの設定ファイルは変更しません（`~/.local/bin` が PATH に無ければ、追加する行を表示します）。
- 実行前に中身を確認したい場合は、[install.sh](./install.sh) を読むか、`curl -fsSL …/install.sh -o install.sh` で保存してから `bash install.sh` を実行してください。
- バージョンを指定: `… | bash -s -- --version v0.1.0`　更新: 同じ1行をもう一度　削除: `… | bash -s -- --uninstall`
- 実際に開発させるには Cursor Agent CLI（`agent`）のインストールとログインが別途必要です。動作確認（`--runner mock`）だけなら不要です。

```bash
mkdir -p ~/workspace/my-app && cd ~/workspace/my-app && git init
ai-company init && ai-company doctor
ai-company                              # 秘書が「今日は何をしましょうか？」と聴きます
ai-company "小さなCLIツールを作る"       # 依頼文だけで開始（組織設計→自律実行→ログ保存まで秘書が決める）
```

案件ごとに `projects/<日付>_<案件名>_<ID>/` が作られ、成果物（`work/`）・議事録・ログ・検証記録・リリース候補・`project.json`（記録一式）がすべてそこに入ります。**エクスポートはこのフォルダをコピーするだけ**です（`ai-company 書き出し` で `project.json` を最新化）。

はじめての方は **[ユーザーズマニュアル.md](./doc/ユーザーズマニュアル.md)** を参照してください。

## まず読む（利用者向け）

| 文書 | 内容 |
|------|------|
| **[概要.md](./doc/概要.md)** | 何の製品か・設計の核 |
| **[なにができる.md](./doc/なにができる.md)** | 機能一覧とできないこと |
| **[使用説明書.md](./doc/使用説明書.md)** | インストール〜日常操作〜例外対応 |
| [OPERATING_FLOW.md](./doc/OPERATING_FLOW.md) | 人のコマンドと機械が回す範囲（1枚） |
| **[ユーザーズマニュアル.md](./doc/ユーザーズマニュアル.md)** | できること・インストール・使用例・成果物の例（はじめての人向け） |

> **注意：Goal（依頼文）に機密情報や顧客名を書かないでください。**
> Goal は DB・議事録・Worker のプロンプト（外部の LLM）に使われます。パスワード・APIキー・接続文字列・既知のトークン形式・メールアドレス・電話番号は、プロンプトや議事録に出す前に**決まったパターンで**伏せ字にします。顧客名・個人名・社内の案件名など、パターンに当たらない語は **`.ai_company/redact_terms.txt`（伏せ字語リスト）に登録したものだけ**が置き換わり、それ以外はそのまま送られます（[使用説明書.md](./doc/使用説明書.md) §4.2）。また DB には入力どおりに保存されます。依頼文は「顧客A社向け」のように匿名化して書いてください。

## コンセプト

```text
Human Owner
    |
    v
Secretary / Chief of Staff Cursor
    |
    v
Org Design（組織設計：依頼ごとに部・課・担当者を立ち上げ → ワークフロー起票）
    ※ 使えないときは Executive Meeting（重役会議：固定の部へ割り当て）
    |
    v
Task Graph / Backlog（各タスクに 部/課 を記録）
    |
    v
Priority Queue
    |
    v
Cost Governor
    |
    v
Scheduler
    |
    v
Ephemeral Cursor Workers
    |
    v
Independent Validation Workers
    |
    v
Judge
```

常勤するAIは原則1体です。

- Secretary / Chief of Staff: 常勤
- 実装Worker Cursor: 必要な時だけ起動
- 検証Worker Cursor: 実装完了時だけ必要数を起動
- Judge Cursor: 複数検証結果を統合するときだけ起動
- Worker終了後: terminate
- Agentが直接Agentを起動することは禁止
- 全Worker起動はQueue -> Scheduler -> Cost Governorを通す

## 会社のしくみ（依頼ごとに組織が立ち上がる）

社長（あなた）の依頼は秘書に渡り、**その依頼に必要な部・課・担当者がその都度立ち上がり**、役割ごとのワークフローで仕事が回ります（0.2.0〜。詳細は [doc/17_DYNAMIC_ORGANIZATION.md](./doc/17_DYNAMIC_ORGANIZATION.md)）。

```text
社長「全5回の研修資料を作って」
  → 秘書室／企画課が組織を設計（読み取り専用の短命 Worker）
  → 秘書が検証して立ち上げ（社長方針により秘書が承認を代行。議事録で報告）
      研修企画部（カリキュラム課・教材制作課）＋ 品質保証部（常設）に「受講者目線検証課」を追加
      完了の定義: 残件は本当に無いか・使い勝手（読みやすさ）・品質
  → 各担当が作業 → 品質保証部が独立に検証・判定 → 完了の定義に沿った点検 → リリース候補
  → 案件が終わると組織は解散し、構成と実績を記録（次の組織設計の参考になる）
```

- **常設は秘書室と品質保証部だけ**です。品質保証部は組織設計の外側にあり、作業担当が自分の仕事を合格にすることは構造上できません。
- **組織設計が決めること**: 部・課・担当者（指示文つき）、作業の順番と合格条件、成果物、品質保証部に足す課（2 課まで）、完了の定義（出荷前の点検の観点）、社長への確認事項。
- **会社（秘書）が決めること**: 権限（社長が管理する上限の範囲内）、報告経路（担当 → 部長 → 社長。品質保証部の課は品質保証部長へ）、出力形式・禁止事項・合否の基準、件数の上限。組織設計の文章はデータとしてだけ扱い、これらを上書きできません。
- **使えない設計は固定の型に戻ります**（下の「固定の型」）。模擬実行（`--runner mock`）も固定の型で動きます。どちらで進んでいるかは `ai-company 状況` と秘書との対話の「組織:」の行に出ます。
- 組織図は `ai-company org --project <案件ID>`、議事録は `projects/<案件>/minutes/<案件ID>_org_design.md`。
- 暴走止め: 案件ごとの Worker 起動回数に上限があり、達したら止めて社長に引き上げを聞きます（`config/budget.yaml` の `budget.project`）。

## 固定の型（組織設計を使わないとき・使えなかったとき）

組織設計を止めた場合（`config/settings.yaml` の `org_design.enabled: false`）や、組織設計が使えなかった場合は、従来の固定の組織で進みます。

秘書が部長を招集して重役会議を開き、仕事を「部 → 課 → 担当ロール」に割り当てます。

| 部 (id) | 部長ロール | 課 | 招集 |
|---|---|---|---|
| 秘書室 (`secretariat`) | secretary | 推進課 / 残件監査課 | 常に出席 |
| 開発部 (`development`) | technical_director | 設計課 / 開発課 / 検証課（受け入れテストの作成） | 常に出席 |
| 品質保証部 (`quality_assurance`) | qa_director | 独立検証課（テスト・仕様・セキュリティ・境界条件・設計の合否検証）/ 判定課 / 品質監査課 | 常に出席 |
| 営業部 (`sales`) | sales_director | 営業課 / カスタマーサクセス課 | 依頼文のキーワードで招集（社内向けの依頼では弱いキーワードを無視） |
| マーケティング部 (`marketing`) | marketing_director | 商品企画課 | 依頼文のキーワードで招集（同上）。社外販売の依頼でも招集 |
| 法務部 (`legal`) | legal_director | コンプライアンス課 | 依頼文のキーワードで招集。社外販売の依頼でも招集 |
| 運用保守部 (`operations`) | operations_director | インフラ課 / 情報システム課 / 保守課 | 依頼文のキーワード（本番・クラウド・監視など）で招集。社外販売・社外提供の依頼でも招集 |

- 組織図の定義は `src/ai_company/org.py` にあります。上申（エスカレーション）はロールの `reports_to` で決まり、**各部の担当は自部の部長へ上がります**（担当 → 課長（いれば）→ 部長 → 社長）。たとえば営業担当の失敗は営業部長が、品質保証部の判定の失敗は品質保証部長が判断します。部長の判断は読み取り専用の短命 Worker（`kind=replan`）です。組織図と上申経路がずれていると `ai-company org` に警告が出ます（`validate_org`）。
- 重役会議の決議から、招集された部に**部門作業指示（Work Order）**を起票します（`kind=department_work`）。文書だけを作る読み取り専用のタスクで、コードは変更しません。起票の上限は `config/settings.yaml` の `meeting_resolutions` で決めます。
- 議事録は `projects/<案件>/minutes/<project_id>_kickoff.md` に保存されます。

**招集の判断（キーワードの強弱）**：営業部・マーケティング部の招集語は、強い語と弱い語に分かれています。

- 強い語（「販売し」「売る」「外販」「商談」「有料」「集客」「広報」など）は、いつでも招集します。
- 弱い語（「サービス」「ユーザー」「顧客」「企画」「見積」「課金」「市場」「ブランド」「SaaS」など）は、依頼文に**社内向けの目印**（社内・社員向け・自社用・部内・internal など）があると無視します。社内ツールの依頼で営業・マーケが呼ばれないようにするためです。
- **社外向けの目印**（社外・他社・顧客向け・お客様・取引先・外販・一般公開・外部提供など）があれば、「社内」の語があっても社外向けとして扱い、営業部を招集します。
- **社外販売の同時招集**：社外に売る・提供する依頼（営業部の強い語、または社外向けの目印があり、社内向けではないもの）では、依頼文に該当する語が無くても**法務部**（契約・利用規約・個人情報）、**マーケティング部**（価値提案・価格）、**運用保守部**（本番運用・障害対応・保守。インフラ課が本番環境・監視・バックアップの計画を作る）も招集します。
- 判定は語の一致です。この判定は**下限**で、会議の後に**招集見直し**（秘書室／推進課の読み取り専用 Worker、`kind=attendance_review`）が、欠席した部のうち必要な部を追加招集します（追加のみ・既定上限 2 部・失敗時はキーワード判定のまま）。全部長を確実に呼ぶときは `--all-departments` を使います。詳細は [使用説明書.md](./doc/使用説明書.md) §5.1・§5.2。

追加した CLI:

```bash
ai-company org                                  # 部 → 課 → ロールと部長の一覧
ai-company meeting "勤怠SaaSを販売したい"        # 重役会議の議事録をプレビュー（DBには書かない）
ai-company meeting "…" --all-departments        # 全部長を招集してプレビュー
ai-company start "…" --no-meeting               # 重役会議を省略（部/課の割り当てと Work Order なし）
ai-company start "…" --all-departments          # 全部長を招集して開始
ai-company task list --dept legal               # 部で絞り込み（id または部名 例: 法務部）
ai-company status                               # 「部門別の状況（部／課）」と「会議の確認事項 #n」を表示
ai-company decide 1 "価格は月額500円/人で進める" # 確認事項 #1 に社長が回答（解決済みになる）
```

社長の回答（`decide`）は記録するだけではなく、後の作業に反映します（`src/ai_company/services/decisions.py`）。

- **プロンプト**：同じ案件の以後の Worker プロンプトに「President Decisions」欄として回答が付きます。指示文ではなくデータとして渡し、伏せ字化・1行化したうえで最大10件・1件300字までに制限します。並び順は、そのタスクの部の回答が先です。
- **計画**：回答を受けた部に**完了済み**の部門作業があれば、その改訂（`kind=department_work`）を1件起票します。上限は案件あたり `meeting_resolutions.max_decision_revisions_per_project`（既定 6）です。まだ実行前の部門作業には何も起票せず、実行時のプロンプトに回答が入ります。実装タスクは起票しません（自問ループが回答を見て残件を出します）。
- 反映は `meeting_resolutions.inject_decisions: false` で止められます。監査イベントは `meeting_question_resolved`（回答）と `president_decision_applied`（反映先）です。
- 番号は振り直されません。解決済みの番号をもう一度指定するとエラーになります。
- **回答するまでリリース可にしない**：会議の確認事項が未回答のうちは、作業と自問がすべて終わっても案件は完了にならず、進行フェーズ「社長の回答待ち」（`awaiting_decision`）で止まります。`status` と `scheduler continue` が未回答の番号と `decide` の打ち方を案内します。従来どおり確認事項を表示だけにするなら `executive_meeting.require_decisions_before_release: false` にします。リリース候補のチェックリストにも回答状況が載ります。
- **完了済みの案件の再開**（上の待ちを `false` にした場合）：完了（DONE）した案件に回答して改訂タスクが起票されると、案件は進行中に戻ります。画面に表示される `ai-company scheduler continue --runner <直近のランナー> --project <案件ID>` で続けると、改訂が終わったあとに新しいリリース候補が作られます（古い候補は残ります）。改訂が起票されない回答（記録だけ）では、案件は完了のままです。

### 部の成果を開発に渡す（設計の開始待ち）

開発部の最初の設計タスク（例:「Goal分解とスコープ定義」）は、`meeting_resolutions.design_waits_for`（既定: 商品企画の `marketing.value`＝価値仮説・優先機能・非目標、法務の `legal.precheck`＝法務事前点検）が終わるまで待ちます。部長所見が有効な部では、その部長所見の結果を待ちます。

- 完了した部門作業の要約は、設計・実装タスクのプロンプトに「Department Work Results」として**データ**で渡ります（指示文としては扱いません）。非目標・法務論点と食い違う点は `unresolved_issues` に書くよう指示しています。
- 待っている部門作業・部長所見が取り消された場合や、権限が無く起動できない場合は、待たずに先へ進みます（部長所見はテンプレートに戻します）。
- `design_waits_for: []` にすると、従来どおり開発と並行して進めます。
- `start` の出力に「設計の開始待ち」の行が出ます。

### 部長所見（既定オン）

`config/settings.yaml` の `executive_meeting.head_llm.enabled`（既定 `true`）がオンのとき、招集された部（営業・マーケティング・法務・運用保守）の部長を、短命の読み取り専用 Worker（`kind=head_brief`）として Queue → Scheduler → Cost Governor 経由で呼びます。部長は自部門の Work Order を提案します。秘書が検証（自部門の課・担当ロールだけ、上限内）してから起票します。所見が使えない場合（解析不能・全件却下・リトライ上限）は、会議のテンプレートで起票します。所見は `projects/<案件>/minutes/<project_id>_kickoff_heads.md` に追記されます。

- **権限**：部長ロール（`qa_director` / `sales_director` / `marketing_director` / `legal_director` / `operations_director`）の読み取り専用プロファイル（`code.read` / `validation.read` / `project.report`）は、既定の `config/permissions.yaml` に同梱しています。`enabled: true` にすると部長 Worker が実際に呼ばれ、**Goal が部長のプロンプトにも送られます**（伏せ字化はパターン依存。上の注意を参照）。プロファイルを消した部長はスキップされ、テンプレートで起票されます。

### 社長の判断（2026-11-18 承認・反映済み）

| # | 判断事項 | 反映内容 |
|---|---|---|
| ① | 部長ロールの権限プロファイル | `config/permissions.yaml` に部長5種（`qa_director` / `sales_director` / `marketing_director` / `legal_director` / `operations_director`）の読み取り専用プロファイル（`code.read` / `validation.read` / `project.report`）と、検証課の `test_reviewer`（`code.read` / `test.execute` / `validation.report`）を追加 |
| ② | hourly `max_runs` | `config/budget.yaml` の `budget.hourly.max_runs` を **40 → 60**。SaaS 規模の依頼（約43〜46回起動、2026-11-19 の組織見直し後は約49〜52回）が1時間の枠で完了する |
| ④ | 部長所見を既定オン | `executive_meeting.head_llm.enabled` の既定を `true` に。止めるときは `false` |
| ⑤ | 設計担当・受け入れテスト担当 | `design_engineer`（開発部／設計課：スコープ分解・アーキテクチャ）と `acceptance_engineer`（開発部／検証課：E2E・受け入れ・デモシナリオ）を新設。どちらも実装マネージャーの配下で、書き込み可の実装タスクを担当。`test_reviewer` は検証ゲート専任のまま（上司が判定役のため、E2E の失敗時の再計画を判定役にさせない） |
| ③ | 部門の成果物のファイル化 | 部門作業（`department_work`）の成果物を **`<案件dir>/docs/<部 id>/<タスクid>.md`** に書き出す。書くのは秘書側のコードで、部門作業の Worker は読み取り専用のまま（Cursor `--mode ask`）。設定は `meeting_resolutions.write_deliverables`（既定 true）と `deliverables_dir`（既定 `docs`） |

成果物ファイルについて：

- 本文は Worker の結果 JSON の `document`（Markdown、最大 5 万字）です。無ければ `summary` を使います。末尾に「未決事項」（`issues`）を付けます。
- 書き出す前に伏せ字化（`redact_text`：伏せ字語リスト＋パターン）し、制御文字を除きます。リストにもパターンにも当たらない秘密はそのまま残るので、社外に出す前に人が確認してください（ファイルの先頭にも注記があります）。
- パスは既知の部 id とタスク id だけで組み立て、案件ディレクトリの外（`..`、絶対パス、シンボリックリンク）には書きません。拒否したときは `constraints` に `work_order_document_error` を残し、タスク自体は完了にします。
- 書き出したパスは `constraints` の `work_order_document_path` と、監査イベント `task_completed` の `document_path` に残ります。

### 未決事項（組織モデル）

0. **組織の見直し（2026-11-19 反映）**：上申経路を部長経由に統一、社長への確認事項が未回答の間はリリース可にしない、商品企画・法務の成果を待ってから設計を始める、運用保守部にインフラ課（`infra_engineer`）を新設、合否検証担当（`test_reviewer` / `edge_case_reviewer`）を品質保証部へ移動、バックエンド／フロントエンドに専用プロンプト。いずれも mock とテストで確認済み、実 Cursor での確認は未実施。
1. **実行回数の上限**：hourly `max_runs` は 60 にしました（判断②）。これを超える規模の依頼では、自動実行は空回りせず **「予算待ち（時間枠の上限）」で停止**し（`stopped_reason=budget_wait`）、再開できる見込み時刻と `ai-company scheduler continue` を案内します。
2. **部長の LLM 化**：部長が自部門の Work Order を判断する経路 `executive_meeting.head_llm` は**既定オン**です（上の「部長所見」、判断④）。未決として残るのは次の2点です。
   - 実際の Cursor ランナーでの所見の品質の確認（未実施）
   - 会議テンプレートの部長発言は定型のまま（議事録に「定型」と明記し、部長所見は `_kickoff_heads.md` に追記）。出席者の選び方は、キーワード一致を下限に招集見直し（LLM）で追加する形にした。招集見直しの実 Cursor での品質確認は未実施

## ノールック開発の定義

本プロジェクトにおける「ノールック開発」は、人間が何も検証しないことではありません。

> 人間による逐次コードレビューを必須にせず、実装者とは独立した複数のAI検証系とJudgeによって品質ゲートを構成し、人間は例外・重要判断・最終承認に集中する方式。

Coding Worker自身の「テスト成功」「完成した」という自己申告だけでDONEにしてはいけません。

## 最重要原則

> Agentは直接Agentを起動してはならない。
> すべてのAgent起動要求はQueueとSchedulerを経由する。

> SchedulerはCost Governorの許可なしにCursor Workerを起動してはならない。

> 実装Workerは自分自身の成果を最終承認してはならない。

> DONEへ遷移するには、定義されたValidation Planを満たしJudgeがPASSすること。

## ローカル開発での使い方

```bash
# 1) このリポジトリで CLI を PATH に通す（一度だけ）
cd ~/workspace/ai_company_design
bash scripts/install-local.sh

# 2) 作業用プロジェクトディレクトリで起動（状態は cwd/.ai_company）
mkdir -p ~/workspace/web勤怠 && cd ~/workspace/web勤怠
ai-company start "優秀なWeb勤怠を作って" --autonomous --runner mock
```

`~/.local/bin` が PATH に無い場合:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

詳しい手順・例外対応は **[使用説明書.md](./doc/使用説明書.md)** を参照してください。

ワンライン導入は冒頭の「インストール（ワンライン）」を参照してください（`install.sh`）。上の手順はリポジトリを clone して開発する場合です。

予算デフォルトは **$0（Cursor 月額プラン内想定）** です。追加USD枠は設けず、暴走防止は `max_runs` / 同時Worker上限で行います。時間枠の上限（hourly / daily の `max_runs`・`max_cost_usd`）に達すると、自動実行は「予算待ち（時間枠の上限）」で停止し、再開できる見込み時刻を案内します。

将来マイルストーン: **M11 Local Multi-Project Web UI**（ローカル複数案件、CLI 必須運用からの脱却。詳細は `doc/10_IMPLEMENTATION_ROADMAP.md`）。

## ZIP内の読む順番

### 利用者

1. `doc/概要.md`
2. `doc/なにができる.md`
3. `doc/使用説明書.md`
4. `doc/OPERATING_FLOW.md`

### 設計・実装者

1. `doc/00_START_HERE.md`
2. `doc/01_PRODUCT_VISION.md`
3. `doc/02_SYSTEM_ARCHITECTURE.md`
4. `doc/03_SECRETARY_AGENT.md`
5. `doc/04_TASK_QUEUE_AND_SCHEDULER.md`
6. `doc/05_COST_GOVERNOR.md`
7. `doc/06_CURSOR_WORKER_LIFECYCLE.md`
8. `doc/07_DATA_MODEL.md`
9. `doc/08_PERMISSION_APPROVAL_AUDIT.md`
10. `doc/09_CLI_AND_USER_EXPERIENCE.md`
11. `doc/10_IMPLEMENTATION_ROADMAP.md`
12. `doc/11_MVP_ACCEPTANCE_TESTS.md`
13. `doc/12_SECURITY_AND_FAILURE_MODES.md`
14. `doc/14_NO_LOOK_DEVELOPMENT.md`
15. `doc/15_VALIDATION_ORCHESTRATION.md`
16. `doc/16_MILESTONE_IMPACT_ANALYSIS.md`
17. `doc/13_FUTURE_EXTENSIONS.md`
18. `config/`
19. `prompts/`
