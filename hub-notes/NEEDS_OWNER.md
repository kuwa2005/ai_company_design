# Needs owner

## Goal

コンセプトとしては、コンパクトな会社を目指している。 会社という組織には、社長が居て、お付きの秘書がいる。 社長がお願い事をすると、秘書が部長クラスを呼び出し、重役会議を行う。 ミッションを達成するためには、それぞれの部署がそれぞれの専門の仕事をする。 それは営業部であったり、開発部であったり、マーケティング部、品質保証部、法務部といった会社の組織に必要な部署がある。 そして部の中にそれぞれの課があったりする。 それは設計、開発、検証、といった、またそれはそれで専門の人員がそれぞれの専門の職を行っている。 そういうAIカンパニーを作るために何が必要か。今の実装に足りないものは何かを議論し、実装してほしい。

## Turn

4

## Why

社長判断待ち。決定論的に実装可能

  な範囲は完了（398 passed、ruff/mypy OK、permis
  sions/budget無変更）。残りは承認が必要: (1)
  permissions.yamlに部長5種(読取専用)・design_en
  gineer・test_reviewer(E2E)の権限追加可否 (2)
  hourly max_runs 40→60可否 (3) 部門成果物をdocs
  /<部>/へ書込可否。回答まで編集禁止。

## How to resume

After the owner decides, re-run with the same `--notes-dir` and `--resume` (goal is loaded from `run.json` / this file when `--goal` is omitted), for example:

```
herdr-turns --resume --notes-dir /home/ubuntu/workspace/ai_company_design/hub-notes --turns N
```

Optionally provide owner clarification for the next INSTRUCT/FIX (injected once): write `OWNER_REPLY.md` in the notes dir, or pass `--owner-reply "..."` on the resume command (CLI text wins over the file).
