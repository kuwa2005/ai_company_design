# Turn 3 leader hub

- MARKER_MISSING: `HUB-DIRECTIVE T3-S1` not on screen; format retry once

- MARKER_MISSING_AFTER_RETRY: parsed whole snapshot (may include stale fields)

## Step 1
- default_next: `agent-a`
- NEXT: `agent-a`
- ROLE: `_(none)_`
- STATUS: `CONTINUE`
- INSTRUCTION: _(missing)_

- schedule (single): serial(write): agent-a

- worker `agent-a` ROLE `_(none)_` MODE `write` snapshot → `TURN3_WORKER_agent-a_STEP1.md`

- wave (single): `agent-a` → `TURN3_WAVE_STEP1.md`

## Step 2
- default_next: `agent-b`
- NEXT: `agent-b, agent-g, agent-c, agent-d`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: READY/DEFERのまま一定サイクル経過した
  head_brief をテンプレートへフォールバックし自
  問ループ待ちを解消（agent-a T3-S1 残課題3）。
  テスト追加。10分以内。コミット禁止。

- schedule (mixed): serial(write): agent-b → agent-g | parallel(read): agent-c, agent-d

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T3-S2`

- worker `agent-b` ROLE `dev.bugfix` MODE `write` snapshot → `TURN3_WORKER_agent-b_STEP2.md`

- worker `agent-g` ROLE `dev.implement` MODE `write` snapshot → `TURN3_WORKER_agent-g_STEP2.md`

- worker `agent-c` ROLE `sec.audit` MODE `read` snapshot → `TURN3_WORKER_agent-c_STEP2.md`

- worker `agent-d` ROLE `qa.review` MODE `read` snapshot → `TURN3_WORKER_agent-d_STEP2.md`

- wave (mixed): `agent-b, agent-g, agent-c, agent-d` → `TURN3_WAVE_STEP2.md`

## Step 3
- default_next: `agent-c`
- NEXT: `agent-e, agent-d, agent-f`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes/TURN3_WORKER_agent-c_STEP2_REPORT.md
  の推奨修正1〜3（markup=False付与、Table/一覧
  のescape、secretary.py:863 escape整理、PoCを回
  帰テスト化）を実装。10分以内。コミット禁止。

- schedule (mixed): serial(write): agent-e | parallel(read): agent-d, agent-f

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T3-S3`

- worker `agent-e` ROLE `dev.bugfix` MODE `write` snapshot → `TURN3_WORKER_agent-e_STEP3.md`

- worker `agent-d` ROLE `qa.review` MODE `read` snapshot → `TURN3_WORKER_agent-d_STEP3.md`

- worker `agent-f` ROLE `qa.review` MODE `read` snapshot → `TURN3_WORKER_agent-f_STEP3.md`

- wave (mixed): `agent-e, agent-d, agent-f` → `TURN3_WAVE_STEP3.md`

## Step 4
- default_next: `agent-d`
- NEXT: `agent-a, agent-g, agent-c`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes/TURN3_WORKER_agent-d_STEP3_REPORT.md
  の Q-1〜Q-3 修正、Q-4 は監査起票のriskをhigh
  上限に。テスト追加。10分以内。コミット禁止。

- schedule (mixed): serial(write): agent-a → agent-g | parallel(read): agent-c

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T3-S4`

- worker `agent-a` ROLE `dev.bugfix` MODE `write` snapshot → `TURN3_WORKER_agent-a_STEP4.md`

- worker `agent-g` ROLE `dev.bugfix` MODE `write` snapshot → `TURN3_WORKER_agent-g_STEP4.md`

- worker `agent-c` ROLE `qa.acceptance` MODE `read` snapshot → `TURN3_WORKER_agent-c_STEP4.md`

- wave (mixed): `agent-a, agent-g, agent-c` → `TURN3_WAVE_STEP4.md`

## Step 5
- default_next: `agent-e`
- NEXT: `agent-b, agent-f`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes/TURN3_WORKER_agent-c_STEP4_REPORT.md
  の N-1（continue案内に--project付与、かつproj
  ect無し時もDONE条件の案件を完了処理）、N-2（完
  了後decideで改訂起票時は案件をACTIVEに戻す）、
  N-3（runner推定）を修正しテスト追加。10分以内
  。コミット禁止。

- schedule (mixed): serial(write): agent-b | parallel(read): agent-f

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T3-S5`

- worker `agent-b` ROLE `dev.bugfix` MODE `write` snapshot → `TURN3_WORKER_agent-b_STEP5.md`

- worker `agent-f` ROLE `sec.audit` MODE `read` snapshot → `TURN3_WORKER_agent-f_STEP5.md`

- wave (mixed): `agent-b, agent-f` → `TURN3_WAVE_STEP5.md`

## Step 6
- default_next: `agent-f`
- NEXT: `agent-d, agent-e`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes/TURN3_WORKER_agent-f_STEP5_REPORT.md
  の S-1（_parent_context と自タスクの
  Objective/Acceptance
  を行ごと引用＋DATA明記）、S-2、S-3、S-4
  を修正し PoC
  を回帰テスト化。10分以内。コミット禁止。

- schedule (mixed): serial(write): agent-d | parallel(read): agent-e

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T3-S6`

- worker `agent-d` ROLE `dev.bugfix` MODE `write` snapshot → `TURN3_WORKER_agent-d_STEP6.md`

- worker `agent-e` ROLE `qa.review` MODE `read` snapshot → `TURN3_WORKER_agent-e_STEP6.md`

- wave (mixed): `agent-d, agent-e` → `TURN3_WAVE_STEP6.md`

## Step 7
- default_next: `agent-g`
- NEXT: `agent-c, agent-g`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes/TURN3_WORKER_agent-e_STEP6_REPORT.md
  の H-1（_project_complete に未完了
  department_work/head_brief 無しを追加、回帰テ
  ストで改訂実行を確認）、M-1、L-1
  を修正。10分以内。コミット禁止。

- schedule (serial): serial(write): agent-c → agent-g

- worker `agent-c` ROLE `dev.bugfix` MODE `write` snapshot → `TURN3_WORKER_agent-c_STEP7.md`

- worker `agent-g` ROLE `docs.write` MODE `write` snapshot → `TURN3_WORKER_agent-g_STEP7.md`

- wave (serial): `agent-c, agent-g` → `TURN3_WAVE_STEP7.md`

