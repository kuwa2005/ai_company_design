# Turn 2 leader step 6



● HUB-DIRECTIVE T2-S6
  NEXT: agent-f
  ROLE: dev.implement
  INSTRUCTION:
  hub-notes/TURN2_WORKER_agent-e_STEP5_REPORT.md
  の増分(1)「decide回答を後続プロンプト/計画へ
  反映」のみ実装（permissions.yaml は変更禁止）
  。テスト追加。10分以内。コミット禁止。
  NEXT: agent-g
  ROLE: qa.acceptance
  INSTRUCTION: 現状でスクラッチ領域にて
  org/meeting/start --autonomous --runner
  mock/status/decide
  を実行し、会社像の要素別充足度を再判定（前回
  T2-S1 比較）。編集禁止。
  NEXT: agent-b
  ROLE: docs.review
  INSTRUCTION:
  README/概要/使用説明書/なにができる/03/07
  が現行CLI（decide, 予算待ち, head_llm, task
  list --dept）と一致するか確認し差分を報告。編
  集禁止。
  STATUS: CONTINUE

✻ Churned for 6s · done 0:37

────────────────────────────────────────────────
❯
────────────────────────────────────────────────
  ⏵⏵ auto mode on (shift+tab to cycle)

