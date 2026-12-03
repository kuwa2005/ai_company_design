# Turn 1 worker `agent-f` step 3
ROLE: dev.bugfix
MODE: write

(report: TURN1_WORKER_agent-f_STEP3_REPORT.md)
# TURN1 / STEP3 レポート — agent-f（ROLE: dev.bugfix）

## 結果
中国語の「合规」を、リポジトリ全体（`.git` / `.venv` / `hub-notes` を除く）で「コンプライアンス」に置き換えました。
置き換えたのは表示用の文字列だけです。id とキー（`compliance_audit`、`compliance_auditor`、`phase_key == "compliance"` など）は変えていません。
置き換え後に grep したところ、「合规」は 0 件でした。

置き換えのルール:
- 「法務合规」は「法務・コンプライアンス」にしました（中黒を入れて、他の箇所と表記をそろえています）
- それ以外の「合规」は「コンプライアンス」にしました
- 読みやすさのための微調整が2か所あります:
  - タイトルは「法務・コンプライアンス ミニレビュー」としました（半角スペースを入れています）
  - プロンプトの見出しは「（法務・コンプライアンス ミニ）」としました

## 変更したファイル
| ファイル | 行 | 変更後 |
|---|---|---|
| `src/ai_company/roles.py` | 187 | `title_ja="法務・コンプライアンス（ミニ）"` |
| `src/ai_company/roles.py` | 190 | `handles="…最小コンプライアンス点検"` |
| `src/ai_company/roles.py` | 306 | `… → 法務・コンプライアンス → …` |
| `src/ai_company/ui_ja.py` | 32 | `"compliance_audit": "法務・コンプライアンス"` |
| `src/ai_company/ui_ja.py` | 48 | `"compliance_auditor": "法務・コンプライアンス"` |
| `src/ai_company/services/closure_loops.py` | 192, 194, 198 | タイトル、objective、acceptance の文言 |
| `prompts/compliance_auditor.md` | 1, 3 | 見出しと本文 |
| `02_SYSTEM_ARCHITECTURE.md` | 73 | 図のラベル（行末の文字列だけなので、図の縦線の位置はずれません） |
| `なにができる.md` | 60 | 説明文 |
| `課題一覧20260924.md` | 70 | 説明文 |

## 検証
- `.venv/bin/pytest -q --ignore=tests/live`：**123 passed**（失敗 0）
- `.venv/bin/ruff check src tests`：All checks passed!
- `grep -rn 合规`（`.git` / `.venv` / `hub-notes` を除く）：0 件
- コミットはしていません。

## 残っている課題・注意点
1. `closure_loops.py` が作るタスクのタイトルが「法務・合规ミニレビュー #n」から「法務・コンプライアンス ミニレビュー #n」に変わります。このタイトルで照合しているコードは grep では見つかりませんでした。ただし、既存の DB に残っている旧タイトルの行は書き換えていません。表示上、新旧のタイトルが混ざる可能性があります。
2. `課題一覧20260924.md` は日付の入った記録文書ですが、表示文字列として同じように置き換えました。原文のまま残したい場合は、この1行だけ元に戻してください。
3. `hub-notes/` の中の4ファイルには「合规」が残っています（agent-b のレポート、リーダーへの指示書、wave メモ）。過去の指示や報告の記録なので、書き換えていません。
4. 実 Cursor ランナーでの確認と、手動の E2E は実施していません。
