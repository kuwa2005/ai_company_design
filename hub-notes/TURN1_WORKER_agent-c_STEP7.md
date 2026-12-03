# Turn 1 worker `agent-c` step 7
ROLE: dev.test-impl
MODE: write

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
