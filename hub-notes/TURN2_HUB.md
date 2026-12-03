# Turn 2 leader hub

## Step 1
- default_next: `agent-a`
- NEXT: `agent-a, agent-d, agent-g`
- ROLE: `dev.implement`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes/TURN1_WORKER_agent-e_STEP3_REPORT.md
  の設計(2)「部長 head_brief（既定オフ、mockで
  決定論的）」を実装。permissions.yaml
  は変更せず、必要な権限追加は報告に案として記載
  。pytest/ruff/mypy通す。コミット禁止。

- schedule (mixed): serial(write): agent-a | parallel(read): agent-d, agent-g

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T2-S1`

- WORKER_FAILED `agent-a`: (FAILED: TimeoutError: timed out waiting for agent-a after prompt (saw_work=True, timeout_ms=600000))

- worker `agent-a` ROLE `dev.implement` MODE `write` snapshot → `TURN2_WORKER_agent-a_STEP1.md`

- worker `agent-d` ROLE `qa.review` MODE `read` snapshot → `TURN2_WORKER_agent-d_STEP1.md`

- worker `agent-g` ROLE `qa.acceptance` MODE `read` snapshot → `TURN2_WORKER_agent-g_STEP1.md`

- wave (mixed): `agent-a, agent-d, agent-g` → `TURN2_WAVE_STEP1.md`

## Step 2
- default_next: `agent-b`
- NEXT: `agent-b, agent-c`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: (1) autonomous が hourly max_runs

  の DEFER
  で空回りせず「予算待ち」で停止・案内（agent-g
  T2-S1
  課題1c）、該当テストは上限を上げ安定化。(2)
  agent-d R-2 ProgrammingError捕捉。(3) R-3
  redactに日本語キー追加。テスト追加、pytest/ruf
  f/mypy。コミット禁止。

- schedule (mixed): serial(write): agent-b | parallel(read): agent-c

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T2-S2`

- WORKER_FAILED `agent-b`: (FAILED: TimeoutError: timed out waiting for agent-b after prompt (saw_work=True, timeout_ms=600000))

- worker `agent-b` ROLE `dev.bugfix` MODE `write` snapshot → `TURN2_WORKER_agent-b_STEP2.md`

- worker `agent-c` ROLE `qa.review` MODE `read` snapshot → `TURN2_WORKER_agent-c_STEP2.md`

- wave (mixed): `agent-b, agent-c` → `TURN2_WAVE_STEP2.md`

## Step 3
- default_next: `agent-c`
- NEXT: `agent-d, agent-f, agent-e`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: agent-c T2-S2 レビューの

  H-1（上限却下をfatalにしない）と
  M-1（部長出力の議事録エスケープ+redact、to_dep
  artment_id検証）だけを最小修正しテスト追加。10
  分以内に終え報告。コミット禁止。

- schedule (mixed): serial(write): agent-d → agent-f | parallel(read): agent-e

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T2-S3`

- worker `agent-d` ROLE `dev.bugfix` MODE `write` snapshot → `TURN2_WORKER_agent-d_STEP3.md`

- worker `agent-f` ROLE `dev.implement` MODE `write` snapshot → `TURN2_WORKER_agent-f_STEP3.md`

- worker `agent-e` ROLE `qa.review` MODE `read` snapshot → `TURN2_WORKER_agent-e_STEP3.md`

- wave (mixed): `agent-d, agent-f, agent-e` → `TURN2_WAVE_STEP3.md`

## Step 4
- default_next: `agent-d`
- NEXT: `agent-g, agent-c, agent-b`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes/TURN2_WORKER_agent-e_STEP3_REPORT.md
  の M-1（費用上限DEFERで空回り）と
  L-1/L-2/L-5（redact拡張）を最小修正しテスト追
  加。10分以内。コミット禁止。

- schedule (mixed): serial(write): agent-g → agent-c | parallel(read): agent-b

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T2-S4`

- worker `agent-g` ROLE `dev.bugfix` MODE `write` snapshot → `TURN2_WORKER_agent-g_STEP4.md`

- worker `agent-c` ROLE `dev.implement` MODE `write` snapshot → `TURN2_WORKER_agent-c_STEP4.md`

- worker `agent-b` ROLE `sec.audit` MODE `read` snapshot → `TURN2_WORKER_agent-b_STEP4.md`

- wave (mixed): `agent-g, agent-c, agent-b` → `TURN2_WAVE_STEP4.md`

## Step 5
- default_next: `agent-e`
- NEXT: `agent-a, agent-d, agent-e`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes/TURN2_WORKER_agent-b_STEP4_REPORT.md
  の H-1, M-1, M-2 を最小修正しテスト追加。10分
  以内。コミット禁止。

- schedule (mixed): serial(write): agent-a → agent-d | parallel(read): agent-e

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T2-S5`

- worker `agent-a` ROLE `dev.bugfix` MODE `write` snapshot → `TURN2_WORKER_agent-a_STEP5.md`

- worker `agent-d` ROLE `dev.bugfix` MODE `write` snapshot → `TURN2_WORKER_agent-d_STEP5.md`

- worker `agent-e` ROLE `design.architecture` MODE `read` snapshot → `TURN2_WORKER_agent-e_STEP5.md`

- wave (mixed): `agent-a, agent-d, agent-e` → `TURN2_WAVE_STEP5.md`

## Step 6
- default_next: `agent-f`
- NEXT: `agent-f, agent-g, agent-b`
- ROLE: `dev.implement`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes/TURN2_WORKER_agent-e_STEP5_REPORT.md
  の増分(1)「decide回答を後続プロンプト/計画へ
  反映」のみ実装（permissions.yaml は変更禁止）
  。テスト追加。10分以内。コミット禁止。

- schedule (mixed): serial(write): agent-f | parallel(read): agent-g, agent-b

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T2-S6`

- worker `agent-f` ROLE `dev.implement` MODE `write` snapshot → `TURN2_WORKER_agent-f_STEP6.md`

- worker `agent-g` ROLE `qa.acceptance` MODE `read` snapshot → `TURN2_WORKER_agent-g_STEP6.md`

- worker `agent-b` ROLE `docs.review` MODE `read` snapshot → `TURN2_WORKER_agent-b_STEP6.md`

- wave (mixed): `agent-f, agent-g, agent-b` → `TURN2_WAVE_STEP6.md`

## Step 7
- default_next: `agent-g`
- NEXT: `agent-c, agent-e`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: (1) 単独 status

  が予算待ちを案内しない件（agent-g T2-S6
  課題3）、(2) start 画面の部門別状況に Work
  Order が出ない件、(3) head_brief
  全員スキップを start 画面に表示、(4) mock の
  department_work が決定論的 summary
  を返す。テスト追加。10分以内。コミット禁止。

- schedule (serial): serial(write): agent-c → agent-e

- worker `agent-c` ROLE `dev.bugfix` MODE `write` snapshot → `TURN2_WORKER_agent-c_STEP7.md`

- worker `agent-e` ROLE `docs.write` MODE `write` snapshot → `TURN2_WORKER_agent-e_STEP7.md`

- wave (serial): `agent-c, agent-e` → `TURN2_WAVE_STEP7.md`

