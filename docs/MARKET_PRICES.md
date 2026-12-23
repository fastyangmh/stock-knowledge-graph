# 不依賴指數名單的官方盤後行情

[文件中心](README.md) · [資料管線](DATA_PIPELINE.md) · [本次驗證](VERIFICATION-2026-11-16-MARKET.md)

## 決策更新（2026-11-16）

使用者選擇：名單來源若仍有缺口就先略過，先做可以做的。**TW50＋009816仍是既定研究範圍，但名單確認不再是整個開發工作的前置閘門；現在不要求使用者先寄信。** 沒有名單時，不宣稱任何股票為指數成分股或ETF持股；仍可獨立處理公開行情與其他已核對的官方資料。

### 名單並非只有寄信一條途徑

- [LSEG／FTSE Russell 臺灣指數系列](https://www.lseg.com/en/ftse-russell/indices/twse-taiwan) 在 Constituents 區列有「FTSE TWSE 50」及[官方下載入口](https://research.ftserussell.com/analytics/factsheets/Home/DownloadConstituentsWeights/?indexdetails=TW50)。
- [公開成分股表說明](https://www.lseg.com/en/ftse-russell/index-resources/constituent-weights) 表示通常於最近定審後兩個月內發布。因此「能下載」不能直接推論為每天更新的完整歷史名單。本次確認入口，未取得／解析其二進位表格內容，未核定再散布使用範圍。
- [元大0050官方持股揭露](https://www.yuantaetfs.com/product/detail/0050/ratio) 可查ETF持股，**不把它冒稱為正式TW50歷史名單，也不自動替換原先009816研究池**。
- [data.gov.tw 11670](https://data.gov.tw/dataset/11670) 是指數值與報酬指數，不是成分股名單；首頁 https://data.gov.tw/en 本身只是資料目錄。

名單及公開使用範圍列為獨立待辦，保留原有雙來源程式，不啟用爬取或自動公開名單。

## 本輪可用入口

`local.market_prices` 是**私有盤後價格儲存模組**，不需要TW50／009816名單、券商帳號、API Token或Embedding模型。使用者明確選定股票代碼，僅在相對應市場資料集中取得所選股票。

| 市場 | 政府資料集 | 固定來源（由資料集頁連結取得） |
| --- | --- | --- |
| 上市 TWSE | [11549 個股日成交資訊](https://data.gov.tw/dataset/11549) | `https://www.twse.com.tw/exchangeReport/STOCK_DAY_ALL?response=open_data` |
| 上櫃 TPEx | [11371 上櫃股票收盤行情](https://data.gov.tw/dataset/11371) | `https://www.tpex.org.tw/web/stock/aftertrading/otc_quotes_no1430/stk_wn1430_result.php?l=zh-tw&o=data&se=EW` |

兩份資料集頁標示每日更新、免費及政府資料開放授權條款第1版。依[條款](https://data.gov.tw/license)符合條件使用無須逐次書面授權，但須履行顯名義務。此核對只針對這兩份開放資料，不擴及其他付費行情、網站頁面或指數名單。

2026-12-14 WSL2 已各取得一份完整 CSV 並私有重播，見[行情修訂驗收](../.scratch/m2-market-revisions/issues/01-market-notices.md)。若來源重新導向、403、欄位異動，程式會停止，不繞過限制或以示範資料替補。不能只因測試通過就宣布端點可用。

## 操作（手動，僅私有輸出）

在專案根目錄使用已鎖定的環境。下面的 `YYYY-MM-DD` 須換成來源資料實際交易日；股票代碼只是明確選取的例子，不代表任何指數或投資建議。

```bash
uv run --locked python -m local.market_prices \
  --market twse --symbols 2330 2317 \
  --expected-date YYYY-MM-DD
```

`--market tpex` 選擇上櫃來源。程式只接受明確的四碼代碼，不根據代碼格式聲稱普通股類別或指數歸屬。交易市場需由呼叫者選定，不把上市與上櫃的同代碼紀錄互相覆蓋。

已有來源CSV時可完全離線匯入：

```bash
uv run --locked python -m local.market_prices \
  --market twse --symbols 2330 2317 \
  --expected-date YYYY-MM-DD \
  --input local/private/source-prices.csv
```

離線檔案會標記 `local_file_unverified`：欄位／數值校驗不證明檔案真為官方資料。HTTP取得標記 `https_download`；同樣不把擷取時間當作原始公開時間。

**日期不是查歷史參數：** `--expected-date` 用來核對回應日期，不會傳給端點要求歷史下載，也不會改寫資料日期。過期、混合日期或選定股票不完整會停止。程式未整合交易日行事曆，請勿以「週一到週五」推測來源日期。

## 保存內容與限制

- 預設資料庫：`local/private/market-prices.db`；獨立於圖譜資料庫。
- 私有輸出：`local/private/market-prices/<source_id>/<SHA256>.csv` 及 `latest-twse.json`／`latest-tpex.json`。
- SQLite表 `market_price_observations` 保存來源、市場、代碼、交易日、觀察時間、原始校驗碼、正規化行情JSON、來源條款和取得方式。主鍵為 `(source_id, symbol, trade_date, observed_at)`。
- `market_prices_latest` view 按**每來源／股票／交易日**選最新觀察，而非最後插入順序；舊觀察與更正值都不覆寫。同一時間的矛盾資料會拒絕，不默默決定哪個正確。
- 原始CSV不可變；只對完整成功批次更新結果報告。檔案與SQLite不是跨系統原子交易，失敗時可能留下未被報告引用的原始快照；不自動清除稽核證據。
- 開高低收／成交金額以十進位文字保存，避免binary float誤差；成交股數和筆數為非負整數。缺少價格保留null，不補0；缺少成交股數／成交金額／筆數則停止。
- 成交股數依來源欄位採「股」，不自行轉成張。價格及成交金額的幣別／倍率尚未完成實際來源核對，保留 `source_reported`；不擅自標註新台幣元。
- 這是來源原始未還原行情，不提供除權息還原、報酬計算或績效聲明。
- 不將每日價格轉成文本Embedding／新聞節點，不增加圖譜節點，不提交任何公開 `data/`。既有前端不會自動顯示這些行情；後續再做價格查詢與圖譜整合。

## 後續驗證

補齊行情單位與交易範圍的獨立核查；再擴充官方財務指標與原始公告抽檢。雙來源歷史名單、對外展示、付費服務或簽約各自評估，不阻塞與名單無關的模組。仍維持手動執行，不啟用排程或發布。

## 行情七欄的獨立抽檢

行情單位佐證不得指向[新聞索引](NEWS_INDEX.md#單位佐證)。拒絕匯入會保留既有行情與成功收據，CLI 仍記錄失敗報告。

以同市場、交易日及股票的獨立參考，核對開、高、低、收、成交股數、成交金額與成交筆數。以下使用合成代碼和日期，輸入檔須置於本機私有目錄。

```sh
uv run --locked python -m local.market_review \
  --db local/private/prices.db --snapshots local/private/prices \
  --market twse --symbols 1000 1001 --trade-date 2020-01-02 \
  --known-at 2020-01-03T00:00:00Z --reference local/private/worksheet/reference.json \
  --output local/private/review/report.json
```

參考檔使用 `market-reference-1.0`。每筆 `records` 記錄市場、日期、股號、七欄原值、尺度與交易範圍，並以 `evidence_id` 和 `locator` 指向來源及欄位。每筆 `evidence` 附唯一 `id`、同目錄的原件檔名 `path`、`sha256`、HTTPS `url` 及 `retrieved_at`。使用者須確認兩側資料的上游產製與交易範圍。CLI 會驗證原件雜湊，並辨識重複使用的原件及來源網址。
同股日的已知通知鏈也列入抽檢，包含通知原件及網址、目標和替代 CSV 的雜湊。
一般行情或通知與獨立參考是否來自同一上游，仍須人工確認。

`market_prices --unit-review <私有檔案>` 接受 `market-unit-review-1.0`，以 `source_id`、原 CSV 的 `raw_sha256`、`trade_date` 和 `symbols` 指定適用範圍。`evidence` 列出 HTTPS 網址、雜湊、取得時間及定位。審閱者須明列 `price_unit`、`price_currency`、`volume_unit`、`turnover_unit`、`turnover_currency`、`trades_unit`、`price_basis`、`trading_scope`。經審閱的版本保留原始精度與未還原價格。在獨立行情庫重建新版即可比對舊觀察。

報告記錄兩側定義、來源與差額。`--absolute-tolerance` 預設為零，對此次七欄共同生效。所有必要欄位相符或落在允許誤差內時退出 0。缺件、自我比對、來源定義不明或有未解差異時，結果為 `needs_review` 並退出 2。


若七欄的來源分屬不同表格，可在參考列的 `field_evidence` 逐欄指定 `evidence_id` 與 `locator`。列級定位供其餘欄位共用。僅提供逐欄定位時，缺少定位的欄會列為 `missing_reference`。原件和參考都可用 `field_scopes` 逐欄覆寫該列的 `trading_scope`，例如成交股數的交易範圍可與開收盤價分開。重播依照當時觀察時間驗證幣別與範圍證據的可見性。

幣別識別值取自 ISO 4217 維護機構 SIX 的現行與歷史清單，排除測試及無幣別代碼。每筆實際幣別仍須有當時的來源證據。[現行清單](https://www.six-group.com/dam/download/financial-information/data-center/iso-currrency/lists/list-one.xml)、[歷史清單](https://www.six-group.com/dam/download/financial-information/data-center/iso-currrency/lists/list-three.xml)


## 行情來源明示更正、撤回與重發

只接受人工核回的交易所通知。先核對來源、交易日、股票、交易範圍、原件、處置和生效時間。
每次處理單股單日整筆。程式只比對交易所主機、定位、檔案及版本，無法驗證通知真偽或文字含義。
不得以新聞索引、一般檔缺列、數值差異或發行人更正充當交易所行情通知。
資料使用範圍須另就通知原件確認。此功能不連線取得通知。通知證據網址沿用抽檢的 4096 字元上限。
通知登錄時若驗證發生 ValueError，CLI 在私有輸出目錄保存階段為
`notice_validation` 的 `retrieval-failure-*.json`，不附原件或通知文字。
這包括替代檔的 `replacement_unit_review.trading_scope` 填成陣列或物件，以及通知輸入的
JSON 巢狀層次超過解碼器上限。交易範圍須為既有的單一字串，逐欄差異填在 `field_scopes`。
修正輸入後可重送，另用 `--known-at` 查驗採用版本。參數錯誤、鎖定及檔案系統錯誤另查終端輸出。

先在私有副本查詢已保存的股票。以下使用合成代號，請依原件替換代號及日期。
使用自訂庫時，兩個命令都要指定同一組 `--db` 及 `--output`。

```bash
uv run --locked python -m local.market_prices --market twse --symbols 1000 \
  --expected-date 2020-01-02 --known-at 2020-01-03T08:00:00Z

uv run --locked python -m local.market_prices --market twse --symbols 1000 \
  --expected-date 2020-01-02 --notice local/private/notice.json \
  --notice-evidence local/private/notice.pdf --input local/private/replacement.csv
```

用查詢傳回的 `observations` 和 `notices` 準備 UTF-8 私有 JSON。成功登錄傳回通知的
`notice_sha256` 與首次本機 `recorded_at`。雜湊均為小寫 SHA256，通知以 `canonical` 後的 JSON 計算。

| 欄位 | 內容 |
| --- | --- |
| `schema_version`、`action` | `market-notice-1.0`，處置限 `correct`、`withdraw`、`republish` |
| `market`、`source_id` | `twse` 與 `twse_daily_11549`，或 `tpex` 與 `tpex_daily_11371` |
| `symbol`、`trade_date` | 對應 CLI 的四碼字串與 ISO 日期 |
| `target_raw_sha256`、`target_record_sha256` | 前版 CSV 與該股正規化紀錄的 `raw_sha256`、`record_sha256`。重發引用撤回前最後一筆 |
| `parent_notice_sha256` | 第一份填 JSON `null`，往後引用同股同日上份通知，含待生效通知 |
| `replacement_raw_sha256` | 更正或重發時填替代 CSV 的雜湊。撤回填 `null`，省略 `--input` |
| `evidence_url`、`evidence_sha256`、`locator` | 對應市場 `www.twse.com.tw` 或 `www.tpex.org.tw` 的 HTTPS 網址、獨立通知原件雜湊、處置與範圍的定位 |
| `published_at`、`effective_at`、`observed_at` | 通知發布、明示生效、取得時間，均含時區 |
| `replacement_unit_review` | 選填，僅替代檔有獨立單位審閱時附上。綁定該檔，與前版保持相同單位、逐欄交易範圍、正規化版本及價格基準 |

同來源、同股、同日的通知鏈內，通知原件不得兼作任何一版目標或替代 CSV。
通知內容、其他來源與通知鏈以外的檔案仍須人工核對。
建立研究時，依[新聞單位佐證限制](NEWS_INDEX.md#單位佐證)核對截止前載入的每筆日檔及通知。
即使原行情已更正或撤回，仍核對它的單位佐證。

一般觀察以原件與該股正規化紀錄兩個雜湊辨識版本。相同版本再次取得保留每次觀察，
已被取代的版本再度送達不恢復成最新版。首次通知的目標在觀察及登錄時須仍是可採用版本。
補匯舊觀察若使任一時點的目標版本不再符合，回滾該批匯入。
通知發布時間須嚴格遞增，觀察、登錄和可採用時間不得倒退。完全相同通知重送保留原登錄。

`--known-at` 唯讀查詢以首次登錄分界。已登錄但待生效的通知標記 `pending_effective`。
首次生效前仍採一般觀察。生效後由最後生效的通知決定採用替代值（`active`）或撤回（`withdrawn`），
舊通知標記 `superseded`。撤回後必須明示重發，普通日檔無法恢復該股該日的有效觀察。
`latest-<market>.json` 與 `market_prices_latest` 只記一般擷取，請用截止查詢或研究入口判讀修訂。

研究與行情查詢在取得 SQLite 讀取快照時，會與通知登錄共用行情庫鎖。一般日檔寫入仍可依 SQLite 快照隔離進行。若和通知登錄重疊，等待另一操作完成後再執行。
每股每日最多 256 份通知，單份輸入及登錄項各 64 KiB，各原件不超過 20 MB。
登錄前合計該股當日一般觀察、通知與替代原件，原件重讀上限 128 MiB，包含重抓後再核通知觀察時間的讀取與落地時對已有檔案的再次比對。
完全相同的重送不新增任何項目，先獨立驗證傳入原件各 20 MB 上限，再用 128 MiB 預算重播庫內歷史。
跨日或多股研究另受整次查詢預算限制。未登錄成功可能留下未被引用的原件。

### 升級與回復

在副本先核對歷史截止。首次通知以 SQLite 交易新增 `market_price_notices`，含正規化通知清單。
單位審閱每筆證據的 sha256 必須是小寫十六進位字串。舊檔若曾誤用 JSON 整數，請保留原版，在副本重新核實與匯入。
舊行情無法確定本機登錄時間，仍標示未知。使用[整組備份](OPERATIONS.md)一併提供
`--prices-db` 和 `--price-snapshots`，保留原始及替代 CSV、不可變收據及
`<source_id>/notices/<evidence_sha256>.bin`。另保留人工審閱 JSON，單位佐證原件以 `--raw` 提供。
備份會重播通知鏈，包含最後一次研究之後的通知。若補入同版行情的另一筆取得紀錄，
重播舊研究會逐股核對原先選用的實際取得時間、取得方式與原件，涵蓋早於登錄的完整事實與純圖譜版。只有原件和正規化紀錄的雜湊
都與截止重播相同才採用。一般行情沒有首次登錄時間，補匯改變歷史版本或日期覆蓋時，
重播可能失敗。補匯前先整組備份，在副本驗證。還原到新目錄，再依登錄前後分別查驗。
回退時讓舊程式只讀升級前副本，保留新版庫、原件與讀者。舊版看不到通知，可能重顯已撤回報價。

## 上櫃四價缺值

上櫃 11371 的開盤、最高、最低、收盤四欄均為 `----`，且成交股數、成交金額及成交筆數
三欄均明列 `0` 時，匯入器會保存四個 `null`，並在 `missing_price_fields` 列出四欄。
三個來源零值與原件照存。這不代表已確認停牌或當日所有交易時段都沒有成交。

此規則只適用於上述完整組合。單欄四橫線、其他市場的四橫線、成交欄位缺值或搭配非零成交，
會使該選股批次失敗。原有的空字串、`-`、`--`、`N/A` 價格缺值處理維持原狀。
若相鄰觀察任一筆缺收盤價，[收盤變動提醒](RESEARCH_ALERTS.md)保留不可比較的原因，
不沿用前一筆有效價格。

2026-12-17 在 WSL2 離線重播 12 月 14 至 17 日的四份 11371 原件。
每日分別選取全部四位數代號 898、898、898、897 筆核對七欄，四價缺值各 29、29、24、21 筆。
另選六個代號，包含持續有價、持續缺價、缺價後恢復、單次與連續缺價的組合。
用上方 `--input` 方式逐日匯入，搭配同一份上櫃公司與營收輸入，
以 `local.research --price-market tpex --alerts` 建立四版並逐版稽核。
首日沒有前值，後三日共 18 次收盤比較中 12 次因缺價不可比較。
整組備份及還原後，按每版 `known_at` 核對原件雜湊與價格缺值，四個截止均相符。
本地重播按實際匯入時間登錄，保留 `local_file_unverified` 標記。交易範圍與單位仍待獨立驗證。

## 手動核對兩市鉅額交易統計

同日兩次取得行情，若成交股數或金額出現差異，可另取兩市鉅額交易日成交量值統計。

```bash
uv run --locked python -m local.crawl_financial --datasets 11756 17265
```

1. 在終端列出的 `report.json` 確認各筆 `status` 是 `saved`。兩檔都可有多日，`trade_date` 是各檔最晚日。
   最晚日期不一致時，分別取件並選實際共有的日期。`--trade-date` 只核對最晚日，無法指定回查某天。
2. 依 ISO 日期查 `block_trades`，用 `records` 定位原件，表頭算第 1 筆。
   上市以「交易別/類別」為鍵，上櫃沿用類別。每天逐筆、配對各分單一及組合，共四列。
   空表、缺類別、同日重複或新類別均會拒收。工具最多接受 366 個日期。
3. 每天的 `shares`、`turnover_raw` 分別加總四列成交股數及成交金額原值，僅上櫃另有 `trades` 成交筆數。
   合計皆為整數字串。工具接受 1 至 20 位非負整數及 0 至 100 的十進位比重。比重留在原件，不進行加總。
4. 將同市場、同日兩份行情的成交欄位相減，對照當日統計。保存兩次取得時間與各自的雜湊。
   市場統計無法證明個股歸屬、價格幣別、金額倍率、取整方式或更正時點。不要直接加回行情。

2026-12-18 在 WSL2 手動取得兩份原件，每份均含 13 日、52 列。
另依原欄名重算每日加總並查回所有分類列號。比對同一交易日的兩批資料，
上櫃兩筆行情的變動合計與上櫃統計三欄吻合。
上市個股日報與市場成交資訊的股數變動合計均吻合上市統計，金額卻互異。
差異原因待查。此對照仍屬同源，未通過獨立七欄核對。

## 上市零股與盤後定價交易

```bash
uv run --locked python -m local.crawl_financial --datasets 11676 11678
```

- CSV 缺交易日。檔名須分別符合 `TWT53U_ALL_YYYYMMDD.csv`、`BFT41U_ALL_YYYYMMDD.csv`，
  `production_date` 只記產製日，不得晚於台北收件日。請保留同批 `report.json`，
  收據可核原件雜湊，單憑 CSV 無法重建回應檔名。
- 在報告分別核對 `rows`、`reported_rows` 和 `totals`。成交三欄皆空的列只計入總列數，
  明列三個零仍算有填報，可無價格。三欄任一非零須有成交價，盤後定價可能只有價格。兩份各自加總成交筆數、
  成交金額和成交股數（11676）或成交數量（11678），保留原值整數字串。
  數量、筆數、金額及揭示量限 1 到 20 位非負整數，價格可另帶 1 到 20 位小數。
- 手動比對時先驗兩份 11549 收據、同一交易日與代號集合。按代號將晚版三欄減早版，
  缺值不補零。依相同代號分表比對，只在兩表三欄皆有值時試算合計。請勿寫回行情。

2026-12-23 在 WSL 取得兩份行情單並重算。當日兩版 11549 共 1,406 列，
30 列至少一版缺值，44 列有值且無變化。其餘 1,332 列中，987 列可對照零股，僅 8 列三欄全符。
502 列可對照盤後定價，477 列兩表皆有值。在後兩組分別試算定價單獨及兩表相加，
定價成交數量採原值或假設乘千，均無三欄全符。這是同源差異檢查，仍缺獨立原件與正式交易範圍。
