# Turn 4 wave step 2 (serial)
workers: agent-c, agent-d
schedule: serial(write): agent-c → agent-d

## `agent-c` ROLE `dev.bugfix` MODE `write`

(report: TURN4_WORKER_agent-c_STEP2_REPORT.md)
# TURN4 STEP2 REPORT — agent-c（ROLE: dev.bugfix / MODE: write）

## 結果
agent-b が T4-S1 の監査で挙げた Medium 1〜3 を修正し、テストを7件追加しました。全体テストは 364 passed / 3 skipped、ruff・mypy も通っています。コミットはしていません。

| 指摘 | 修正 |
|---|---|
| **1. R-4** Goal の全文が、伏せ字なしで外部 LLM のプロンプトに入る | `prompt_builder.build_task_prompt` で、タスク由来の値をすべて `redact_text` に通してから組み立てるようにした。対象は Title、Objective、Acceptance Criteria、付加コンテキスト `extra`（親タスクの情報、部長所見の `Goal:` 行、部門作業、自問監査、President Decisions など）。Constraints は新しく追加した `_redacted_constraints` で、JSON を読み込んで `redact_obj` で伏せ字にし、**JSON として正しい形のまま**埋め込む。役割のプロンプト本体（固定の文書）は対象外。プロンプトは `cursor_runner` からこの関数だけで作られるので、送信経路はここ1か所で揃う |
| **2.** approval の対話モードがタスク名の `[/]` で MarkupError になる | `approval_flow.run_interactive_approval_session` で、`describe_approval_prompt` の出力と最後の `human_next_actions` を `markup=False` で表示。`choice_result_message` は色のタグを残し、動的な値（承認 ID）だけを `escape` した |
| **3.** 並列 mock スレッドで例外が出ると、Worker の枠・予約予算・RUNNING が漏れる | `scheduler.run_once` の mock バッチで、`_finalize_execution` まで進まなかったジョブ（スレッドの例外、行が無い）を `_job_not_finalized` で判定し、`_recover_unfinalized_mock_job` で後始末する（下記）。正常な失敗（`exec=<id>` がある）は従来どおり |

修正3の後始末の内容:
- Worker を `FAILED` で終了する
- 予約した予算を解放する（`release_reservation`）
- `retry_count` を1増やし、再試行の上限内なら READY、超えたら BLOCKED にする（BLOCKED は既存の孤児停止の経路で、マネージャーへ移管される）
- 監査 `task_failed` に `reason=mock_thread_exception` と、伏せ字化・1行化した例外文（300字まで）を記録する
- リースは従来どおり解放する

## 変更したファイル
| ファイル | 内容 |
|---|---|
| `src/ai_company/services/prompt_builder.py` | `_redacted_constraints` を追加。`build_task_prompt` で動的な値を伏せ字化 |
| `src/ai_company/services/approval_flow.py` | 対話の表示を `markup=False` に。`choice_result_message` で ID を escape |
| `src/ai_company/services/scheduler.py` | `_TERMINAL_WORKER`、`_job_not_finalized`、`_recover_unfinalized_mock_job` を追加。mock バッチの結果処理から呼び出す |
| `tests/test_goal_redaction_and_mock_cleanup.py`（新規） | 7件（下記） |

テストの内訳:
- R-4（3件）
  - Goal に `password=…` を含む SaaS の依頼で、全タスク（計画・部門作業）のプロンプトに秘密の値が出ない（前提として、DB の objective や constraints には入っていることも確認）
  - title / objective / acceptance / constraints の伏せ字化と、Constraints の JSON が正しく読めること
  - 部長所見の `Goal:` 行の伏せ字化
- approval（2件）
  - タスク名 `監査是正 [/] 対応 [bold]x[/bold]` で対話セッションを実行し、例外にならず、文字どおり表示される（`Prompt.ask` は monkeypatch で置き換え）
  - `choice_result_message` が ID の `[/]` を escape する
- mock スレッド（2件）
  - 1件だけ例外を出させる → そのタスクは READY・retry 1・リース無し、Worker は FAILED、RELEASE の予算記録がある、監査が1件で秘密の値は伏せ字、同じバッチの他のジョブは正常
  - `max_retries=0` なら BLOCKED

## 検証（workdir、`.venv`）
| 実行 | 結果 |
|---|---|
| `pytest tests/test_goal_redaction_and_mock_cleanup.py` | 7 passed |
| `pytest`（全体） | **364 passed, 3 skipped**（195秒） |
| `ruff check src tests` | All checks passed（新しいテストの E501 を2か所直したあと） |
| `mypy src` | Success（46ファイル） |

## 未解決の課題・注意点
1. **R-4 の範囲**:
   - 伏せ字化の精度は `redact_text` のパターンに依存します。Low 4（`postgresql://` が漏れる）はまだ直していないので、Goal に `postgresql://user:pass@…` と書くと、そのまま送られます。次に直すことを推奨します。
   - 顧客名や個人名など、パターンに当たらない機密は伏せ字になりません。使用説明書に「Goal に機密を書かない」と明記するのは、このステップでは行っていません（docs 担当）。
2. **R-4 の副作用**:
   - `redact_text` は英語の `token: …` / `secret: …` のような形にも反応します。そのため、タスクの本文にそうした説明文があると、Worker に見える文言が `token=***` に変わることがあります（安全側の動作）。
   - 役割のプロンプト本体は対象外なので、スキーマの説明は変わりません。
3. **修正3**:
   - 例外の文言で原因を区別せず、一律に「再試行」として扱います。
   - スレッドのセッションでの途中の書き込み（実行ファイルや stdout）はロールバックされず、ディスクに残る場合があります（実害は無い）。
   - Cursor の逐次実行の経路は今回の対象外です（例外はそのまま上に伝わる）。
4. Low 4〜7 と、社長の判断待ちの項目は対象外です。
5. 実際の Cursor ランナーでの確認と、実際の端末での対話承認の確認はしていません（テストでは `Prompt.ask` を置き換えています）。

## `agent-d` ROLE `dev.bugfix` MODE `write`

(no report file; screen tail)
       33 +
       34 +# --- Low 4 ------------------
          +------------------------------
          +-----------------
       35 +
       36 +
       37 +@pytest.mark.parametrize(
       38 +    "uri",
       39 +    [
       40 +        f"postgresql://app:{SE
          +CRET}@db.internal:5432/main",
     … +79 lines
  ⎿  Allowed by auto mode

● 修正前の挙動でテストが失敗することを一時的に確
  かめます（確認後すぐ元に戻します）。

  Ran 1 shell command

● 全体のテストを実行しています。

  Ran 1 shell command

● 全体テストの完了を待っています（2〜3分）。

✻ Cooked for 1m 0s · done 1:55 · 1 shell still
  running

────────────────────────────────────────────────
❯
────────────────────────────────────────────────
  ⏵⏵ auto mode on · 1 shell · ↓ to manage
