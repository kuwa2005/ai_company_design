# Turn 1 wave step 1 (single)
workers: agent-a
schedule: serial(write): agent-a

## `agent-a` ROLE `_(none)_` MODE `write`

(report: TURN1_WORKER_agent-a_STEP1_REPORT.md)
# TURN1 agent-a STEP1 レポート（write モード）

## 結果

### 議論：今の実装に足りなかったもの
| コンセプト | 実装前の状態 | 判定 |
|---|---|---|
| 社長・秘書 | `human_owner` / `secretary` あり | ある |
| 部長クラス | `technical_director`（開発系）のみ。営業・マーケ・品質保証・法務の部長は無かった | 不足 |
| 部 → 課 → 担当 | `roles.py` は役職と上下関係（`reports_to`）の一覧だけ。「部」「課」の概念が無かった | 不足 |
| 重役会議 | 無い。秘書がキーワードで計画を作り、そのまま起票していた | 不足 |
| 部門別の専門業務 | 完了前の自問ループ（closure loops）に、部署相当のロールが監査として存在 | 一部ある（どの部の仕事か紐付けが無い） |

### 実装したもの（今回の範囲）
1. **組織モデル `src/ai_company/org.py`**（部 → 課 → 担当ロール）
   - 7部: 秘書室／開発部（設計課・開発課・検証課）／品質保証部（独立検証課・判定課・品質監査課）／営業部（営業課・カスタマーサクセス課）／マーケティング部（商品企画課）／法務部（コンプライアンス課）／運用保守部（情報システム課・保守課）
   - `validate_org()`：既存の全ロールがどこかの部に属していること、部長が実在することなどを検査（現在の不整合は0件）
   - `org_tree_text()`、`home_of_role()`、`department_label()`
2. **部長ロールの追加 `roles.py` / `ui_ja.py`**：`qa_director`, `sales_director`, `marketing_director`, `legal_director`, `operations_director`（開発部長は既存の `technical_director`）
   - **設計判断**：部長は、どの Worker の `reports_to` にも入れていません。そのためエスカレーション経路（実行職 → 実装マネージャー → 技術責任者 → 社長）は変わらず、「部長の再計画」Worker が誤って起動されることもありません。所属（org.py）と失敗時の上申経路（roles.py）は、別々の見方として分けています。
3. **重役会議 `src/ai_company/services/executive_meeting.py`**
   - 出席者の決め方：秘書室・開発部・品質保証部は常任。そのほかの部は依頼文のキーワードで招集（`--all-departments` を付けると全部長を招集）
   - 各部長の発言（担当する仕事・懸念点）、タスクの「部/課/担当」への割り当て（開発部の中は、作業の種類で設計課・開発課・検証課に振り分け）、部門間の引き継ぎ、完了前の自問を各部がどの順で行うか、決定事項、社長への確認事項
   - 議事録は `.ai_company/meetings/<案件ID>_kickoff.md` に保存し、監査イベント `executive_meeting_held` を記録
   - 会議の処理自体は Worker を起動せず、タスクの振り先も変更しません（Queue → Scheduler → Cost Governor の原則を維持）
4. **秘書との連携 `secretary.start_goal`**：計画 → 起票 → 重役会議の順に実行し、`StartResult.meeting` に議事録を格納。`hold_meeting=False` で会議を省略可能
5. **CLI `cli.py`**：`ai-company org`（組織図）、`ai-company meeting "Goal"`（議事録のプレビュー。DB には書かない）、`start --no-meeting` / `--all-departments`。`start` 実行時に会議の要約を表示
6. **文書**：`なにができる.md`、`使用説明書.md` に追記

## 変更ファイル
- 新規: `src/ai_company/org.py`, `src/ai_company/services/executive_meeting.py`, `tests/test_org_meeting.py`
- 変更: `src/ai_company/roles.py`, `src/ai_company/ui_ja.py`, `src/ai_company/paths.py`（`meetings_dir()`）, `src/ai_company/services/secretary.py`, `src/ai_company/cli.py`, `なにができる.md`, `使用説明書.md`
- コミットはしていません

## 検証（実施したもの）
- ベースライン（変更前）: `pytest -q` → 109 passed, 3 skipped
- 変更後: `pytest -q` → **116 passed, 3 skipped**（新規テスト7件を含む）
- `ruff check src tests` → All checks passed
- `mypy src/ai_company/org.py src/ai_company/services/executive_meeting.py` → no issues
- 手動 E2E（スクラッチ領域で実施）: `ai-company start "顧客向け勤怠Webサービスを販売したい" --autonomous --runner mock` → 出席6部、割り当て（設計課3・開発課2・検証課2）を表示し、議事録ファイルを作成。自動実行は「実装完了」で停止（23サイクル）
- 実 Cursor ランナーでの確認は**していません**

## 残課題・次ステップ案
1. **部長の判断がまだ定型文**：発言は決め打ちのテンプレートです。部長を短命 Worker（LLM）として呼び、会議で実際に判断させる（例：法務部長が「個人情報あり → 法務レビューのタスクを追加」）のが次の段階です。その場合も、Scheduler と Cost Governor を経由させる必要があります。
2. **会議の決定がタスク計画に反映されない**：いまは割り当てを記録するだけで、計画のタスクを増やしたり減らしたりしません。招集した部の要求（営業の提案資料、法務の事前点検など）を、実装段階の前倒しタスクとして起票できるようにする余地があります。
3. **マーケティング部の課が1つだけ**：商品企画課のみです。市場調査・広報の専任ロールと、それに対応する自問フェーズはまだありません。
4. **タスクに部/課の情報を保存していない**：所属は役割とタイトルから毎回計算しています。`status` や `task list` で部/課ごとに集計するなら、Task への列追加（alembic マイグレーション）が必要です。
5. **課長がほぼ不在**：開発部の3課の課長はすべて `engineering_manager` が兼ねています。課ごとの課長ロールを置くかどうかは、エスカレーション経路の見直しと合わせて判断が必要です。
6. 設計文書（`02_SYSTEM_ARCHITECTURE.md`, `03_SECRETARY_AGENT.md`, `07_DATA_MODEL.md`）への反映は未着手です。
