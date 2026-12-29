# 手動擷取金融資料

在 WSL 專案根目錄執行。先指定要取得的政府資料集，工具只連線至
[來源登錄表](../local/official_datasets.json) 中經個別核對的 CSV 或 RSS XML。
不需要 API 金鑰或台灣 50 名單。

```bash
uv run --locked python -m local.crawl_financial --datasets 11764 11373
```

| 用途 | 可指定的資料集編號 |
| --- | --- |
| 上市、上櫃個股日報，供盤後分析 | [11549、11371](#兩市個股日報與盤後分析) |
| 上市、上櫃本益比、殖利率、股價淨值比 | 11764、11373 |
| 上櫃三大法人、融資融券 | 11856、11387 |
| 上櫃融券與借券賣出餘額、成交量值，限私有查核 | [11632、17249](MARGIN_TRADING.md#上櫃融券與借券賣出交叉核對) |
| 上櫃融資使用率、增加排行，限私有查核 | [20212、20213](MARGIN_TRADING.md#上櫃融資排行與餘額對照) |
| 上櫃自營商買賣超彙總表，限私有查核 | [11857](INSTITUTIONAL_TRADING.md#上櫃自營商彙總表與法人明細對照) |
| 上市融資融券，取件後另行[查證交易日](MARGIN_TRADING.md#上市交易日查證與匯入) | [11680](MARGIN_TRADING.md#上市資券原件與產製日期) |
| 上市市場成交及上櫃股票行情，限日曆人工查核 | [11672、11370](CALENDAR_COVERAGE.md#手動取得兩市開市佐證) |
| 兩市鉅額交易日成交量值統計，限行情核對 | [11756、17265](MARKET_PRICES.md#手動核對兩市鉅額交易統計) |
| 上市零股、盤後定價交易，限私有行情核對 | [11676、11678](MARKET_PRICES.md#上市零股與盤後定價交易) |
| 上櫃除權息日期及正例 | [11633](PRICE_ACTION_REVIEW.md#手動取得上櫃除權息原件) |
| 上市、上櫃每日重大訊息 | [18415、18418](ANNOUNCEMENTS.md#手動取得兩市原件) |
| 上市、上櫃季度產業分類 | [20756、20757](INDUSTRY.md#手動取得兩市原件) |
| 全市場新聞清單，限私有索引 | [證交所 11546、金管會 6040](NEWS_INDEX.md#手動取得兩份新聞清單) |
| 季度綜合損益表 | 91998、94853、91995、92000、91996、94852、91999、92001 |
| 季度資產負債表 | 94831、91967、94829、94833、94830、91966、94832、94834 |

- 可混合指定多個編號。重複使用 `--datasets` 時依序合併各組，在下載前拒絕重複編號。
  有交易日的日檔以首份通過的交易日為準，或用 `--trade-date YYYY-MM-DD`
  檢查預期交易日。端點提供當前檔案，參數不能回查歷史。季度檔各自核對出表日與季別。
- 11756 和 17265 依各檔最晚交易日對日。每個日期的 `block_trades` 列出原值合計及分類列號，僅上櫃提供成交筆數。
- 11672 有多個日期，取檔內最晚日期比對交易日。11370 為單日檔。兩份的 `activity` 都只列成交正例的筆數與首筆位置，日曆須另行人工核對。
- 除權息檔上限 2 MiB。`row_dates` 是原件所列日期，可含多日與未來日期。`--trade-date` 不檢查這些日期。
- 新聞只擷取指定的 CSV 與 RSS，另列清單筆數，沒有交易日。不開啟文章和附件，不連股。
- 產業季表各自核對出表日和季末，另列公司與分類數。只匯入分類相關欄位，六個數值欄只隨原件保存。
- 重大訊息每檔另列出表日、列數及去重公告數，出表日不參與交易日核對。以[公告匯入器](ANNOUNCEMENTS.md#手動取得兩市原件)重播，
  不追蹤內文連結或附件。
- `11676`、`11678`、`11680` 沒有交易日欄位。這三份檔案不參與日檔對日，混合指定時也不沿用其他來源日期。
  若同時指定 `--trade-date`，整批在發出請求前即拒絕。請分開取件。
- 每次建立新的 `local/private/financial-captures/capture-*`，可用 `--root` 指定其他私有目錄。
  終端顯示 `report.json` 路徑，內含各編號的狀態、成功列數、適用日期及署名。
  每個成功目錄有原件 `<編號>.response` 和 `manifest.json`，保留來源、
  請求及收件時間、HTTP 狀態、內容類型、位元組數和 SHA-256。收件時間代表首次在這批觀測到的時間。
- 請求逐一發送，間隔至少一秒。拒絕轉址、部分回應、超過 16 MiB、錯誤 MIME、
  空檔與格式不符的原件。HTTP 403 或 429 後跳過同主機，不自動重試。
  若有失敗或跳過，批次退出 2。檢查報告的 `reason` 或 `http_status`，保留已驗的獨立原件。
  缺少批次報告時視為中斷。不要拼接不同日期或回填不存在的舊收件時間。
- 11632 和 17249 可與 11387 同批取得。僅 11387 可交給資券匯入器，另兩份保留原始尺度供核對。
- 估值、上櫃融資排行與上櫃自營商彙總表僅供私有查閱。11857 成功保存時一律列出 `unit_status=unverified`。請另查 `net_differences`，即使算式全符也不可推定幣別、倍率或換算股數。
  季報、上櫃法人與兩市資券日報可依[季報](QUARTERLY_STATEMENTS.md)、[法人](INSTITUTIONAL_TRADING.md)、
  [資券](MARGIN_TRADING.md)指定代碼重播。每次使用新的輸出路徑。

以下將季報收據交給既有匯入器。把變數換成實際批次目錄及該檔內的四位代號。

```bash
uv run --locked python -m local.crawl_financial --datasets 91998
uv run --locked python -m local.quarterly_import --dataset 91998 \
  --manifest "$batch/91998/manifest.json" --symbols "$symbol" \
  --output "local/private/$(basename "$batch")-91998.json"
```

## 兩市個股日報與盤後分析

```bash
day=$(TZ=Asia/Taipei date +%F)
report=$(uv run --locked python -m local.crawl_financial --datasets 11549 11371 --trade-date "$day") &&
uv run --locked python -m local.daily_analysis --captures "$(dirname "$report")" --trade-date "$day" \
  --output "local/private/preview-$(basename "$(dirname "$report")")"
```

前一命令成功才建立新的私有預覽。收盤前或休市時可能只有較早的原件，指定當天會拒絕。
若要查核最新到件，可先省略爬蟲的 `--trade-date`，核對兩筆 `saved` 與相同
`trade_date` 後再把該日期交給分析工具。不能指定日期回查舊檔。

每個市場至少要有一筆能送入行情解析器的四位數代號。若上市所有四位數代號的
開高低收、成交股數、金額與筆數全空，整檔拒收。已驗收的日報以 `comparable`
標示開收皆可比的筆數。若某市場為零，例如上櫃全為四價缺漏且成交三欄明列零，
會保留該市場的有效收據，分析會拒絕產生預覽。
`rows` 為原件總列數，`counts` 只計四位數代號。開收比較按未還原價格計算，
`higher`、`equal`、`lower` 都以當日開盤為基準。依[行情契約](MARKET_PRICES.md)
將缺少開盤或收盤的代號計入 `missing`。已驗收的上市原件保留個別七欄全空的列，不能當零股。
日曆用的 11370 與 11371 成交範圍待核，勿互換。詳見[來源說明](DATA_SOURCES.md#兩市個股日報)。

## 部署與還原

```text
官方清單或報表 → WSL 私有原件、收據 → 依資料集匯入 → 本機 SQLite 與研究版本 → 稽核、預覽
               │                         │
               └──── 原件與設定、輸入 ────┴→ 一致性封存 → 驗證 → 本機新目錄還原及重播
```

工作庫與研究版本留在本機 ext4。依[整組備份流程](OPERATIONS.md)暫停寫入，
使用 `local.portable_backup create`，以 `--raw "$batch"` 一併收錄原件與收據。
另列實際使用的正規化輸入、設定等。單獨複製 SQLite 會漏掉外部原件。
封存沒有加密，請限制本機存取。還原後核對雜湊、SQLite 完整性、研究版本與引用。

## 指定期間的歷史資料擷取

`local.crawl_history` 手動讀取 [FinMind API](https://finmind.github.io/quickstart/)。
先看[來源與授權邊界](DATA_SOURCES.md#歷史資料核對)。禁止夾帶個人持倉、憑證或私有研究名單。
代號與期間會傳給供應商，請只選可公開查詢的樣本。以下為命令格式，代入各自選定的樣本與日期。

```bash
uv run --locked python -m local.crawl_history \
  --symbols "$listed" "$otc" --start "$start" --end "$end" \
  --datasets price revenue institutional margin income balance cashflow
```

- 四位數代號，日期格式 `YYYY-MM-DD`，起訖依供應商的 `date` 篩選，含首尾且不可晚於臺北今天。
  只取所需表格。代號數乘表數最多 60，請勿併行。相鄰請求至少間隔 13 秒。
- 固定 HTTPS，不跟轉址，每檔上限 8 MiB。連線錯誤、無效內容、認證、額度或存取限制
  均停止後續請求，未送出的項目標記為 `skipped`。完整跑完且各項均成功才退出 0，失敗退出 2。
- 預設每次新增 `local/private/history-captures/capture-*/`，成功的 `.response` 保存原始位元組。
  能寫入時印出 `report.json` 路徑。重播前依請求清單逐一核對狀態、URL、大小與 SHA-256。
  中斷時未完成的請求保留 `pending`。不可將缺檔或未回傳的交易日當作零。
- `price` 檢查開高低收、量、額、筆數與價差。`institutional` 按日和法人名稱區分買進與賣出。
  `margin` 檢查資券餘額、限額、異動與相抵數量。原單位不自動換算。
- `revenue` 以 `revenue_year`、`revenue_month` 另列營收月份，和查詢日期分開。
  若來源的 `create_time` 是空字串，收據以 `missing_create_time` 記錄筆數，保留原值。
  `income`、`balance`、`cashflow` 按季末日和項目核對，保留原始科目與正負號。
- 只記錄這次收到原件的時間。回補的日行情、營收或季報不能證明過去當天已知的版本。
  單一供應商可能沿用交易所資料，數字相符仍須另驗獨立性、完整性、單位和修訂。
  工具不寫研究庫、不觸發提醒、不匯出公開資料。
