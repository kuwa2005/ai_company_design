# 17. 動的組織（依頼ごとに部・課・担当者を立ち上げる）

2026-12-04 社長方針: 「目標は会社組織そのものを AI で作ること」。
社長の指示が秘書に渡り、必要な部・課・担当者が立ち上がり、それぞれの役割によって
ワークフローが回る。

## 1. 社長判断（2026-12-04）

| 論点 | 決定 |
|---|---|
| 常設の部 | **秘書室**（社長窓口・計画・進行）と **品質保証部**（独立検証・判定）だけ。品質保証部の課の構成は依頼ごとに変えてよい |
| それ以外の部・課・担当者 | 依頼ごとに秘書（組織設計 Worker）が設計し、秘書側の検証を通ったものを立ち上げる |
| 新しい役割の権限 | 秘書の権限で作ってよい（社長承認不要）。ただし社長が設定ファイルで管理する**権限の上限**の中だけ |
| 組織の寿命 | 案件ごとに解散する。構成と結果は記録し、次の依頼で秘書が参考にする |
| 実行前の確認 | 自動で開始し、議事録で報告する。よほどのことがない限り秘書が代行して承認する |

## 2. なぜ品質保証部を常設にするか

組織設計を AI（秘書）に任せると、検証役の置き方も AI が決めることになる。
早く終わらせたいときに検証を軽くしたり、作る人と同じ系列に検証役を置いたりすると、
「自分で作って自分で合格」になる。独立検証ゲート（自己申告で DONE にしない）を、
秘書が毎回設計する組織の**外側**に固定しておくため、品質保証部は常設にする。

## 3. 流れ

```text
社長: ai-company start "<依頼>"
  → 秘書: 案件を作り、組織設計タスク（kind=org_design, 読み取り専用）を 1 件起票
  → Queue → Scheduler（policy・lease）→ Cost Governor → 組織設計 Worker（秘書室／企画課）
  → JSON（OrgPlan: 成果物の種類・部・課・役割・ワークフロー）
  → 秘書側の厳格検証（validate_org_plan）
      ├ 合格 → 組織を案件に登録（DB）→ 議事録 → ワークフローのタスクを起票
      └ 不合格・解析不能・リトライ上限・停止 → 従来の固定テンプレート（重役会議）で起票
  → 各担当 Worker が作業 → 品質保証部の独立検証・判定 → 自問ループ → リリース候補
  → 案件完了で組織を解散し、構成と結果を記録（org_history）
```

秘書・会議は LLM を呼ばず Worker も起動しない（従来の不変条件のまま）。
組織設計も Scheduler 経由の短命 Worker が行う。

## 4. OrgPlan（組織設計 Worker の出力）

```json
{
  "status": "completed",
  "deliverable_type": "document",
  "summary": "全5回の研修資料を作るため、研修企画部と教材制作部を立ち上げる",
  "departments": [
    {
      "id": "training",
      "name_ja": "研修企画部",
      "mission": "研修全体の構成と各回の到達目標を決める",
      "head": {"id": "training_director", "title_ja": "研修企画部長"},
      "sections": [
        {
          "id": "curriculum",
          "name_ja": "カリキュラム課",
          "handles": "全5回の構成・到達目標・前提知識の整理",
          "roles": [
            {
              "id": "curriculum_designer",
              "title_ja": "カリキュラム設計担当",
              "handles": "各回のテーマ・到達目標・演習の設計",
              "instructions": "受講者は Claude で AI 秘書を作れる中級者。…",
              "permissions": ["code.read", "code.edit", "code.commit"]
            }
          ]
        }
      ]
    }
  ],
  "qa_sections": [
    {"id": "learner_view", "name_ja": "受講者目線検証課", "handles": "受講者目線の分かりやすさ", "focus": "中級者が独力で演習を終えられるか"}
  ],
  "workflow": [
    {
      "key": "outline",
      "title": "全5回の構成案",
      "role": "curriculum_designer",
      "objective": "…",
      "acceptance_criteria": "docs/training/outline.md に各回の目標・内容・演習がある",
      "deliverables": ["docs/training/outline.md"],
      "depends_on": [],
      "risk_level": "low"
    }
  ],
  "closure_checks": ["still_needed", "product_fit", "usability", "quality"],
  "open_questions": [{"question": "受講者数と1回の時間は？", "decider": "president"}],
  "confidence": 0.8
}
```

## 5. 秘書側の検証（validate_org_plan）

LLM の出力は信用しない。次をすべて満たしたときだけ採用する。

- **識別子**: 英小文字・数字・`_` のみ、長さ上限あり。常設の部（`secretariat`・`quality_assurance`）や
  既存の固定役割と同じ id は使えない（なりすまし防止）。案件内で一意。
- **件数の上限**: 部・課・役割・ワークフローのタスク数（`org_design.limits`）。
- **報告経路**: 担当 → 部長 → 社長。各役割は必ずどこかの課に属し、各部には部長がいる。
- **権限**: 各役割の権限は `config/settings.yaml` の `org_design.permission_ceiling` の部分集合。
  上限外（外部送信・公開・本番反映・課金・認証情報・安全機能の無効化 など）が 1 つでもあれば、その役割は不採用。
- **独立検証**: ワークフローの各作業タスクは常設の品質保証部が検証・判定する（作業役は検証役を兼ねられない）。
  品質保証部の課は追加できるが、検証の要否を外すことはできない。
- **ワークフロー**: 依存は案件内の key だけ、循環なし、各タスクの役割は計画内に存在する。
- **成果物**: パスは案件の作業フォルダ内の相対パスのみ（`..`・絶対パス禁止）。
- **文章**: 名前・説明・指示文は伏せ字化（redact）して 1 行化・長さ上限。指示文は固定の共通指示の
  **後ろ**に「役割の補足」として入るだけで、出力形式・完了条件・禁止事項を上書きできない。

不採用が致命的（部長なし・作業タスクなし・解析不能など）なら案件全体を固定テンプレートへ戻す。
役割単位の不採用（権限の上限外など）は、その役割とそれに依存するタスクだけを落として議事録に理由を残す。
全部落ちたら固定テンプレートへ戻す。

## 6. 権限の上限（config/settings.yaml の org_design・社長が管理）

```yaml
org_design:
  permission_ceiling:   # 秘書が新しい役割に与えてよい権限
    - code.read
    - code.edit
    - code.commit
    - test.execute
    - shell.safe
    - validation.read
    - project.report
```

ここに無い権限は、秘書が作る役割には付かない。上限の変更は社長が設定ファイルで行う。
権限は実行のたびに「保存した権限 ∩ いまの上限」で判定するので、上限を狭めると既存の役割にもすぐ効く。
部長（動的）は読み取り専用（code.read・validation.read・project.report）で、部下の失敗時の再計画だけを行う。

## 7. 保存（DB）

- `org_units`: 案件ごとの部・課（project_id, unit_id, kind=department|section, parent, name_ja, mission/handles, head_role, dissolved_at）
- `org_roles`: 案件ごとの役割（project_id, role_id, title_ja, unit, reports_to, handles, instructions, permissions(JSON)）
- 役割の参照（権限・指示文・日本語名・上申先）は、固定のカタログ → 案件の動的組織の順で引く。
- 案件完了で `dissolved_at` を入れ、`org_history` に構成と結果（タスク数・PASS 数・差し戻し数）を記録する。
  次の組織設計 Worker には直近の記録を参考として渡す。

## 8. 模擬実行（mock）

mock の組織設計は「固定テンプレートと同じ」を返す（= フォールバックと同じ結果）。
mock での動作は従来どおりで、既存のテストはそのまま通る。

## 9. 段階

| 段階 | 内容 |
|---|---|
| A（0.2.0 で実装） | org_design タスク・OrgPlan・秘書検証・DB 保存・権限の上限・動的役割の参照（権限／指示文／名前／上申）・ワークフロー起票・フォールバック・解散と記録・成果物の種類に応じた受け入れ条件 |
| B（0.3.1〜0.3.3 で実装） | 自問ループを案件の組織に合わせる（`closure_checks` = 完了の定義。資料案件は成果物を基準に点検し、残件は案件の担当へ）。品質保証部の課の可変化（`qa_sections`） |
| C（一部 0.3.5 で実装） | 実績記録からの組織設計の改善（解散時に教訓を記録し、似た依頼の組織設計に渡す）。未実装: Web UI での組織図表示 |

## 10. 実装メモ（段階 A）

| 部品 | 場所 |
|---|---|
| 組織設計タスク・検証・適用・フォールバック | `src/ai_company/services/org_design.py` |
| 保存・解散・記録・組織図 | `src/ai_company/services/dynamic_org.py`（`org_units` / `org_roles` / `org_history`） |
| セッション無しの参照（名前・上申先・部/課・権限・指示文） | `src/ai_company/dynamic_registry.py`（セッションを開くたびに DB から更新） |
| 出力の解析 | `result_parser.parse_org_design_result` |
| 指示文 | `prompts/org_designer.md`（組織設計）、`prompts/dynamic_role.md`（立ち上げた担当の共通ルール）、`prompts/document_reviewer.md`（資料レビュー） |
| 資料の検証 | `deliverable_type` が document / research の作業は品質保証部の資料レビュー（`document`）、mixed はコードの検証に資料レビューを追加 |
| 差し戻し | 判定で REJECT された作業の修正は、同じ動的な担当が行う（成果物の条件も引き継ぐ） |
| 表示 | `ai-company org --project <案件ID>`、議事録 `projects/<案件>/minutes/<案件ID>_org_design.md`、リリース候補の「組織」節 |

### 完了の定義（closure_checks・0.3.1〜）

- 組織設計は、作業が終わった後に出荷前に回す点検の観点を選ぶ（`still_needed` / `product_fit` / `usability` / `quality` など
  `closure_loops` の段階名。`completeness` は `still_needed` の別名）。
- `still_needed`（残件は本当に無いか）と `quality`（品質保証部）は外せない。秘書が必ず加える。不明な観点は見送り（議事録に残す）。
- 指定なしなら従来どおり全観点。順番は会社の固定順（組織設計は順番を変えられない）。設定の `closure_loops.skip_phases` は引き続き効く。
- 点検の指示には、組織設計の要約・予定の成果物・成果物の種類が添えられる。資料・調査の案件ではソフトウェア前提の観点を読み替える。
- 点検で見つかった残件は、案件の担当（部長以外・解散前・同じ案件）に割り当てる。それ以外の指名は、その案件で最も多くの作業を持つ担当へ。
  残件にも成果物の種類を引き継ぐので、資料案件の残件は資料レビューで検証される。
- 議事録に「完了の定義（出荷前の点検）」の節が入る。

### 品質保証部の課（qa_sections・0.3.3〜）

- 組織設計は、常設の品質保証部に**その案件に固有の観点で検証する課**を 2 課まで足せる（例: 研修資料なら「受講者目線検証課」）。
- 組織設計が書けるのは課の名前・担当範囲・検証の観点（`focus`）だけ。次は会社（秘書）が決める:
  - 課に置く検証担当（`<課id>_checker__<tag>`、1 課 1 人）。報告先は品質保証部長（`qa_director`）で、案件の部長ではない
  - 権限は固定の検証役（`document_reviewer`）のプロファイル（`config/permissions.yaml`、社長が管理）。組織設計が書いた権限は使わない
  - 指示文は固定の共通指示（`prompts/qa_section_reviewer.md`、読み取り専用・合否の基準）の**後ろ**にデータとして入るだけ
- 案件の作業タスクはすべて、通常の検証（資料レビュー・テストなど）に**加えて**、課ごとの独立検証（`qa_focus_<n>`）を受ける。判定課はその結果も合わせて判定する。
- 固定の課・部・役割と同じ id は使えない。案件が終われば、他の組織と一緒に解散して権限が無くなる。
- `ai-company org --project` の組織図と、組織設計の議事録に表示される。

### 実績から学ぶ（0.3.5〜）

- 解散時の記録（`org_history.outcome`）に、役割ごとの作業数・差し戻し回数、完了前の点検で見つかった残件（観点ごと）、
  Worker 起動回数、品質保証部に足した課、完了の定義を残す。
- そこから**決まった規則で**教訓を書く（LLM の文章ではない）。例:「『教材作成担当』の作業は差し戻しが 2 回。作業を小さく分けるか、指示と合格条件を具体的にする」
  「完了前の点検『使い勝手』で残件が 3 件。同種の依頼では最初のワークフローに含める」。差し戻しも残件も無ければ「この構成が参考になる」。
- 次の組織設計には、依頼文が似ている順（文字の 2-gram の一致度。同点は新しい順）に `org_design.history_hints` 件（既定 3）を、
  構成・結果・教訓つきのデータとして渡す（伏せ字化・1 行化）。
- 社長は `ai-company org --history`、または秘書との対話の「過去の組織と教訓を見る」で一覧できる。

未対応（段階 B 以降）: 
解散後に社長の回答で案件が再開したときの動的な役割の扱い（解散済みの役割は権限なしになる）。
