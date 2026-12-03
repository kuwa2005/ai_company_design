# Turn 3 wave step 3 (mixed)
workers: agent-e, agent-d, agent-f
schedule: serial(write): agent-e | parallel(read): agent-d, agent-f

## `agent-e` ROLE `dev.bugfix` MODE `write`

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

## `agent-d` ROLE `qa.review` MODE `read`

(report: TURN3_WORKER_agent-d_STEP3_REPORT.md)
# TURN3 STEP3 REPORT — agent-d / ROLE `qa.review` / MODE `read`

> STEP2 では、ランナーの待ち時間が切れたあとに報告書を書き終えました（`TURN3_WORKER_agent-d_STEP2_REPORT.md` は同じ内容です）。
> このSTEP3では、新しいスナップショット `T3-S3` で、指摘が今も当てはまるかを再確認しました。**Q-1〜Q-4 は、すべて未修正のまま当てはまります**。
> - Q-3: `prompts/maintenance.md` の1行目は `# Maintenance（保守部・軽量）` のまま
> - Q-1/Q-2/Q-4: 同じ PoC で、objective が1行になること、`password=hunter2` が平文で残ること、`critical` が採用されることを再現した
> - T3-S3 での確認: `pytest tests/test_closure_proposal_routing.py tests/test_closure_loops*.py` → 7 passed。`ruff check src tests` → All checks passed!

## 結果（要約）
- 対象: スナップショット `T3-S2`（全体の検証）と `T3-S3`（再確認）にある agent-a（T3-S1）の差分です。
  - `closure_loops.apply_closure_result` の `GAP_FIX_ROLES` / `MAX_PROPOSED_PER_RESULT` / `_RISK_LEVELS` と1行化
  - 表示名の変更（`roles.py`、`ui_ja.py`、`prompts/*.md`、`02_SYSTEM_ARCHITECTURE.md`）
  - 新規テスト `tests/test_closure_proposal_routing.py`
- 比較の基準には、`1d59348` の旧 `apply_closure_result` を使いました。
- **ブロッカー（Critical/High）: なし。** 権限の拡大を防ぐ修正としては妥当です。旧実装では監査が返した `role_required` をそのまま起票していたので、`human_owner` / `judge` などを名乗って書き込み可能な実装タスクを起票できました。この経路が閉じています。
- 指摘: **Medium 1件 / Low 3件 / Info 4件**

## 指摘（重要度順）

### Medium
**Q-1 objective / acceptance_criteria まで1行にしたため、監査からの実装指示の構造が失われる**
- 場所: `closure_loops.py:474,478`（`single_line(item.get("objective") ...)`、acceptance_criteria も同様）
- PoC（スナップショットで実行）: objective `"1. x\n2. y\n3. z"` → 保存値は `'1. x 2. y 3. z'`。
- 監査の提案は、そのまま開発部の実装タスクの指示書になります（手順・箇条書き・コード片が多い）。1行化すると、指示の読みやすさと正確さが落ちます。1行化の目的（後続のプロンプトのデータ枠から抜けられないようにする）は、**title**（ほかのプロンプトに埋め込まれる値）には必要です。一方 objective は、そのタスク自身のプロンプトに入るだけです。
- 推奨: title は1行化したままにする。objective / acceptance_criteria は、制御文字（ESC など）だけを除去して改行を残す。または行頭をインデントやブロックで囲み、データ枠の区切りと衝突しないようにする。これで、データ枠を抜けられないようにする目的と、指示の質の両方を保てます。

### Low
**Q-2 監査の提案を、伏せ字化せずにタスクの title / objective として保存している**
- PoC: title `"a password=hunter2"` → タスクの title にそのまま保存されました。title は `task_created` の監査 metadata・CLI の `task list`・後続のプロンプトにも出ます。
- TURN2 の L-2（部長の出力は保存時に伏せ字にする）と方針が揃っていません。既存の挙動ではありますが、今回の差分で入力を整える処理（`single_line`）を入れたので、`redact_text` も同じ場所で通すのが自然です。

**Q-3 `prompts/maintenance.md` の見出しに「保守部・軽量」が残っている（表示名の変更漏れ）**
- 1行目が `# Maintenance（保守部・軽量）` のままです。本文は「運用保守部／保守課の保守担当」に直っています。agent-a の目的（部がもう1つあるように見えないようにする）に反する残りで、テスト `test_role_labels_do_not_impersonate_departments` は prompts を検査していないため、検出されません。
- 推奨: `# Maintenance（運用保守部／保守課・保守担当）` に直す。テストで prompts の見出しも検査する。

**Q-4 risk_level `critical` を監査（LLM）が自由に指定できる**
- PoC: `"CRITICAL"` → `critical` で採用されました（`.lower()` のあと、許可リストに含まれるため）。`validation.py:68,80` では、critical は MVP のゲートで省略されず、全部のレビューが付きます。1回の監査結果で最大5件、ラウンドごとに繰り返し起票できるので、レビューのコスト（Worker の起動回数）を LLM の出力で膨らませられます。
- 既存の挙動よりは改善しています（旧実装は任意の文字列を通していました）。推奨: 監査からの起票は `high` を上限にする（critical は秘書・社長の判断に限る）。または、critical になった件数を監査ログに残す。

### Info
- **I-1** `coerced_roles` には、LLM が要求したロール名（`single_line` 済み、64文字まで）が伏せ字なしで監査 metadata に入ります。値は短いので実害は小さいですが、Q-2 と同じ方針で `redact_text` を通すと揃います。
- **I-2** 上限 `MAX_PROPOSED_PER_RESULT` による切り詰めは、dict でない要素や title が空の要素を除く**前**に行います。不正な要素が5件の枠を消費するので、有効な提案が落ちることがあります（安全側なので問題はありません）。
- **I-3** ROLE_JA の `sales` は「営業」のままで、`roles.py` の `title_ja` の「営業担当」と一致していません。部の名前の「営業部」とは区別できるので、実害はありません。
- **I-4** ロールをすべて開発部の実装担当に置き換えるため、法務・営業などの文書の不足も「コード実装タスク」として起票されます。組織の考え方（不足は開発部が直す）に沿った設計判断ですが、文書系の不足を本来の部で直す経路（department_work として起票するなど）は今後の課題です。

## 確認できた良い点
- `GAP_FIX_ROLES` の3ロールは、どれも権限の別名（`backend_engineer` / `frontend_engineer` → `coding_worker`）か `role_capacity`（`config/settings.yaml`）を持っています。置き換えたあとのタスクが、Scheduler で起動されずに止まる心配はありません。
- PoC では、置き換えたタスクが `development / build`（開発部／開発課）、READY として起票されました。部と課の導出は正常です。
- 監査プロンプト（`completeness_auditor.md`、`quality_auditor.md`、`usability_auditor.md`）が例として示している `role_required` は、すべて `GAP_FIX_ROLES` の中にあります。正常な出力が誤って置き換えられることはありません。
- 旧表示名（「品質向上部」「保守部（軽量）」「営業（軽量）」）は、src / tests / config / 文書の .md から消えています（テスト内の否定アサーションと、上の Q-3 を除く）。

## 変更したファイル
- このレポートだけです（`hub-notes/TURN3_WORKER_agent-d_STEP3_REPORT.md`）。STEP2 の報告書と内容は同じです。workdir とスナップショットは編集していません。PoC は scratchpad の別の DB（`AI_COMPANY_DATA_DIR`）で実行しました。

## 実施した検証と結果（スナップショットで実行。workdir の `.venv`、`PYTHONPATH=src`）
- `pytest tests`: **288 passed, 3 skipped**（129秒）。agent-a の報告と一致します。
- `ruff check src tests`: All checks passed!
- `mypy src`: Success（46ファイル）
- PoC（`apply_closure_result` に直接、GAPS と提案2件を渡した）:
  - `role_required=test_reviewer` / `human_owner` → どちらも `coding_worker` に置き換わり、`development/build`、READY として起票された
  - objective の改行は消えた（Q-1）。title の `password=hunter2` は平文のまま（Q-2）。`CRITICAL` は critical として採用された（Q-4）

## 未解決の課題
1. Q-1 の方針（objective の改行を残すかどうか）を決めて、修正する。dev に依頼します。
2. Q-2 / Q-3 の小さな修正。Q-4 は方針の判断が必要です（監査からの起票で critical を許すか）。
3. 実際の Cursor ランナーで、監査が置き換え対象のロールを返したときの E2E は確認していません。
4. コミットはしていません。

## `agent-f` ROLE `qa.review` MODE `read`

(report: TURN3_WORKER_agent-f_STEP3_REPORT.md)
# TURN3 / STEP3 レポート — agent-f（ROLE: qa.review / MODE: read）

## 結果（要約）
T3-S2 の2つの差分をスナップショット（`/tmp/herdr-turns-snapshots/118456923149/T3-S3`）でレビューしました。
どちらも**ブロッカーはありません**。テストはすべて通ります。指摘の重要度は次のとおりです。

| # | 重要度 | 対象 | 要旨 |
|---|---|---|---|
| G-1 | **Medium** | agent-g | 社内向けの目印が1つでもあると、社外向けの意図（「他社に提供」「顧客向け」「社外」）があっても弱いキーワードを捨てる。そのため、外販や顧客向けの依頼で営業部が招集されない（**従来より後退**） |
| B-1 | **Medium** | agent-b | 待機の計数が Scheduler のサイクルの**先頭（配車の前）**で行われる。このサイクルで起動されるはずの READY の所見も1回と数えられる。`max_wait_cycles` が 0 と 1 で同じ動作になる（1回も起動を試さずに打ち切る） |
| G-2 | Low–Medium | agent-g | 強いキーワードの誤検知が残っていて、社内ツールでも営業部・マーケティング部が招集される（売れ筋／見積／課金／Salesforce／市場／ブランド）。従来から続く動作で、後退ではない |
| B-2 | Low（PLAUSIBLE） | agent-b | 数えているのは「実時間」でも「起動を試みた回数」でもなく、`run_once` の呼び出し回数。枠が詰まっているだけの所見も、3回で打ち切られうる |
| B-3 | Low | agent-b | 起動したあとにリトライで READY に戻った所見でも、`wait_cycles` がリセットされない |
| G-3 | Info | agent-g | 「社内」の目印は、どこにあっても部分一致で効く（「社内SE」「内製化」なども社内向けと判定される） |

## 詳細

### agent-g（招集キーワードの強弱。`org.py` の `summon_hits` / `is_internal_goal`、`executive_meeting.select_attendees`）

`select_attendees` をスナップショットの実装で直接実行して確認しました（下の表は、営業・マーケ・法務・運用の招集結果だけを示しています）。

| 依頼 | 結果 | 評価 |
|---|---|---|
| 社内勤怠システムをSaaS化して他社に提供 | `['legal']` | **G-1**：外販なのに営業部・マーケティング部が招集されない（「SaaS」は弱いキーワード、「社内」があるため捨てられる。「他社に提供」に当たるキーワードが無い） |
| 内製化のための顧客向けポータル | `[]` | **G-1**：「内製」が社内向けの目印として効き、「顧客」が捨てられる。変更前は「顧客」で営業部が招集されていたので**後退** |
| 社内報アプリを社外の取引先にも提供 | `[]` | **G-1**：同じ理由 |
| 社内の売れ筋分析ツールを作る | `['sales']` | G-2：強いキーワード「売れ」が「売れ筋」に一致 |
| 社内向け見積作成ツールを作る／社内の課金データ集計バッチ | `['sales']` | G-2：「見積」「課金」は強いキーワード |
| Salesforce連携の社内ツール | `['sales']` | G-2：「sales」が部分一致 |
| 社内の市場データ分析／ブランドガイドライン管理 | `['marketing']` | G-2 |
| 顧客にSaaSとして提供する勤怠サービス／サービスを外部公開する | 営業・マーケが招集される | 期待どおり |

- **G-1 の修正案（最小）**：社外向けの目印 `EXTERNAL_MARKERS`（社外、他社、外部、顧客向け、お客様向け、取引先、外販、一般向け、external など）を設けます。それが1つでもあれば `is_internal_goal` を False にします（社外向けを優先）。あわせて、「内製」は目印から外すことを推奨します（「内製化」は作り方の話で、利用者が社内という意味ではないため）。
- **G-2 の修正案**：「売れ」は「売れる」「売れた」などの活用形に限定します（「売れ筋」を除く）。`sales` は英単語の境界で照合します（`\bsales\b`）。「見積」「課金」は弱いキーワードに移します。社内のツールでも見積や課金の画面は作るためです。ただし「有料」「外販」は強いままにします。
- テスト（`tests/test_meeting_summon.py`）は社内ツールの陰性の例が中心で、**社内と社外の両方の目印を含む依頼**が1件しかありません（「社内ツールを作って外部にも販売したい」。これは強いキーワード「販売し」で救われているだけです）。G-1 の回帰テストとして、上の3例を追加することを推奨します。
- 良い点：欠席の理由を「社内向けのため」と書き分けていること。`summon_hits` が純粋関数になっていること。「売」1文字を削除したこと。強弱の重複を検査するテストがあること。

### agent-b（部長所見の待機フォールバック。`head_briefs.settle_stalled_head_briefs`）

- 呼び出しの経路は `scheduler.run_once` → `maybe_spawn_closure_loop`（`scheduler.py:271-276`）→ `settle_stalled_head_briefs`（`closure_loops.py:333-336`）です。これが `run_once` の**配車ループより前**で動きます。
- **B-1**：`waited = wait_cycles + 1; if waited >= limit: fallback`（`head_briefs.py:657-658`）。
  - `max_wait_cycles=1` のとき、実装が終わった最初のサイクルで、所見が起動を試される前に CANCELLED になります。0 と同じ動作です。
  - 既定の 3 なら、実際の起動の機会は2回です（3サイクル目は配車の前に打ち切られる）。文書やコメントの「N サイクル待つ」と1つずれます。
  - **修正案**：判定を `waited > limit` にします（0 = すぐ打ち切る、N = N 回の配車の機会を与える）。または、計数を配車の後に移します。
- **B-2（PLAUSIBLE。実際の再現はしていません）**：計数の単位は `run_once` の呼び出し回数です。Worker の同時実行数の上限（`max_concurrent_workers`）や部長ロールの枠（`role_capacity`）が、部門作業や検証のタスクで埋まっているサイクルでも数えられます。そのため、起動の順番を待っているだけの所見が打ち切られる可能性があります。mock では1サイクルで実行が終わるので表に出ません。改善案：そのサイクルで起動できる枠があったのに起動されなかった場合だけ数える、または `created_at` からの経過時間と併用する。
- **B-3**：所見が一度起動され、失敗してリトライで READY に戻ったとき、前の `wait_cycles` が残ります。起動したとき（RUNNING を見たとき）に 0 に戻すと素直です。影響は小さいです（head_brief の `max_retries` は既定 1）。
- そのほか、問題なしと確認した点：
  - BLOCKED / FAILED / DEFERRED_BUDGET は従来どおり、すぐに打ち切られます。RUNNING は数えません。
  - 実装中はゲートの手前（`all_implementation_done` / `_open_closure_tasks`）で抜けるため、数えません。
  - `close_failed_head_brief` は status を CANCELLED にします（READY の所見には予約が無いので、予約が漏れることもありません）。
  - `max_wait_cycles` の設定の型は `ge=0` です。
  - E2E テスト（プロファイルを外して Policy の拒否を続けさせる）は、修正前の症状を再現できる良いテストです。

## 変更したファイル
- このレポートだけです。workdir とスナップショットは編集していません（pytest は `-p no:cacheprovider` と `PYTHONDONTWRITEBYTECODE=1` を付けて実行しました）。

## 実施した検証
| 実行（スナップショット、workdir の `.venv`、`PYTHONPATH=<snapshot>/src:<snapshot>`） | 結果 |
|---|---|
| `pytest tests/test_head_brief_wait.py tests/test_meeting_summon.py` | 22 passed |
| `pytest -q --ignore=tests/live`（全体） | **310 passed**（140秒） |
| `select_attendees` で16件の依頼文を試した（`python -I`） | 上の表のとおり（G-1、G-2 を確認） |
| B-1：`head_briefs.py:645-669` と `scheduler.run_once` の呼び出し順をコードで確認 | 配車の前に数えていること、1 と 0 が同じ動作になることを確認（実行による再現はしていません） |

## 未解決の課題
1. G-1 と B-1 の修正（担当：dev）。どちらも数行で直せます。
2. B-2 は、実際の Cursor ランナーで枠が詰まったときの挙動を確認していません。
3. 招集の判定は部分一致のままです。本質的には `start --internal` / `--external` のような明示的なフラグか、LLM による判定が必要です（agent-g の未解決1と同じ意見です）。
4. コミットはしていません。
