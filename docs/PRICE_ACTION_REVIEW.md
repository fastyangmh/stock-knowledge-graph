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

| 市場與類型 | 覆蓋範圍 |
| --- | --- |
| TPEx 除權息 | 已保存原件中可識別的股票及生效日。僅有日期的列無法證實當日所有個股的狀態。 |
| TWSE 除權息 | 本入口尚無可用來證實區間完整性的版本化來源。 |
| TWSE、TPEx 分割、併股、減資 | 報告逐股列為未知，待有適用來源與有效日期後再驗。 |

兩端沿用研究版本的原始收盤價。工具不推算調整因子或還原價。官網歷史個案依原條款限人工核對；程式讀取的公司行為原件限上述政府開放資源。[TWSE 網站使用條款](https://www.twse.com.tw/zh/terms/use.html)、[TPEx 網站使用條款](https://www.tpex.org.tw/zh-tw/gtsm_disclaimer.html)
