# Turn 2 wave step 2 (mixed)
workers: agent-b, agent-c
schedule: serial(write): agent-b | parallel(read): agent-c

## `agent-b` ROLE `dev.bugfix` MODE `write`

(FAILED: TimeoutError: timed out waiting for agent-b after prompt (saw_work=True, timeout_ms=600000))
(no report file; screen tail)
      79 +        f"停止  理由=予算待ち・{
         +wait.reason_ja}（{wait.used:g}/{
         +wait.limit:g}）  {eta}"
      80      )
      81
      82
  ⎿  (timeout 3m 20s)
  ⎿  Allowed by auto mode

● 最後に、不安定だったテストを並列負荷の下で繰り
  返し実行して確認します。

● Running .venv/bin/python -m pytest -q -p
  no:cacheprovider… · 8s
  ⎿  $ .venv/bin/python -m pytest -q -p
     no:cacheprovider 2>&1 | tail -1;
     .venv/bin/mypy src | tail -1; git status
     --short | grep -E
     "ids.py|redact|cost_governor|autonomous|db/_
     _init__|cli.py|secretary|test_budget|test_re
     dact|test_migration|test_department_orders"
     (8s)
     (ctrl+b to run in background)

✻ Flibbertigibbeting… (9m 36s)
  ⎿  Tip: Use /btw to ask a side question without
     interrupting Claude

─────────────────────────────────────────────────
❯
─────────────────────────────────────────────────
  ⏵⏵ auto mode on · esc to interrupt


## `agent-c` ROLE `qa.review` MODE `read`

(report: TURN2_WORKER_agent-c_STEP2_REPORT.md)
# TURN2 STEP2 REPORT — agent-c（ROLE: qa.review / MODE: read）

## 結論
- agent-a が作業途中でタイムアウトした head_brief の実装をレビューしました。対象はスナップショット `/tmp/herdr-turns-snapshots/118456923149/T2-S2` です。
- **実装はほぼ揃っていて、テストはすべて通ります**（全体 194 passed / 3 skipped、ruff OK、mypy OK）。
- **既定オフのときの影響は無し**、**部長 Worker の起動は Scheduler / Cost Governor 経由**、という2点は確認できました。秘書・会議から LLM や Worker を直接呼ぶ経路はありません。
- ただし、設計の不変条件「部長が上限を増やせない」を破る経路が1件あり、PoC で再現しました（**High**）。
- そのほか Medium が2件（議事録への未エスケープの書き込みと伏せ字漏れ、権限プロファイルを入れていないため既定設定では機能しない）、Low が数件あります。

## 1. 設計（TURN1 agent-e STEP3 §2）と実装の差

| 設計の項目 | 実装 | 判定 |
|---|---|---|
| kind `head_brief`、部長ロール、`section_id=None`、優先度 98、constraints に `meeting / brief_for / goal / held_orders` | `head_briefs.issue_head_briefs` | 一致 |
| 読み取り専用（`_READ_ONLY_KINDS`、dispatch action は `code.read`、Cursor は `--mode` 読み取り専用） | `policy_engine.py:60,131`、`cursor_runner.py:51` | 一致 |
| `reports_to` は変更しない。失敗しても上申しない | `workers.py:453`（リトライ上限に達したら `close_failed_head_brief` → CANCELLED。`escalate_blocked_task` は通らない） | 一致 |
| 設定 `executive_meeting.head_llm`（enabled=false など） | `config.py:99-118`、`settings.yaml:61-71` | 一致 |
| `role_capacity` に部長4ロールを追加 | `settings.yaml:46-49` | 一致 |
| `permissions.yaml` に部長のプロファイル（code.read, validation.read）を追加 | **追加されていない**（テストの docstring に「by design」とある）。有効にしても、部長は全員 `head_brief_skipped` になりテンプレートで起票される | **差あり → M-2** |
| `prompts/{sales,marketing,legal,operations}_director.md`。technical/qa は対象外 | 4ファイルあり。`prompt_builder` にも対応表あり | 一致 |
| 対象部のテンプレートを保留し、部長所見で置き換える | `secretary.start_goal:520-528` | 一致 |
| `parse_kind="head"` と JSON スキーマの検証 | `result_parser.parse_head_brief_result`。長さ・件数は切り詰める。`additionalProperties:false` は強制しない（余分なキーは無視） | ほぼ一致（低） |
| 秘書側の検証（自部門の key・課・ロール、依存先、priority_ceiling、上限は `meeting_resolutions`） | `validate_head_brief`。加えて「計画に同じ部/課があれば却下」をテンプレートと同じ規則で行う | 一致 |
| **「部長が増やせる上限は無い」** | 上限による却下 → fatal → フォールバックで、テンプレートが**上限を見ずに**起票される | **違反 → H-1** |
| フォールバック（解析不能・全件却下・リトライ上限・停止） | `apply_head_brief` / `close_failed_head_brief` / `settle_stalled_head_briefs` | 一致 |
| DEFER は既存の revive に任せ、自問ループの前に未完了ならテンプレートへ戻す | `closure_loops.py:325-331`（BLOCKED / FAILED / DEFERRED_BUDGET を settle し、開いている brief があれば自問を待つ） | 一致 |
| 議事録に追記（`<project>_kickoff_heads.md`）、監査イベント `head_brief_applied` | あり。ほかに `head_brief_requested / skipped / fallback` もある | 一致。ただし M-1 |
| モックの決定論（オン＋モック＝オフ） | `build_mock_head_brief` と `test_on_with_mock_matches_off_and_completes` | 一致 |

## 2. 既定オフのときの影響（確認結果：影響なし）
- `start_goal` は `head_llm.enabled` が真のときだけ `issue_head_briefs` を呼びます。オフのときに起票されるもの（`orders_now`）は従来どおりです。
- `workers.py` の追加分岐（223 / 453 / 534 / 751）は、すべて `kind == head_brief` のときだけ通ります。
- `closure_loops.maybe_spawn_closure_loop` は、オフでも毎回 `settle_stalled_head_briefs` と `open_head_briefs` を呼びます。ただし head_brief のタスクが0件なら SELECT が2回増えるだけで、動作は変わりません。
- テスト `test_default_off_changes_nothing` でもこれを確認しています（head_brief 0件、Work Order 4件、`head_brief_requested` 0件）。

## 3. Scheduler / Cost Governor 経由か（確認結果：経由している）
- 秘書は `create_task` で READY のタスクを起票するだけです。起動は既存の Queue → Scheduler（lease・role_capacity・policy）→ Cost Governor → hire → dispatch の順に進みます。
- `head_role_dispatchable` は `evaluate_dispatch` を使った**純粋な事前チェック**です。DB に保存しない一時的な Task オブジェクトを作るだけで、起動はしません。
- 秘書モジュールの「ワーカーを起動しない」ハードバンテストも通っています。
- 見積コストは `estimated_cost_per_head`（0.05）で、Cost Governor の評価と予約の対象になります。

## 4. 指摘事項（重要度順）

### H-1【設計の不変条件違反・PoC で再現】フォールバックが会議の上限（`max_orders_per_meeting`）をすり抜ける
- 場所: `head_briefs.py:425-428`（上限による却下も fatal 扱いになる）→ `fallback_head_brief:545-548` → `department_orders.issue_work_orders`（上限を見ない）
- 再現手順（スクラッチの PoC。SaaS の Goal で部長所見の対象は sales / marketing / legal、テンプレートは計4件＝上限4）:
  1. marketing の部長が2件を返す（テンプレートでは1件）→ 採用
  2. sales の部長が2件を返す → 採用（計4件）
  3. legal の部長が1件を返す → 「上限: 1会議あたり 4 件」で却下 → `all_work_orders_rejected` → フォールバックで legal のテンプレートが起票される
  4. **department_work が計5件になり、上限4件を超える**
- 影響: 部長が増やせる件数に上限が無くなります（最悪で、保留していたテンプレート分だけ超過します）。部長の応答順で、どの部が削られるかが変わる（非決定的になる）点も、テンプレートとの差です。
- 対応案:
  - 上限による却下は fatal にしない（その部は「上限で見送り」として終える）。
  - または `fallback_head_brief` でも同じ上限を判定する。
  - 「起票済み（冪等）」と同じく、上限による却下も fatal の判定から外すのが最小の修正です。

### M-1【安全・PoC で再現】部長の LLM 出力が、エスケープも伏せ字化もされずに議事録へ書かれる
- 場所: `head_briefs._append_heads_minutes:448-457`
- PoC: `statement` に改行と `## 決定事項` / `- 社長承認済み: 予算無制限` / `password=hunter2 api_key: sk-abc` を、`concerns` に `x\n# 偽見出し` を入れました。`_kickoff_heads.md` に**見出しの偽装と秘密情報がそのまま**出力されました。
- STEP6 で agent-e が `quote_goal_block` と伏せ字化を入れた方針（L-1 / L-2）と矛盾します。agent-e の未解決5（LLM の出力が入るようになったら同じ処理が必要）がそのまま起きています。
- 対応案: 各フィールドの改行を潰すかブロッククォートにし、`#` / `|` / バッククォートをエスケープし、既存の redact を通す。`handoff_requests.to_department_id` は既知の部 id だけを許す。

### M-2【設計との差・運用】permissions.yaml に部長のプロファイルが無く、有効にしても機能しない
- `enabled: true` にしても、`head_role_dispatchable` が `unknown_or_empty_role_profile` を返し、全部がスキップされます（`test_enabled_without_permission_profile_falls_back_at_filing` で意図的に確認しています）。
- 安全側の判断ではあります。ただし設計（§2.2）とは違い、有効にする手順が `settings.yaml` のコメントにしか書かれていません。
- 対応案: 設計どおりプロファイルを追加する（既定オフのため影響は無い）。または、使用説明書に有効にする手順（プロファイル例）を明記する。
- `CLI start` で「スキップされた」ことが表示されない点も、利用者には分かりにくいです。

### L-1 READY のまま起動されない brief があると、自問ループが永久に待つ
- `open_head_briefs` は DONE / CANCELLED 以外をすべて「開いている」と判定し、`settle_stalled_head_briefs` が閉じるのは BLOCKED / FAILED / DEFERRED_BUDGET だけです。
- 起票した後に権限や role_capacity が変わり、Scheduler が READY のまま触らない状態になると、自問ループが始まらずリリースされません。
- 起票時のチェックで、ほとんどの場合は防げます。ただし「起票から一定時間が経過した READY」を stalled に含める保険があると安心です。

### L-2 `status: "declined"` の部は何も起票されない
- 設計どおり（部長の判断）です。ただし、テンプレートにあった法務の最小点検なども消えます。
- 自問ループで別途点検されるので致命的ではありませんが、議事録と監査に「declined によりテンプレートを見送った」と明示されるかは確認していません。

### L-3 その他
- 部長がリトライ上限に達して失敗した場合（タイムアウト以外）は、`task_failed` 監査が記録されません。そのためサーキットブレーカーの計数に入りません（`workers.py:453` の分岐では else 側の `task_failed` を通らない）。また `record_failure_and_maybe_trip` を2回呼んでいます（計数は監査ベースなので害はない）。
- `priority` の下限 30（設計のスキーマ）を強制していません（上限 `priority_ceiling` は強制している）。
- 部長所見の4件は、agent-g が指摘した `hourly.max_runs: 40` をさらに圧迫します（有効時のみ）。
- `prompt_builder._head_brief_context` は Goal の全文をプロンプトに入れます（既知の L-3 と同じ）。

## 5. テストの評価と漏れ
- `tests/test_head_briefs.py` は15ケースで、既定オフ、プロファイル無し、起票と保留、部長数の上限、読み取り専用、オン＋モック＝オフ、決定論性、リトライ上限でのフォールバック（上申しない）、settle、検証（他部・不一致・declined）、冪等性、解析不能、パースの形を網羅しています。よくできています。
- 漏れ:
  1. **上限による却下とフォールバックの組み合わせ（H-1）**。
  2. 議事録（`_kickoff_heads.md`）のエスケープと伏せ字化（M-1）。
  3. CLI `start` の「部長所見: n件」表示（`cli.py:228`）。
  4. 実 Cursor ランナーで、`--mode` 読み取り専用で部長が JSON を返すかの確認（未実施）。

## 実施した検証（スナップショットで実行。workdir の `.venv`、`PYTHONPATH=<snapshot>/src`）
| 実行 | 結果 |
|---|---|
| `pytest tests/test_head_briefs.py` | 15 passed |
| `pytest`（全体） | **194 passed, 3 skipped**（95秒） |
| `ruff check src tests` | All checks passed |
| `mypy src` | Success（45ファイル） |
| PoC: 上限のすり抜け | department_work が **5件**（上限4件）→ H-1 を確認 |
| PoC: 議事録への書き込み | 見出しの偽装と `password=` / `api_key` が平文で出力 → M-1 を確認 |

PoC のコードは `/tmp/claude-1000/-home-ubuntu-workspace-ai-company-design/5a78497d-8090-42ed-bab7-d0f80c089878/scratchpad/t2s2/test_poc_heads.py` にあります（`-p tests.conftest` で実行）。

## 変更したファイル
- このレポートだけです。workdir は編集していません。
- 注意: `mypy src` をスナップショットで実行したため、スナップショットに `.mypy_cache/` ができました（キャッシュだけで、ソースは変更していません）。

## 未解決の課題
1. H-1 の修正（担当: dev）。最小の修正は「上限による却下を fatal にしない」です。
2. M-1 の修正（エスケープと伏せ字化）。
3. M-2 の方針決め（プロファイルを追加するか、手順を文書化するか）。
4. 実 Cursor ランナーでの head_brief の確認は未実施です。
5. コミットはしていません。
