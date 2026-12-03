# Turn 2 worker `agent-c` step 4
ROLE: dev.implement
MODE: write

(report: TURN2_WORKER_agent-c_STEP4_REPORT.md)
# TURN2 STEP4 REPORT — agent-c（ROLE: dev.implement / MODE: write）

## 結果
- `ai-company decide <番号> "回答"` を実装しました。社長が会議の確認事項（重役会議のテンプレートと部長所見の open_questions）に回答すると、監査イベント `meeting_question_resolved` が記録されます。解決した確認事項は `status` の「人間の判断が必要」の件数と一覧から外れます。
- コミットはしていません。

## 仕様
- **番号**: 確認事項の全件リスト（会議 → 部長所見を起票順に並べたもの。重複を除き、伏せ字化済み）での1から始まる位置です。**他の確認事項を解決しても番号は変わりません**（解決済みは表示から外すだけで、番号を振り直さない）。
- **status の表示**: `  - 会議の確認事項 #n: …` の形にし、その下に `→ 回答: ai-company decide <番号> "回答"` という案内を出します（未解決が0件なら出しません）。件数は未解決の分だけ数えます。
- **監査イベント**: `event_type=meeting_question_resolved`、`actor=human/human_owner`、`target=project`、`metadata={number, question, answer}` です。`answer` は `redact_text` で伏せ字化し、空白を整え、500字で切ります。
- **解決済みの判定**: 監査イベントの `question` の文字列と一致するかで判定します。追加の DB 列やマイグレーションは不要です。
- **エラー**（どれも CLI では終了コード 2）: 番号が範囲外、解決済み、回答が空、案件が見つからない場合。`--project` を省略すると最新の案件を対象にします（`status` と同じ）。

## 変更したファイル
| ファイル | 内容 |
|---|---|
| `src/ai_company/services/secretary.py` | 既存の集計を `_all_meeting_questions`（全件）に変更。`MEETING_QUESTION_RESOLVED`、`resolved_meeting_questions`、`numbered_meeting_questions`、`resolve_meeting_question` を追加。`meeting_open_questions` は未解決だけを返すようにした（シグネチャはそのまま）。`human_summary` は番号付きで表示し、回答の案内を出す |
| `src/ai_company/cli.py` | `decide` コマンドを追加（`ask` の直前） |
| `tests/test_meeting_followups.py` | 表示が `#n` 付きになったため、既存の1件のアサーションを `  - 会議の確認事項 #{i}: {q}` に更新 |
| `tests/test_meeting_decide.py`（新規） | 5件：監査の記録・status から外れる・番号が変わらない／全件解決すると案内も消える／範囲外・空・解決済みの扱い／回答の伏せ字化／CLI（status の表示、decide の成功、2回目・範囲外・不明な案件は終了コード 2、解決後の status） |

## 検証（workdir、`.venv`）
| 実行 | 結果 |
|---|---|
| `pytest tests/test_meeting_decide.py tests/test_meeting_followups.py` | 11 passed |
| `pytest`（全体） | **257 passed, 3 skipped**（104秒） |
| `ruff check src tests` | All checks passed |
| `mypy src` | Success（45ファイル） |

## 未解決の課題
1. 解決済みかどうかは**確認事項の文字列**で判定しています。会議をやり直すなどして同じ文言の確認事項がもう一度出た場合も、解決済みとして扱われます。また、伏せ字化のルールが変わって文字列が変わると、未解決に戻って見えます。厳密に管理するなら、確認事項に ID を振って保存する必要があります。
2. 番号は全件リストでの位置です。部長所見が後から追加されると末尾に付くので、既存の番号は変わりません。ただし、部長所見の起票順が `created_at`（秒精度）で決まるため、同じ秒に起票された部長所見どうしの並び順が理論上は入れ替わる可能性があります。
3. 回答の内容は、ワーカーへのプロンプトにも計画にも反映されません。今回は記録と表示の除外だけです。回答を後の作業に渡すのは別の課題です。
4. 回答を取り消す（un-decide）手段はありません。
5. 実際の CLI を手で操作しての確認はしていません。CliRunner によるテストだけです。
