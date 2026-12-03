# Turn 3 worker `agent-g` step 4
ROLE: dev.bugfix
MODE: write

(report: TURN3_WORKER_agent-g_STEP4_REPORT.md)
# TURN3 STEP4 REPORT — agent-g（ROLE: dev.bugfix / MODE: write）

## 結果
agent-f の指摘 G-1・G-2・B-1・B-3 を修正し、テストを追加しました。コミットはしていません。

### G-1：社外向けの依頼でも、社内向けの目印があると営業部・マーケティング部が招集されない
- `org.EXTERNAL_MARKERS` を追加しました：社外、他社、外部公開、外部提供、外部に、顧客向け、お客様、取引先、外販、一般向け、一般公開、external。
- 社外向けの目印が1つでもあれば、`is_internal_goal` は False を返します（社外向けを優先）。`is_external_goal()` も追加しました。
- 「内製」を `INTERNAL_MARKERS` から外しました（作り方の話で、利用者が社内という意味ではないため）。
- 「社内報アプリを社外の取引先にも提供」のように、社外向けと判定されても該当するキーワードが無い依頼がありました。そのため、社外向けの目印（他社、社外、取引先、お客様、外部提供、外部公開、一般向け、一般公開）を**営業部の弱いキーワード**にも加えました。社外の利用者に出すものなら、届け方を考える営業部を呼ぶ、という扱いです。
- 「外部の」と「public」は目印に入れていません（「外部のAPIと連携する社内ツール」や「public API」で誤って社外向けと判定されるため）。

### G-2：強いキーワードの誤検知
- 営業部：「売れ」を「売れる」「売れた」に限定しました（「売れ筋」を除く）。「見積」「課金」は弱いキーワードに移しました。
- マーケティング部：「市場」「ブランド」を弱いキーワードに移しました。
- 英字のキーワードは、単語全体が一致したときだけ反応するようにしました（`_keyword_in`。前後が英数字でないことを確認）。`sales` が Salesforce に、`ops` が devops に反応しなくなります。日本語の文字との境界（「webアプリ」など）では従来どおり一致します。

### B-1：待機の上限 N で、配車の機会が N−1 回しかない
- 判定を `waited >= limit` から `waited > limit` に変えました。0 ＝ すぐ打ち切り、N ＝ N 回の配車の機会、になります。
- 既存テスト `test_ready_brief_falls_back_after_max_wait_cycles` の期待値を、新しい意味に合わせました（N=3 なら、READY のまま3回数えて、4回目に打ち切る）。
- docstring と `config/settings.yaml` のコメントも、同じ意味に直しました。

### B-3：リトライで READY に戻った所見の待機回数がリセットされない
- 所見が RUNNING の間は、`constraints.wait_cycles` を削除するようにしました。リトライで READY に戻った所見は、改めて N 回の機会を持ちます。

### 判定例（実行して確認済み）
| 依頼 | 営業・マーケの招集 |
|---|---|
| 社内勤怠システムをSaaS化して他社に提供 | 営業・マーケ（修正前：なし） |
| 内製化のための顧客向けポータル | 営業（修正前：なし） |
| 社内報アプリを社外の取引先にも提供 | 営業（修正前：なし） |
| 社内の売れ筋分析／見積作成／課金データ集計／Salesforce連携／市場データ分析／ブランドガイドライン管理 | なし（修正前：営業またはマーケ） |
| 外部のAPIと連携する社内ツール | なし |
| 顧客向けの勤怠管理Webサービスを作って販売したい | 営業・マーケ（従来どおり） |

## 変更したファイル
| ファイル | 内容 |
|---|---|
| `src/ai_company/org.py` | `EXTERNAL_MARKERS`、`is_external_goal()`、`_keyword_in()`（英字は単語全体で一致）を追加。「内製」を社内向けの目印から削除。営業部とマーケティング部のキーワードの強弱を見直し、社外向けの目印を営業部の弱いキーワードに追加 |
| `src/ai_company/services/head_briefs.py` | `settle_stalled_head_briefs` を `waited > limit` にした。RUNNING のときに `wait_cycles` をリセット。docstring を更新 |
| `config/settings.yaml` | `max_wait_cycles` のコメントを新しい意味（配車の機会の回数、0 ＝ すぐ戻す）に修正 |
| `tests/test_meeting_summon.py` | 13件追加（G-1 の4件と目印の判定、G-2 の6件、英字の単語境界） |
| `tests/test_head_brief_wait.py` | 既存テスト1件の期待値を修正し、2件追加（N=1 で1回の機会がある、RUNNING を経て READY に戻ると数え直す） |

## 検証（workdir、`.venv`）
| 実行 | 結果 |
|---|---|
| `pytest tests/test_meeting_summon.py tests/test_head_brief_wait.py` | 1回目は1件失敗（「社内ツールをお客様向けにも公開したい」で営業部が招集されない。社外向けとは判定されたが、該当する弱いキーワードが無かった）。「お客様」を営業部の弱いキーワードに加えて解消 |
| `pytest -q --ignore=tests/live`（全体） | **332 passed**（134秒） |
| `ruff check src tests` | All checks passed! |
| `mypy src` | Success（46ファイル） |

## 未解決の課題
1. 判定は部分一致のままです。「外部に」は「外部にログを送る社内ツール」で誤って社外向けと判定されます（G-3 と同じ種類の限界）。根本的には `start --internal` / `--external` のような明示的なフラグか、LLM による判定が必要です。
2. B-2（Worker の枠が埋まっていて起動できないサイクルも、待機回数に数えられる）は、指示の範囲外なので手を付けていません。
3. B-1 によって、既定の `max_wait_cycles: 3` の実際の待ち時間が、配車の機会1回分だけ長くなります（2回 → 3回）。設定の意味をコメントどおりにしたためです。
4. 欠席理由を書き分ける判定（`select_attendees` の「社内向けのため」）は、今も単純な部分一致（`k in goal.lower()`）で、英字の単語境界を見ていません。理由の文言が変わるだけで、招集の結果には影響しません。
5. 実際に CLI で手動確認はしていません（pytest のみ）。
