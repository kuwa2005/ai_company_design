# Turn 1 wave step 7 (serial)
workers: agent-c, agent-f
schedule: serial(write): agent-c → agent-f

## `agent-c` ROLE `dev.test-impl` MODE `write`

(report: TURN1_WORKER_agent-c_STEP7_REPORT.md)
# TURN1 STEP7 REPORT — agent-c（ROLE: dev.test-impl / MODE: write）

## 結果
- `tests/test_department_orders.py::test_autonomous_mock_completes_with_work_orders` を堅牢化しました。「全部門の作業指示が完了してから自問ループ（still_needed）を起票する」という確認を、**秒精度のタイムスタンプではなく、監査イベントの挿入順**で判定するように変えました。
- 本体のコードは変更していません。変更はテストファイル1本だけです。コミットもしていません。

## 変更ファイル
`tests/test_department_orders.py`（未追跡の新規ファイル。他の人の作業中の内容は変えていません）
- `from sqlalchemy import literal_column` を追加しました。
- ヘルパー `_audit_sequence(session)` を追加しました。`audit_events` を SQLite の暗黙の `rowid` 順に並べ、`(rowid, event_type, target_id)` を返します。
  - 監査ログは追記専用（削除が無い）なので、rowid は単調に増え、`record_audit()` を呼んだ順を表します。
- 判定を次のように置き換えました。
  - 旧: `task_completed.created_at <= 最初の STILL_NEEDED タスクの created_at`（dict で上書きするため最後のイベントが残る。秒精度の比較）
  - 新: 各作業指示について、最初の `task_completed` の rowid が、STILL_NEEDED タスクの `task_created` イベントのうち最小の rowid より **厳密に小さい** こと。イベントが無い場合と、順序が逆の場合は、それぞれ別の説明付きメッセージで失敗します。
- 他の確認（release_candidate がある、Project が DONE、作業指示が4件すべて DONE、検証プランが付いていない）はそのまま残しています。

## 不安定になる原因の見立て（未確定）
- `created_at` は `server_default=func.now()` で、SQLite の `CURRENT_TIMESTAMP`（**秒精度**）です。
- セッションは `autoflush=False` なので、1回の flush の中では INSERT がマッパーの順（tasks → audit_events など）に発行されます。そのため、コードで書いた順序とタイムスタンプの順序が、秒の境界をまたぐと逆転し得ます。高負荷時に全体を実行したときだけ失敗する、という症状とも合います。
- ただし、逆転が実際に起きる瞬間は捕捉できていません。仮説の段階です（agent-b の調査はタイムアウトで途中終了しています）。

## 検証
| 実行 | 結果 |
|---|---|
| 対象テストを単体で5回 | 5/5 passed（3.8〜6.8秒） |
| `ruff check tests/test_department_orders.py` | All checks passed |
| `pytest -q` 全体 1回目 | **178 passed, 3 skipped**（88.8秒） |
| `pytest -q` 全体 2回目 | **178 passed, 3 skipped**（68.4秒） |

（workdir の `.venv`、`-p no:cacheprovider` で実行）

## 未解決事項
1. 修正前のテストが失敗するところは、今回は再現していません。旧テストで失敗した実績があるのは STEP5（133 passed / 1 failed）だけです。2回とも成功したことは、不安定さが無くなった証明にはなりません。
2. `rowid` を使う判定は SQLite が前提です。テストの DB は `tmp_env` 配下の SQLite ファイルなので現状は問題ありませんが、PostgreSQL などでテストする場合は書き換えが必要です。根本的には、`AuditEvent` に単調増加する連番列を持たせるのが望ましいですが、本体の変更になるため今回の範囲外としました。
3. 本体の他の箇所でも `created_at` で順序を判定しているところ（例: `_order_tasks` や、本体側の `order_by(created_at)`）は、同じ秒精度の問題を抱えています。並び順に依存するアサーションは今回のテストには無いため、触っていません。

## `agent-f` ROLE `docs.write` MODE `write`

(report: TURN1_WORKER_agent-f_STEP7_REPORT.md)
# TURN1 / STEP7 レポート — agent-f（ROLE: docs.write / MODE: write）

## 結果
組織（部・課）、重役会議、部門作業指示（Work Order）、新しい CLI（`org` / `meeting` / `task list --dept` / `start --no-meeting` / `--all-departments`）を、指定の4文書に反映しました。
未決事項3点（`max_runs: 40` を超えること、部門成果物をファイルとして残す権限、部長の LLM 化）も記載しました。
コードは変更していません。コミットもしていません。

内容は、文書の想像ではなく実装（`org.py`、`executive_meeting.py`、`department_orders.py`、`secretary.py`、`tasks.py`、`workers.py`、`cursor_runner.py`、`config.py`、`settings.yaml`、alembic 0002）を読んで書いています。

## 変更したファイル
| ファイル | 変更内容 |
|---|---|
| `README.md`（+41/-1） | コンセプト図に「Executive Meeting」を追加。新しい節「組織モデル（部・課・重役会議）」を追加：7部の表（id・部長ロール・課・招集条件）、Work Order と議事録の保存先、新しい CLI の例、未決事項3点 |
| `概要.md`（+19） | 構成図に重役会議を追加。新しい節「会社としての組織（部・課・重役会議）」を追加：流れ、部と課、会議、Work Order、見える化、変わらないこと（Worker を直接起動しない・エスカレーションはロール経由）、`--no-meeting`。未決事項は README を参照する形にしました |
| `07_DATA_MODEL.md`（+84） | Task に `department_id` / `section_id` を追加。新しい節「13. 組織（部・課）と重役会議」を追加：列の定義、索引、移行（起動時の自動移行と alembic 0002）、部と課の id の一覧、`kind=department_work` の表し方（`constraints` JSON のキー、冪等性、読み取り専用、proposed_tasks の無視、closure の待ち合わせ）、`meeting_resolutions` の設定、議事録ファイル、監査イベント3種（`executive_meeting_held` / `meeting_work_order_issued` / `meeting_work_order_deferred`）、データモデル上の未決事項 |
| `03_SECRETARY_AGENT.md`（+64） | 責務に「重役会議の招集」を、できないことに「会議を理由にした Worker の直接起動」を追加。新しい節「8. 重役会議」を追加：処理の流れ（関数名つき）、招集の規則、議事録の項目、Work Order のテンプレート5件の表、上限、status での部/課の表示、未決事項3点 |

## 検証（実施したもの）
文書だけの変更なので、pytest と ruff は実行していません。代わりに、文書の記述が実際の動作と合っているかを CLI で確かめました（スクラッチ領域、`.venv/bin/ai-company`）。

- `ai-company org`：7部の組織図が表示されました（文書の表と一致）。
- `ai-company meeting "顧客向け勤怠Webサービスを販売したい"`：議事録がプレビューされ、cwd に `.ai_company` は作られませんでした（DB には書かない、という記述どおり）。営業部・マーケティング部・法務部が招集され、Work Order は `sales.proposal` / `sales.onboarding` / `marketing.value` / `legal.precheck` の4件（1会議あたり4件の上限どおり）。
- `ai-company start …`（会議あり）：`.ai_company/meetings/<project_id>_kickoff.md` が作られました。`task list --dept 法務部` で「法務事前点検」が1件出ました。`status` に「部門別の状況（部／課）」が7行出ました。
- `ai-company start … --no-meeting`：タスク7件。`department_work` は0件、議事録ファイルなし。部/課は推定で入りました（開発部の3課）。
- `--mode ask` は `config/cursor_runner.yaml` の `read_only_mode: ask` と `cursor_runner.py` で確認しました。

## 未決事項・気づいた点
1. **文書に書いた未決事項3点はどれも未決のまま**です（max_runs の扱い、部門成果物をファイル化する権限、部長の LLM 化）。どれも社長かリーダーの判断が必要です。
2. **CLI の出力をパイプで途中で切ると、`start` の結果がロールバックされる**：`ai-company start … | head -4` と実行すると、「作成したタスク: 7」と表示されたのに DB は空でした。パイプが閉じて書き込みで例外になり、`session_scope` がロールバックしたと見ています（推測。原因はコードで確かめていません）。一方で `audit.jsonl` には `staffing_requested` が残っていて、DB と食い違います。会議機能とは関係ない既存の動きと思われますが、記録しておきます。
3. （確認済み・問題なし）`meeting` のプレビューで「担当: 設計課: 」の後ろが空に見えたのは、端末の折り返しのためでした。保存された議事録には「Goal分解とスコープ定義、アーキテクチャ／境界整理、データモデル設計」が入っています。
4. `07_DATA_MODEL.md` の秒単位の `created_at` の注記は、agent-c の STEP7 の見立て（仮説）に基づいています。
5. 文書の中で、関連する `なにができる.md`、`使用説明書.md`、`09_CLI_AND_USER_EXPERIENCE.md` は今回の指示の対象外なので、更新していません。新しい CLI を載せるなら、次はここです。
