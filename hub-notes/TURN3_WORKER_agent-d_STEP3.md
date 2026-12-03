# Turn 3 worker `agent-d` step 3
ROLE: qa.review
MODE: read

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
