# 研究提醒：價量與月營收各自呈現

[文件中心](README.md) · [私有研究流程](PRIVATE_RESEARCH.md) · [驗證紀錄](VERIFICATION-2026-11-16-ALERTS.md)

## 決策與範圍

2026-11-16 使用者選定 C：同時提供價量及月營收提醒，**分開呈現、不合併評分、不產生買賣指令**。第一版為明確規則引擎，不是報酬預測、完整歷史回測或統計顯著性檢定。門檻只是可調整的工程起點，尚未以真實投資績效校準。

`local.research --alerts` 以現有研究ledger的「當時本系統已知」財務資料，以及驗證過原始CSV的同來源報價計算。沒有加此旗標時維持原流程；不下載資料、不下單、不使用券商憑證、不修改公開 `data/` 或安裝排程。

## 第一版規則

| 類別／規則 | 公式與預設觸發條件 | 最低需要 |
| --- | --- | --- |
| 收盤價觀察變動 | `100 × (本筆收盤 / 前筆已觀察收盤 - 1)`，絕對值 ≥ **5%**；保留正負號 | 同來源2筆有效正數收盤 |
| 成交股數相對基準 | 本筆成交股數 / **前20筆觀察**平均成交股數 ≥ **2倍** | 共21筆觀察；本筆不進基準 |
| 月營收年增率 | 來源提供的最新期年增百分比，絕對值 ≥ **30%** | 最新期年增率，單位為percent |
| 月營收月增率 | 來源提供的最新期月增百分比，絕對值 ≥ **20%** | 最新期月增率，單位為percent |
| 年增率較前月變化 | 最新年增率 − 上月年增率，絕對值 ≥ **10個百分點** | 同來源2個連續月份 |
| 年增率連續變化 | **3次**連續月間變化皆 > 0，或皆 < 0 | 同來源4個連續月份的年增率 |

**「年增率持續上升」不等於「營收正成長」。** 例如年增率從 -40%、-30%、-20% 到 -10% 會觸發上升研究提醒，但仍然是負成長。平盤不算同方向連續變化。

目前沒有權威交易日曆連續性驗證，價格是「相鄰已觀察報價」比較；前20筆**不能宣稱為連續20交易日**。任一比較所需相鄰觀察間隔超過預設10個日曆日，會標記不可比較。未還原價格可能受除權息、拆併股或尺度變更影響；本模組不校正公司行為，不把價差當投資總報酬。

## 缺漏、修訂與證據

每條規則都輸出一種狀態：`triggered`（達到門檻）、`not_triggered`（已算但未達門檻）、`insufficient_data`（資料不足）、`not_comparable`（不可比較）。後兩者不是「沒有異常」。

- 價量基準不含目標當天；缺少目標報價不以昨天資料替代。零成交股數可是真值，但歷史平均為零時不輸出無限倍數。零／缺失收盤不計算價格變化。
- 只使用截止時間前可得的修訂；未來觀察與較晚本地登錄的財務資料不進計算。行情歷史沿用既有 `observed_at` 與原始快照稽核；它不是完整的市場公告時間資料庫。
- 每筆行情重新使用 `market_graph.read_prices` 的來源、OHLC、日期、校驗碼與原始CSV驗證。單一讀取有100,000筆修訂上限，依window與最大間隔限制日期範圍；不查API。
- 最新營收期間已存在但該期年增率缺漏，不偷偷改用前一期的百分比。連續月份缺口不插值。
- **只分析來源已提供、單位明確為percent的年增／月增率。** 未核對金額倍率的 `source_reported` 不重算成長率；不混合不同來源的月份。這不保證來源百分比本身一定正確，仍需實際資料抽檢。
- 每條規則保留公式、門檻、資料期別、比較基準、來源URL、觀察／可得時間及適用的原始／正規化快照SHA256。內容ID由輸入證據、設定、版本與截止時間產生，不作數位簽章或授權證明。

## 操作方式

先完成[私有研究流程](PRIVATE_RESEARCH.md)的公司／月營收快照正規化，以及需要的行情累積，再執行：

```bash
uv run --locked python -m local.research \
  --input local/private/normalized-watchlist.json \
  --symbols 2330 2317 \
  --history-db local/private/research-history.db \
  --output-root local/private/research-runs \
  --prices-db local/private/market-prices.db \
  --price-snapshots local/private/market-prices \
  --trade-date YYYY-MM-DD \
  --alerts
```

`YYYY-MM-DD` 是資料實際交易日；代碼只示範參數，不是指數名單或推薦。沒有行情時，可略過全部3個行情參數；月營收繼續評估，價量顯示缺少輸入。研究提醒與 `--analysis none|lexical|semantic` 獨立，不把提醒、股價或營收數字送進文字Embedding。

成功版本會新增私有 `alerts.json`；每檔圖譜的可選 `research_alerts` 欄位只帶該股結果，含兩個獨立類別。原圖SHA256已涵蓋這個欄位，既有檢查與本地預覽可直接使用。`report.json` 記錄提醒檔SHA256、完整設定與各類觸發數；沒有綜合分數。失敗不替換上一個成功版本。

```bash
uv run --locked python -m local.preview \
  --data-dir local/private/research-runs/<成功run-id>/data \
  --port 8765
```

瀏覽器在圖譜下方分別顯示「價量提醒」「月營收提醒」，展開即可看公式與證據。舊圖未計算提醒時顯示「尚未計算」，不猜測狀態；切股失敗或空清單時清除上次提醒，避免錯股顯示。

## 可調設定

在私有JSON檔提供需要修改的欄位，再加 `--alerts-config local/private/alerts-config.json`；未指定的欄位採預設。未知欄位、布林代替數字、NaN、非正門檻與超出限制的window會拒絕執行。

```json
{
  "price_change_pct": 5.0,
  "volume_window": 20,
  "volume_ratio": 2.0,
  "max_observation_gap_days": 10,
  "revenue_yoy_pct": 30.0,
  "revenue_mom_pct": 20.0,
  "revenue_yoy_change_pp": 10.0,
  "revenue_trend_steps": 3
}
```

更改門檻會產生新的研究結果與設定紀錄，不修改舊版本。這些參數應以未來資料驗收與研究評估調整，不能把本次虛構測試當作有效選股門檻。

## 未完成與安全界線

沒有真實績效校準、即時推播、交易訊號、下單、公司行為還原、正式交易日驗證或完整長窗實測。測試只證明指定條件下的工程行為；公開使用權仍按原有審查流程處理，不能因為數值變成提醒就推論可公開。各類提醒的資料期間、來源與不足狀態都應保留，不挑出觸發結果冒稱完整評估。

## 跨版本提醒比較

現在可透過[研究歷史](RESEARCH_HISTORY.md)比較兩個已儲存版本。只有同規則與相關設定、同來源定義、前後皆可評估的結果，才會標示新達或未再達門檻；資料缺漏、首次可評估及股票範圍變更另外標記。新版價量證據增加market／price_unit／price_basis，舊報告未保存時不猜測比較基準。仍不計算報酬或合併評分。

## 私有品質報告與逐規則分母

以含時區的實際截止時間執行。只有 `completed_at` 不晚於截止的保存版本會計入分母。

```bash
uv run --locked python -m local.alert_quality \
  --root local/private/research-runs \
  --as-of 2026-12-14T16:00:00Z \
  --output local/private/alert-quality/report-001.json
```

`alert-quality-2` 只盤點各版已保存的提醒，不用今天的設定重新運算。先稽核整庫與最新指標，最多 50 版、256 MiB。任一版無效就停止。輸出在研究庫以外的私有位置，最多 32 MiB。同內容可重跑，不同內容須用新檔名。研究版本與各原件仍需另外備份。

| 欄位 | 核對方式 |
| --- | --- |
| `inputs` | 以 run ID 查詢 `known_at`、`completed_at`、選取範圍、報告 SHA256 與完整事實或舊圖範圍。標明截止後保存、未計算或已納入。 |
| `rules` | 每條規則的 `saved` 計每次保存，`first_saved` 只計各案例首次。觸發、未觸發合為 `evaluable`，不足、不可比合為 `unavailable`，各自保留零值與 `reasons`。 |
| `definition_groups` | 按規則版本、相關設定、公式、門檻、單位與來源定義分組。保留整組已存行情定義及逐欄交易範圍。數值門檻 30 與 30.0 同組，原設定見 `inputs[run].config`。 |
| `cases[].captures` | 同股、目標期別及定義的保存紀錄。從 `check` 查實際值、基準、所需筆數、證據與原提醒 ID。**缺當期觀察、期別、來源識別、規則設定或必要行情基準時，逐次獨立計數**。因此首次案例數可多於股票數。 |
| `inputs[run].raw_sources` | 行情證據逐筆帶 `raw_sha256`。營收依 `check.evidence[].input_snapshot_sha256` 找同資料集的原始收據。舊版缺收據或沒有百分比證據時需另查該版輸入。 |
| `inputs[run].revision_notices` | 月營收或行情通知的對象、時間、目標與來源定位。依各版當時的截止列出待生效、已取代及已生效的通知。月營收以 `active` 表示該通知已生效，撤回可查 `action=withdraw`。行情撤回生效另標 `withdrawn`。 |

價量讀取共用回溯上限，收盤規則也按 `volume_window` 分組。這個設定會影響報價稀疏時的觀察範圍，不影響月營收。舊版缺設定時，定義內保留 `null`。只留下前月百分比時，無法以此判斷當月來源。若本月有證據且只缺前月，同一定義補入前月後，首次不足仍保留。

`target_source_index` 指向目標期的來源。目標期缺觀察或來源識別時為 `null`，這些不足案例與來源已知的當期案例分組統計。跨定義視窗以 `source_by_period` 記錄各期對應的 `sources` 陣列索引，從 0 起算。這些視窗按實際期別與來源組合分開，避免混淆前期與當期的來源。

行情至少須有市場，收盤變動另須保存價格單位與基準。空字串、`unknown` 與 `unspecified` 都視為缺漏。明示的 `source_reported` 仍按原始尺度列組並保留未知警告，不代表尺度已核實。

在同一案例內，依保存順序比對前一次的數值、觀察集合、計算結果和佐證。依序標記 `value_revised`、`observation_set_changed`、`evaluation_changed` 或 `provenance_changed`。首次為 `first_saved`，證據相同為 `repeat`。同一時刻相異的計算結果會中止報告。數值變動本身不能證明有正式修訂。

選用 `--calendar PATH` 讀取[市場日曆](CALENDAR_COVERAGE.md)，最多 32 MiB。可重複指定 `--action-manifest PATH` 讀取最多 32 份[上櫃 11633 收據](PRICE_ACTION_REVIEW.md)。只將各版 `known_at` 前可見的證據帶入該次 `price_context`。在最早至最晚觀察日內列開市卻無觀察的日期、日曆衝突、未知日數。同一版本內任一股票的同市場行情都可反證休市，`conflicting_observations` 列出一筆當版完整事實或舊版提醒證據。個股開市缺口只查該股視窗。若需跨版本核查，請使用市場日曆報告。若觀察日期完整而市場缺漏、混用或尚無日曆，整段日數列為未知。缺日期無法界定完整區間時只保留警告。實際逐日查詢日曆累計上限為 50,000 日與 1,000,000 次逐日查表。上櫃除權息只列首日後至末日含當日的正例與原始列號，分割、減資及整段涵蓋仍未知。

未還原除權息、漏日或晚到修訂都可能改變數學觸發。旁證不改寫原提醒。當前樣本無獨立誤報標籤，無法據此判斷投資成效。見[逐條實測與缺口](../.scratch/m4-research-quality/issues/03-alert-samples.md)。

## 兩日行情與公司行為補驗

[兩日實測](../.scratch/m4-research-quality/issues/03-alert-samples.md)沿用前次選股與 11 月營收。
以原庫關閉後的私有副本執行，每市場獨立。保留原件、收據、資料庫、研究版本和早截止。

1. 以[兩市行情](MARKET_PRICES.md)的 `local.market_prices --input` 匯入新交易日，
   指定原市場、代號、`--expected-date`、行情庫副本與原件目錄副本。
2. 以相同財務輸入和研究歷史執行兩次 `local.research`，採新交易日、
   `--alerts --max-information-nodes 0`。各次完成後用 `local.bundle_audit` 檢查歷史。
3. 先後以原庫最後完成時間與新截止執行 `local.alert_quality` 和 `local.event_study`。
   提醒品質另指定 `--calendar` 與 `--action-manifest`。兩日開市證據依
   [上市 11672](https://data.gov.tw/dataset/11672) 與[上櫃 11370](https://data.gov.tw/dataset/11370)
   當日成交欄核對。[上櫃 11633](PRICE_ACTION_REVIEW.md) 只取前收盤日後至當日的正例。
   各原件按實際取得和保存時間使用，不能回填到較早版本。
4. 以 `local.portable_backup` 整組備份、驗證及還原。將日曆與其相對路徑原件、
   除權息收據和兩日行情原件列入備份。從還原目錄以相同截止再產生兩份報告比對。

## 日曆補登前後核對

`local.alert_quality` 依每個版本的 `known_at` 判讀當時可見的日曆。
[交易日完整性報告](CALENDAR_COVERAGE.md) 則依這次分析指定的 `--as-of` 核對事件後交易日。
兩者的截止時間可能不同。[三日樣本](../.scratch/m4-research-quality/issues/03-alert-samples.md)
使用 2026 年 12 月 14 至 16 日兩市行情，第三日的開市證據晚於研究版本。

1. 還原各市場的研究版本及原件。核對政府資料集 11672 的當日成交欄位，
   以及 11370 中兩個指定代號同日的成交股數、金額及筆數均為正。
   日曆索引沿用前兩日證據，另建第三日條目，記錄實際取得及保存時間。
2. 以第三日行情最後一版完成時刻、日曆保存後的實際時刻各跑一次提醒品質，帶入相同索引及除權息收據。
   兩次的 `rules`、`cases` 相同。第三日收盤視窗的日曆顯示一日開市、一日未知，
   量比視窗顯示兩日開市、一日未知。另組除權息生效日正好是收盤比較起日，
   不在該規則的左開右閉區間內。量比從前一日再往前取一筆，故保留該次警告。
3. 以相同兩個截止執行 `local.calendar_coverage --event-id`，區間含三日。
   12 月 15 日首存的 17 個事件，後續報價序號均為 1，版本、事實 ID、收盤與成交股數不變。
   早截止的首個交易日目標為 `unknown_calendar`。晚截止確認 16 日是區間第 3 個開市日，
   也是事件後第 1 個開市日。這項核對不會改寫先前提醒或延長事件樣本。
