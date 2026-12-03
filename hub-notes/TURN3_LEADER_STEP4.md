# Turn 3 leader step 4



● HUB-DIRECTIVE T3-S4
  NEXT: agent-a
  ROLE: dev.bugfix
  INSTRUCTION:
  hub-notes/TURN3_WORKER_agent-d_STEP3_REPORT.md
  の Q-1〜Q-3 修正、Q-4 は監査起票のriskをhigh
  上限に。テスト追加。10分以内。コミット禁止。
  NEXT: agent-g
  ROLE: dev.bugfix
  INSTRUCTION:
  hub-notes/TURN3_WORKER_agent-f_STEP3_REPORT.md
  の G-1（EXTERNAL_MARKERS優先、内製除外）、G-2
  、B-1（waited >
  limit）、B-3（RUNNINGでwait_cycles=0）を修正し
  テスト追加。10分以内。コミット禁止。
  NEXT: agent-c
  ROLE: qa.acceptance
  INSTRUCTION: 現状でスクラッチ領域にて社内ツー
  ル依頼とSaaS依頼の2件を start --autonomous
  --runner mock→status→decide
  で通し、会社像の要素別充足度を T2-S6
  と比較判定。編集禁止。
  STATUS: CONTINUE

✻ Baked for 5s · done 1:08

────────────────────────────────────────────────
❯
────────────────────────────────────────────────
  ⏵⏵ auto mode on (shift+tab to cycle)

