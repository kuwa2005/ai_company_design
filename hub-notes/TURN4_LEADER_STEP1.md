# Turn 4 leader step 1



  Ran 1 shell command

● HUB-DIRECTIVE T4-S1
  NEXT: agent-a
  ROLE: qa.acceptance
  INSTRUCTION: 最終受け入れ。スクラッチで社内ツ
  ール/SaaS依頼を start --autonomous --runner
  mock→status→decide→continue --project
  で通し、会社像要素別に最終判定。社長判断待ち事
  項を明記。編集禁止。
  NEXT: agent-b
  ROLE: sec.audit
  INSTRUCTION: 1d59348
  からの全差分を最終監査（認証情報混入、権限拡大
  有無、permissions.yaml/budget.yaml
  無変更確認、未対応指摘の残り一覧）。編集禁止。
  NEXT: agent-f
  ROLE: docs.write
  INSTRUCTION: 03_SECRETARY_AGENT.md と
  OPERATING_FLOW.md を現行実装（重役会議→Work
  Order→部長所見→decide→再開）に合わせ更新。コー
  ド変更禁止。
  STATUS: CONTINUE

✻ Brewed for 3m 17s · done 1:41

────────────────────────────────────────────────
❯
────────────────────────────────────────────────
  ⏵⏵ auto mode on (shift+tab to cycle)

