# 上櫃融資融券的私有匯入

## 使用範圍

只接受[政府資料集 11387](https://data.gov.tw/dataset/11387) 內指定的單日 CSV。
金融監督管理委員會證券期貨局提供、證券櫃檯買賣中心發布，依
[政府資料開放授權條款第 1 版](https://data.gov.tw/license)保留顯名。
[櫃買中心使用條款](https://www.tpex.org.tw/zh-tw/gtsm_disclaimer.html?l=zh-tw)對已授權政府平臺的資料有例外。
這份彙總表涵蓋證金公司和自辦信用證券商，見[來源說明](https://www.tpex.org.tw/zh-tw/mainboard/trading/margin-trading/transactions.html)。
每一筆均沿用上櫃市場的口徑。資料不分產業，不能推論未出現的股票餘額為零。

`offline_saved_receipt_only` 不啟用下載器。僅限本機私有保存、驗收、重播和備份。
原始 CSV、收據及其 Base64 內容都在私有範圍。每個用到該快照的版本會再存入
`chips/<sha256>.json`，容量隨版本增加。沿用[整組備份限制](OPERATIONS.md#私有研究整組備份與還原)。

## 操作

沿用[單日收據格式、大小和目錄限制](INSTITUTIONAL_TRADING.md#單日收據與操作)。
本來源的 `id` 為 11387，`catalog` 為政府資料集網址，`url` 取自本專案
`local/official_datasets.json` 的 `tpex_margin_11387`。每次取得分開保存
`manifest.json` 與同目錄 `11387.response`。提供交易日及一至五百個四位數股票代號。
以下僅示範已備妥收據且代號在範圍時的操作。

```bash
p=local/private/margin
uv run --locked python -m local.margin_import --market TPEX \
  --manifest "$p/raw/manifest.json" --trade-date 2026-12-11 --symbols 1000 \
  --output "$p/normalized.json"
uv run --locked python -m local.research --input "$p/normalized.json" --symbols 1000 \
  --history-db "$p/ledger.db" --output-root "$p/runs" --analysis none
uv run --locked python -m local.bundle_audit --root "$p/runs"
uv run --locked python -m local.portable_backup create --ledger "$p/ledger.db" \
  --runs "$p/runs" --input "$p/normalized.json" --raw "$p/raw" --output "$p/backup"
uv run --locked python -m local.portable_backup verify --bundle "$p/backup"
uv run --locked python -m local.portable_backup restore --bundle "$p/backup" --destination "$p/restored"
```

同檔同選股可重送。修改原件、收據或選股後使用新的正規化檔。多批次請分別保留收據、
原件與輸入並指定各組 `--raw` 與 `--input`。同類別的檔名與目錄名不得重複，例如分別使用 `margin.json` 及 `institutional.json`。還原核對原件與收據的位置。

## 數值契約

`tpex-margin-3` 核實全檔 21 欄、同一交易日、非空名稱與代號唯一性。
每股 17 筆 `chip_metrics` 分別記錄 `trade_date`、`source_column`、`raw_sha256`
與 CSV 記錄序號 `row_number`（表頭為第 1 筆）。備註視為次一營業日的來源文字，保留內部空格，
不解讀代碼。只有標題與文字說明進入文件編碼，數值欄不進入文字向量。

| 類別 | 來源欄位 | 核對方式 |
| --- | --- | --- |
| 融資 | 前資餘額、資買、資賣、現償、資餘額 | 前資餘額加資買，扣資賣及現償，等於資餘額 |
| 融券 | 前券餘額、券賣、券買、券償、券餘額 | 前券餘額加券賣，扣券買及券償，等於券餘額 |
| 屬證金 | 資屬證金、券屬證金 | 各自不超過當日對應餘額 |
| 比率與限額 | 資使用率、資限額、券使用率、券限額 | 非零限額時核對餘額除以限額乘 100，誤差小於 0.01 個百分點 |
| 相抵 | 資券相抵 | 單獨保留，無額外推算 |

缺值、負值及非預期格式停止。使用率為來源百分數 `percent`，最多兩位小數。
零限額只接受來源明載的零使用率，保留實際餘額，不做除法。其他 15 欄為不超過
`2**53-1` 的非負整數。[同名網頁表頭](https://www.tpex.org.tw/web/stock/margin_trading/margin_balance/margin_bal_result.php?l=zh-tw&o=htm)
對前資餘額、前券餘額及相抵標示張。CSV 與 OpenAPI 欄名未逐欄標示尺度，
數量一律以 `source_reported` 保存，不換算或與法人股數相加。

## 重播和稽核

交易日採資料日期，觀察時間採實際取得時間，另保留本機首次登錄時間。每個來源同一取得時刻
只允許相同原件。日後完整日檔可更正同股同日欄位，歷史查詢仍受 `--known-at` 限制。
日報名稱只在缺公司主檔時使用，較晚取得者優先。兩種日報同時取得且身分一致時，
用排序在前的法人來源顯示股票，保留兩份日報的文件與事實。身分矛盾時停止。

版本稽核從封存原件重播、核對完整事實與可見來源，展示上限為零仍驗事實。
保留已登錄來源的文件 ID 卻遺失籌碼原件時拒絕。請另外保存可信報告雜湊、原件及
ledger，避免僅憑同一批可改寫的證據判定真偽。缺列不代表撤回，正式通知尚未串接。

## WSL 驗收

2026-12-14 取得交易日 2026-12-11 的官方 CSV。926 列全數通過檢查。
[同一發布者的 OpenAPI](https://www.tpex.org.tw/openapi/) 中
`tpex_mainboard_margin_balance` 依欄位說明映射、按代號比對，去除欄位首尾空白後，
21 欄共 19,446 格一致。兩側各有 75 列零限額，均明載零使用率，部分仍有餘額。

兩檔股票各 17 筆逐一回對 SQLite 與原件，同檔重送後兩版事實相同。
再加入先前版本的兩檔法人日報，合併 78 筆事實、3 版稽核與整組還原成功。
兩類資料交易日不同，各保留原日期，不作同日推論。實際修訂、獨立上游、其他商品及
[上市 11680](https://data.gov.tw/dataset/11680) 的日期綁定均未驗收。

## 兩個交易日的核對

2026-12-15 在 WSL2 另取得交易日 12 月 14 日的 11387。沿用上方欄位對照，
931 列、21 欄共 19,551 格與同源 API 相符。兩份 CSV 的融資、融券各列餘額等式均成立。

依代號對齊 12 月 11 日與 14 日的日報。共同代號 926 個，僅後一份有的代號 5 個。
比對前一檔的資餘額、券餘額與後一檔的前資餘額、前券餘額。
融券 926 筆全符，融資 925 筆相符，1 筆相差 1 個來源數量單位。
該筆在兩份日報各自與同源 API 相符。沒有可歸因的正式通知，兩筆值各按原日期保留，
不換算股張、不回改前日餘額，也不據此認定來源更正。

依[操作](#操作)用不同輸出檔，每日選相同三股，含差異股。共用一個新 ledger，
以 `local.research --max-information-nodes 0` 依序登錄兩日資券及其中兩股 12 月 14 日的法人日報。
再依序重送後日、前日資券，最後以 `--known-at` 回讀第一版截止。
各版完整事實依序 51、102、146、146、146、51 筆。逐格核對 SQLite 和來源欄位，
最後一版事實與第一版相同。重送後仍只有三份登錄。逐版 `local.bundle_audit` 通過。
按[整組備份](OPERATIONS.md)帶齊三份正規化輸入與不同目錄的原件和收據，
還原後六版共 66 檔、62 個引用通過稽核。待補項目見 [M3-11](../.scratch/m3-evidence-sources/issues/11-margin-sources.md)。
