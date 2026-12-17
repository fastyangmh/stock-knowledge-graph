# 未還原價格與公司行為

在兩個已稽核的私有研究版本，按股票核對收盤價與來源。版本 ID 取自各自的研究報告。

```sh
uv run --locked python -m local.research_compare \
  --root local/private/runs --before "$BEFORE_RUN" --after "$AFTER_RUN" \
  --price-review --action-manifest local/private/official-resources/manifest.json
```

`price_review.stocks` 列出兩端的研究版本、事實 ID、收盤價、市場、來源、原件雜湊、觀察時間與價格基準。比較使用收盤欄的實際交易範圍；來源、幣別、範圍或兩端價格定義不同時會列出差異。舊研究若沒有完整事實檔，會列為缺端點。

| 狀態 | 判讀 |
| --- | --- |
| `coverage_unknown` | 有兩端收盤，但可用來源不足以證實整段期間的公司行為。 |
| `incomparable` | 區間內有適用的公司行為、兩端定義不同或交易日期反向。 |
| `same_trade_date` | 兩端指同一交易日，可分別查核各自的觀察版本。 |
| `unavailable` | 缺交易日端點或收盤值。 |

## 上櫃除權息原件

`--action-manifest` 可重複提供已保存的資源清單，至多 32 份。省略時仍可查詢兩端。上櫃股票除權除息計算結果表的收據須含資源 ID、官方來源與資源網址、請求和實收時間、成功狀態、位元組數與 SHA256。每份清單上限 1 MiB，同目錄的原始 CSV `11633.response` 上限 2 MiB。程式在較後版本的截止時間核對可見原件，以「前收盤日 < 生效日 ≤ 後收盤日」篩選同股、同市場的正例。可從回傳列號定位證據。[政府資料開放平臺 11633](https://data.gov.tw/dataset/11633)

| 市場與類型 | 商品、期間與來源 |
| --- | --- |
| TWSE 除權息 | 上市證券按交易日查詢，股利資料自 2003-05-05 起；除息併退還股款減資、分割減資另查。89748 是預告資料，不足以證實生效。[結果表](https://www.twse.com.tw/zh/announcement/ex-right/twt49u.html)、[開放預告表](https://data.gov.tw/dataset/89748) |
| TPEx 除權息 | 11633 列出上櫃有價證券次一營業日參考價。歷史查詢自 2008-01-02 起，早期另表。僅有日期的列無法證明個股狀態，興櫃涵蓋另查。[開放資源](https://data.gov.tw/dataset/11633)、[歷史結果表](https://www.tpex.org.tw/zh-tw/announce/market/ex/cal.html) |
| TWSE 分割、併股 | 上市股票的面額變更表提供恢復買賣日，ETF 分割另表；全期間及換股率需核公告。[面額變更](https://wwwc.twse.com.tw/zh/announcement/change/twtb8u.html) |
| TPEx 分割、併股 | 上櫃股票面額異動按恢復日與換股率核對，完整區間仍未知。[變更面額參考價](https://www.tpex.org.tw/zh-tw/announce/market/change/reference.html) |
| TWSE 減資 | 普通股減資恢復買賣表自 2011-01-01 起。退還股款、彌補虧損及併現增的處理各異。[減資恢復表](https://www.twse.com.tw/zh/announcement/reduction/twtauu.html) |
| TPEx 減資 | 上櫃股票減資恢復表自 2013 年 1 月起，市場生效日須以恢復買賣日核對。[減資參考價](https://www.tpex.org.tw/zh-tw/announce/market/reduction/reference.html) |

兩端沿用研究版本的原始收盤價。工具不推算調整因子或還原價。官網歷史個案依原條款限人工核對；程式讀取的公司行為原件限上述政府開放資源。[TWSE 網站使用條款](https://www.twse.com.tw/zh/terms/use.html)、[TPEx 網站使用條款](https://www.tpex.org.tw/zh-tw/gtsm_disclaimer.html)

## 手動取得上櫃除權息原件

```bash
uv run --locked python -m local.crawl_financial --datasets 11633
```

依[政府目錄](https://data.gov.tw/dataset/11633)指定的櫃買中心 CSV 手動取得，只供私有查核。
查看終端列出的 `report.json`。當 `status` 為 `saved`，將報告所在目錄的
`11633/manifest.json` 作為上方價格比較或[提醒品質](RESEARCH_ALERTS.md)的 `--action-manifest`。
收據和 `11633.response` 保持同一目錄。查詢截止早於收件時間時，該份原件不可見。

`row_dates` 列出相異的除權息日期，可晚於收件日。與日行情同批時，交易日比對只適用於行情。
`identified_event_rows` 統計有可辨識代號及權息標記的列，`date_only_rows` 統計只有日期的列。
兩者相加等於資料列數。僅有日期的檔案可保存，不能證明特定股票有無公司行為。
收據可供核對日期與事件，未核實金額、完整期間或還原因子。

2026-12-17 WSL2 實取六筆，日期涵蓋 12 月 17 及 18 日。重讀原件核對全部列號、代號、
權息標記與日期。收件前一微秒查無此原件，收件時可見。另以一組既有上櫃選例測試，
該股未出現在六筆之中，加入收據後提醒案例不變。連同原件整組還原後，
七個研究版本通過稽核，提醒品質報告與還原前相同。
