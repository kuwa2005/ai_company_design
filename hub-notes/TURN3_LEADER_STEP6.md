# Turn 3 leader step 6

  はプロンプトの生成まで）。
  4. コミットはしていません。
  --- end ---
  Choose who acts next and what role they play
  from the evidence. Do not commit unless
  asked.

● HUB-DIRECTIVE T3-S6
  NEXT: agent-d
  ROLE: dev.bugfix
  INSTRUCTION:
  hub-notes/TURN3_WORKER_agent-f_STEP5_REPORT.md
  の S-1（_parent_context と自タスクの
  Objective/Acceptance
  を行ごと引用＋DATA明記）、S-2、S-3、S-4
  を修正し PoC
  を回帰テスト化。10分以内。コミット禁止。
  NEXT: agent-e
  ROLE: qa.review
  INSTRUCTION: agent-b T3-S5
  差分（autonomous._complete_finished_projects、
  decisions._reopen_if_done、infer_runner、mock
  runner_kind）をレビューし重要度付き報告。編集
  禁止。
  STATUS: CONTINUE

✻ Churned for 3s · done 1:22

────────────────────────────────────────────────
❯
────────────────────────────────────────────────
  ⏵⏵ auto mode on (shift+tab to cycle)

