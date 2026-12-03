# Turn 1 leader hub

- MARKER_MISSING: `HUB-DIRECTIVE T1-S1` not on screen; format retry once

- MARKER_MISSING_AFTER_RETRY: parsed whole snapshot (may include stale fields)

## Step 1
- default_next: `agent-a`
- NEXT: `agent-a`
- ROLE: `_(none)_`
- STATUS: `CONTINUE`
- INSTRUCTION: _(missing)_

- schedule (single): serial(write): agent-a

- worker `agent-a` ROLE `_(none)_` MODE `write` snapshot → `TURN1_WORKER_agent-a_STEP1.md`

- wave (single): `agent-a` → `TURN1_WAVE_STEP1.md`

- MARKER_MISSING: `HUB-DIRECTIVE T1-S2` not on screen; format retry once

- MARKER_MISSING_AFTER_RETRY: parsed whole snapshot (may include stale fields)

## Step 2
- default_next: `agent-b`
- NEXT: `agent-b`
- ROLE: `_(none)_`
- STATUS: `CONTINUE`
- INSTRUCTION: _(missing)_

- schedule (single): serial(write): agent-b

- worker `agent-b` ROLE `_(none)_` MODE `write` snapshot → `TURN1_WORKER_agent-b_STEP2.md`

- wave (single): `agent-b` → `TURN1_WAVE_STEP2.md`

- MARKER_MISSING: `HUB-DIRECTIVE T1-S3` not on screen; format retry once

- MARKER_MISSING_AFTER_RETRY: parsed whole snapshot (may include stale fields)

## Step 3
- default_next: `agent-c`
- NEXT: `agent-e, agent-f`
- ROLE: `design.architecture`
- STATUS: `CONTINUE`
- INSTRUCTION: 次の2点を設計する。(1)

  会議の決議から、招集した部の追加タスク（営業の
  提案資料、法務の事前点検など）を department_id
  付きで起票する仕組みと、その上限。(2)
  部長を短命の LLM Worker として
  Queue、Scheduler、Cost Governor
  経由で呼ぶ任意機能。既定はオフで、mock runner
  では決定論的に動く。出力の JSON
  スキーマと、小タスクへの分解（依存関係と順序つ
  き）も示す。編集はしない。

- schedule (mixed): serial(write): agent-f | parallel(read): agent-e

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T1-S3`

- worker `agent-e` ROLE `design.architecture` MODE `read` snapshot → `TURN1_WORKER_agent-e_STEP3.md`

- worker `agent-f` ROLE `dev.bugfix` MODE `write` snapshot → `TURN1_WORKER_agent-f_STEP3.md`

- wave (mixed): `agent-e, agent-f` → `TURN1_WAVE_STEP3.md`

## Step 4
- default_next: `agent-d`
- NEXT: `agent-g, agent-c`
- ROLE: `dev.implement`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes/TURN1_WORKER_agent-e_STEP3_REPORT.md
  の設計(1)「会議決議→Work Order起票」を実装。
  上限・冪等・テスト込み。設計(2)は対象外。pytes
  t/ruffを通す。コミット禁止。

- schedule (mixed): serial(write): agent-g | parallel(read): agent-c

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T1-S4`

- worker `agent-g` ROLE `dev.implement` MODE `write` snapshot → `TURN1_WORKER_agent-g_STEP4.md`

- worker `agent-c` ROLE `qa.review` MODE `read` snapshot → `TURN1_WORKER_agent-c_STEP4.md`

- wave (mixed): `agent-g, agent-c` → `TURN1_WAVE_STEP4.md`

## Step 5
- default_next: `agent-e`
- NEXT: `agent-a, agent-d`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes の agent-c STEP4

  レビューの H-1, M-1, M-2, M-3
  を修正し、テスト漏れ1〜4,7を追加。agent-g報告
  の課題2(parserでsummary保持)も修正。pytest/ruf
  f/mypy通す。コミット禁止。

- schedule (mixed): serial(write): agent-a | parallel(read): agent-d

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T1-S5`

- worker `agent-a` ROLE `dev.bugfix` MODE `write` snapshot → `TURN1_WORKER_agent-a_STEP5.md`

- worker `agent-d` ROLE `sec.audit` MODE `read` snapshot → `TURN1_WORKER_agent-d_STEP5.md`

- wave (mixed): `agent-a, agent-d` → `TURN1_WAVE_STEP5.md`

## Step 6
- default_next: `agent-f`
- NEXT: `agent-e, agent-b`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes の agent-d STEP5 監査の

  M-1（READ専用kindに--mode
  read_only）、M-2（issues型正規化）、L-1/L-2（
  議事録のGoalを引用化+redact）を修正しテスト追
  加。pytest/ruff/mypy通す。コミット禁止。

- schedule (mixed): serial(write): agent-e | parallel(read): agent-b

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T1-S6`

- WORKER_FAILED `agent-b`: (FAILED: TimeoutError: timed out waiting for agent-b after prompt (saw_work=True, timeout_ms=600000))

- worker `agent-e` ROLE `dev.bugfix` MODE `write` snapshot → `TURN1_WORKER_agent-e_STEP6.md`

- worker `agent-b` ROLE `research.root-cause` MODE `read` snapshot → `TURN1_WORKER_agent-b_STEP6.md`

- wave (mixed): `agent-e, agent-b` → `TURN1_WAVE_STEP6.md`

## Step 7
- default_next: `agent-g`
- NEXT: `agent-c, agent-f`
- ROLE: `dev.test-impl`
- STATUS: `CONTINUE`
- INSTRUCTION: test_department_orders.py の test

  _autonomous_mock_completes_with_work_orders
  の不安定さを修正。秒精度タイムスタンプ比較が疑
  わしい（agent-b途中調査）。順序はID/イベント順
  で判定する等、本体挙動は変えずにテストを堅牢化
  。pytest全体を2回通す。コミット禁止。

- schedule (serial): serial(write): agent-c → agent-f

- worker `agent-c` ROLE `dev.test-impl` MODE `write` snapshot → `TURN1_WORKER_agent-c_STEP7.md`

- worker `agent-f` ROLE `docs.write` MODE `write` snapshot → `TURN1_WORKER_agent-f_STEP7.md`

- wave (serial): `agent-c, agent-f` → `TURN1_WAVE_STEP7.md`

