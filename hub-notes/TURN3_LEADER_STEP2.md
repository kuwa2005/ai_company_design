# Turn 3 leader step 2

● HUB-DIRECTIVE T3-S2
  NEXT: agent-b
  ROLE: dev.bugfix
  INSTRUCTION:
  READY/DEFERのまま一定サイクル経過した
  head_brief をテンプレートへフォールバックし自
  問ループ待ちを解消（agent-a T3-S1 残課題3）。
  テスト追加。10分以内。コミット禁止。
  NEXT: agent-g
  ROLE: dev.implement
  INSTRUCTION: org.py の招集キーワード誤検知（売
  /ユーザー/企画/サービス/saas の重複）を整理し
  、社内ツール依頼で営業・マーケが招集されないよ
  うにする。テスト追加。10分以内。コミット禁止。
  NEXT: agent-c
  ROLE: sec.audit
  INSTRUCTION: cli.py の ask/debug/status/task
  系で Worker 由来文字列が rich markup として解
  釈される箇所を全調査し一覧化。編集禁止。
  NEXT: agent-d
  ROLE: qa.review
  INSTRUCTION: agent-a T3-S1
  の差分（closure_loops GAP_FIX_ROLES, 表示名変
  更）をレビューし重要度付き報告。編集禁止。
  STATUS: CONTINUE

✻ Sautéed for 7s · done 0:56

────────────────────────────────────────────────
❯
────────────────────────────────────────────────
  ⏵⏵ auto mode on (shift+tab to cycle)

