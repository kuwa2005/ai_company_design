# Turn 3 wave step 1 (single)
workers: agent-a
schedule: serial(write): agent-a

## `agent-a` ROLE `_(none)_` MODE `write`

(report: TURN3_WORKER_agent-a_STEP1_REPORT.md)
# TURN3 STEP1 REPORT — agent-a（MODE: write）

## 方針
TURN3_LEADER_STEP1 によると、社長に判断を仰いでいる事項が3つあります（①部長の権限プロファイルを permissions.yaml に追加するか、②hourly `max_runs` を 40 から 60 に上げるか、③部門の成果物を docs/<部>/ に書き込むか）。
これらの**回答を前提にしない作業**だけを選んで実装しました。permissions.yaml・budget.yaml・書き込み権限には触れていません。コミットもしていません。

## 結果

### 1. 自問監査の提案タスクを「開発部の実装担当」だけに回す（多重防御。TURN2 の監査で既知の問題）
これまで `closure_loops.apply_closure_result` は、監査（LLM）が返した `proposed_tasks` を、`role_required` を検証せずに**書き込み権限のある実装タスク**として起票していました。監査が `human_owner` / `secretary` / `legal_director` / `judge` などを名乗れば、そのロールで起票されていました。
「監査で見つかった不足は、開発部が直す」という組織上の経路に合わせて、次のように修正しました。

- `GAP_FIX_ROLES = {coding_worker, backend_engineer, frontend_engineer}` を追加。これ以外のロールは `coding_worker` に置き換え、要求されたロールは監査 `closure_loop_finished.coerced_roles` に残す。
- `MAX_PROPOSED_PER_RESULT = 5`：1回の監査結果から起票する上限。超えた件数は `dropped_proposals` として監査に残す（連鎖で起票が膨らむのを防ぐ）。
- title / objective / acceptance_criteria を `single_line()` で1行にし、長さを制限する（後続のプロンプトのデータ枠を抜けられないようにする。TURN2 の H-1 と同じ考え方）。`risk_level` は `low/medium/high/critical` 以外なら `medium` にする。
- 部/課は `create_task` が導出するので、開発部の課に入る（テストで確認）。

### 2. 部の名前と紛らわしい役職の表示名を直す（agent-g T2S6 の課題4の後半）
組織図では、品質保証部／品質監査課、営業部／営業課、運用保守部／保守課です。ところが役職名が「品質向上部」「営業（軽量）」「保守部（軽量）」のままで、**部がもう1つあるように見えて**いました。

| ロール | 旧 | 新 |
|---|---|---|
| quality_auditor | 品質向上部 | 品質監査（品質向上レビュー）／表示: 品質監査 |
| sales | 営業（軽量） | 営業担当 |
| maintenance | 保守部（軽量）／表示: 保守部 | 保守担当 |

- 自問ルートの説明文、品質レビューの objective（「品質保証部／品質監査課がレビューせよ」）、`prompts/{quality_auditor,maintenance,sales}.md` の冒頭、`02_SYSTEM_ARCHITECTURE.md` の図の1か所もあわせて直しました。
- ロール id は**変更していません**。DB・設定・権限への影響はありません。
- E2E を test_reviewer（検証課）に移す部分（課題4の前半）は、リーダーのメモにあるとおり権限の判断①が前提なので、実施していません。

## 変更ファイル
- `src/ai_company/services/closure_loops.py`：`GAP_FIX_ROLES`・`MAX_PROPOSED_PER_RESULT`・`_RISK_LEVELS` の追加と、`apply_closure_result` の検証、1行化、上限処理。品質レビューの objective の文言
- `src/ai_company/roles.py`：表示名3件と自問ルートの説明文
- `src/ai_company/ui_ja.py`：ROLE_JA の2件
- `prompts/quality_auditor.md`、`prompts/maintenance.md`、`prompts/sales.md`：冒頭の自己紹介
- `02_SYSTEM_ARCHITECTURE.md`：図の表記1か所
- 新規 `tests/test_closure_proposal_routing.py`（3件）
  - 社長・秘書・部長・判定を名乗っても、開発部の実装担当に置き換わり、監査に記録される
  - 改行や ESC 入りの title / objective、不正な risk、上限を超えた提案件数の扱い
  - 表示名が部の名前を名乗らないこと、`validate_org` に問題が無いこと

## 検証
- `.venv/bin/python -m pytest -q` → **288 passed, 3 skipped**（変更前は 285。新規3件を含む）
- `.venv/bin/ruff check src tests` → All checks passed
- `.venv/bin/mypy src` → Success（46ファイル）
- 実 Cursor ランナーと CLI の手動 E2E は実施していません（今回の変更は純粋なロジックと文言で、pytest で確認しています）。

## 残課題の整理（社長の判断待ち／判断不要に分けた一覧）

### 社長の判断待ち（リーダーが ESCALATE 済み）
1. 部長の権限プロファイル（読み取り専用）を `permissions.yaml` に追加するか。追加しないと、head_llm を有効にしても全員がテンプレートにフォールバックする。E2E を検証課に移す件もこれが前提。
2. hourly `max_runs`：40 → 60 にするか。現状維持なら、予算待ちで止まった後に `scheduler continue` で再開する運用。
3. 部門の成果物を `docs/<部>/` にファイルとして書き込むか（書き込み権限の追加になる）。

### 判断不要で、次に着手できるもの（優先度順の案）
1. **M-1 の残り**：`ask` / `debug` / `human_summary` のほかの行に、Worker の文字列が rich のマークアップとして解釈される箇所が残っていないかの全体調査（TURN2 STEP5 の残課題2）。
2. **L-1 / L-2 / L-3（TURN2 の監査）**：parser のエラー文字列を伏せ字にする、部長の出力を保存時に伏せ字にする、部長の objective に DOC_RULE を付ける。D-3 の記述によると、L-3 は対応済みの可能性がある（要確認）。
3. **head_brief が Cost Governor の DENY で READY のまま残ると、自問ループが待ち続ける**（TURN2 STEP1 の残課題2）：READY のまま一定サイクル経過したら、テンプレートにフォールバックする仕組み。
4. **重役会議の招集判断と発言は決め打ち**：キーワードの誤検知（「売」「ユーザー」「企画」「サービス」「saas」が重複している）。L-3（TURN1）が未対応。
5. 秘書の計画（`_keyword_plan`）は決め打ちの骨格で、Goal に応じた部・課ごとの作業分解はまだ無い。会議が計画そのものを組み替える仕組みも範囲外のまま（agent-e の設計で未解決事項4）。
6. 確認事項の解決状態を文字列一致で判定している点（ID 化していない）と、取り消し（un-decide）が無い点。
