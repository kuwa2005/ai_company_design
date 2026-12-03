# Turn 4 leader hub

## Step 1
- default_next: `agent-a`
- NEXT: `agent-a, agent-b, agent-f`
- ROLE: `qa.acceptance`
- STATUS: `CONTINUE`
- INSTRUCTION: 最終受け入れ。スクラッチで社内ツ

  ール/SaaS依頼を start --autonomous --runner
  mock→status→decide→continue --project
  で通し、会社像要素別に最終判定。社長判断待ち事
  項を明記。編集禁止。

- schedule (mixed): serial(write): agent-f | parallel(read): agent-a, agent-b

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T4-S1`

- worker `agent-a` ROLE `qa.acceptance` MODE `read` snapshot → `TURN4_WORKER_agent-a_STEP1.md`

- worker `agent-b` ROLE `sec.audit` MODE `read` snapshot → `TURN4_WORKER_agent-b_STEP1.md`

- worker `agent-f` ROLE `docs.write` MODE `write` snapshot → `TURN4_WORKER_agent-f_STEP1.md`

- wave (mixed): `agent-a, agent-b, agent-f` → `TURN4_WAVE_STEP1.md`

## Step 2
- default_next: `agent-b`
- NEXT: `agent-c, agent-d`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes/TURN4_WORKER_agent-b_STEP1_REPORT.md
  の Medium 1〜3（R-4 Goalのプロンプト前redact
  、approval_flow対話のescape、mockスレッド後始
  末）を修正しテスト追加。10分以内。コミット禁止
  。

- schedule (serial): serial(write): agent-c → agent-d

- worker `agent-c` ROLE `dev.bugfix` MODE `write` snapshot → `TURN4_WORKER_agent-c_STEP2.md`

- worker `agent-d` ROLE `dev.bugfix` MODE `write` snapshot → `TURN4_WORKER_agent-d_STEP2.md`

- wave (serial): `agent-c, agent-d` → `TURN4_WAVE_STEP2.md`

## Step 3
- default_next: `agent-c`
- NEXT: `agent-e, agent-g`
- ROLE: `qa.review`
- STATUS: `CONTINUE`
- INSTRUCTION: agent-d T4-S2

  の未報告差分（redact URI、parser
  _err_val、closure中のstatus予算待ち）と
  agent-c T4-S2
  差分をレビューし重要度付き報告。全体pytest 382
  passed は確認済み。編集禁止。

- schedule (mixed): serial(write): agent-g | parallel(read): agent-e

- reader snapshot: `/tmp/herdr-turns-snapshots/118456923149/T4-S3`

- worker `agent-e` ROLE `qa.review` MODE `read` snapshot → `TURN4_WORKER_agent-e_STEP3.md`

- worker `agent-g` ROLE `docs.write` MODE `write` snapshot → `TURN4_WORKER_agent-g_STEP3.md`

- wave (mixed): `agent-e, agent-g` → `TURN4_WAVE_STEP3.md`

## Step 4
- default_next: `agent-d`
- NEXT: `agent-d`
- ROLE: `dev.bugfix`
- STATUS: `CONTINUE`
- INSTRUCTION: hub-notes/TURN4_WORKER_agent-e_STEP3_REPORT.md
  の M-1（URIパターン線形化、_err_valは切詰め後
  redact、redact_text("a."*20000)<1秒の回帰テス
  ト）、L-1（資格情報ありURIのみ隠す・終端修正）
  、L-2、L-3、Info予約予算漏れを修正。10分以内。
  コミット禁止。

- schedule (single): serial(write): agent-d

- worker `agent-d` ROLE `dev.bugfix` MODE `write` snapshot → `TURN4_WORKER_agent-d_STEP4.md`

- wave (single): `agent-d` → `TURN4_WAVE_STEP4.md`

## Step 5
- default_next: `agent-e`
- NEXT: `agent-a`
- ROLE: `plan.requirements`
- STATUS: `ESCALATE`
- INSTRUCTION: 社長判断待ち。決定論的に実装可能

  な範囲は完了（398 passed、ruff/mypy OK、permis
  sions/budget無変更）。残りは承認が必要: (1)
  permissions.yamlに部長5種(読取専用)・design_en
  gineer・test_reviewer(E2E)の権限追加可否 (2)
  hourly max_runs 40→60可否 (3) 部門成果物をdocs
  /<部>/へ書込可否。回答まで編集禁止。


Stopped: leader STATUS: ESCALATE at turn 4 step 5

