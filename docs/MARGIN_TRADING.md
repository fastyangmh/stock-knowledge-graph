# 融資融券的私有擷取與上櫃匯入

## 使用範圍

研究匯入只接受[政府資料集 11387](https://data.gov.tw/dataset/11387) 內指定的單日 CSV。
金融監督管理委員會證券期貨局提供、證券櫃檯買賣中心發布，依
[政府資料開放授權條款第 1 版](https://data.gov.tw/license)保留顯名。
[櫃買中心使用條款](https://www.tpex.org.tw/zh-tw/gtsm_disclaimer.html?l=zh-tw)對已授權政府平臺的資料有例外。
這份彙總表涵蓋證金公司和自辦信用證券商，見[來源說明](https://www.tpex.org.tw/zh-tw/mainboard/trading/margin-trading/transactions.html)。
每一筆均沿用上櫃市場的口徑。資料不分產業，不能推論未出現的股票餘額為零。

兩市均可使用[手動爬蟲](FINANCIAL_CRAWLER.md)，`offline_saved_receipt_only` 不啟用一般收集器。僅限本機私有保存、驗收、重播和備份。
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

## 第三個交易日與兩段餘額核對

2026-12-15 臺北 19 時 37 分取得的 11387 CSV 與已存的 12 月 14 日報表相同。
21 時 33 分另取一份，資料日期為 12 月 15 日。21 時 34 分取得的同源 API
仍為 12 月 14 日，931 列、19,551 格與該日 CSV 核對相符。
這份 API 不能用來驗證 12 月 15 日的欄位，也無法據此判定實際切換時間。

三份 CSV 均核對代號唯一、資券餘額算式、屬證金與使用率。依代號比對前份的
資餘額、券餘額和後份的前資餘額、前券餘額。下表只計共同代號。

| 日報日期 | 共同代號 | 融資相符 | 融資不同 | 融券相符 |
| --- | ---: | ---: | ---: | ---: |
| 12 月 11 日至 14 日 | 926 | 925 | 1 | 926 |
| 12 月 14 日至 15 日 | 931 | 929 | 2 | 931 |

後兩份日報的代號集合相同。前段有差異的代號在後段相符，後段兩個差異代號
不在原三股內。兩段都保留各自原列，未調整餘額或認定正式更正。

### 重播及還原

沿用[操作](#操作)與[法人匯入](INSTITUTIONAL_TRADING.md#單日收據與操作)，
每份原件和收據用不同目錄，正規化輸入用不同檔名。兩個研究庫的 `local.research`
均加上 `--analysis none --max-information-nodes 0`，再逐版執行 `local.bundle_audit`。

1. 還原[前次六版](#兩個交易日的核對)至新目錄，核回各版完整數值檔。
   先登錄原三股 12 月 15 日的資券，再登錄原兩股同日法人，分別得到 197、241 筆事實。
   依序重送 14 日資券、15 日資券、14 日法人及 15 日法人，均維持 241 筆。
   以首日資券輸入和 `--known-at` 回讀第 1、3、7、8 版，分別得到 51、146、197、241 筆。
2. 後段兩個差異代號另建新庫，依序登錄三份資券，分別得到 34、68、102 筆。
   重送第二日仍為 102 筆。以第三日輸入指定第二版截止，核回 68 筆。
3. 重送時完整數值檔只有查詢截止改變。回讀指定截止時，完整數值檔 SHA256 與原版一致。
   逐筆核回 SQLite、原件欄位、列號、原件雜湊、取得時間及單位標記。
   備份各自帶齊輸入與原件目錄。兩庫分別還原 16 版、184 檔、178 個引用和
   5 版、52 檔、48 個引用，逐檔核對並驗證登錄數分別為五及三。

[M3-11](../.scratch/m3-evidence-sources/issues/11-margin-sources.md) 仍待獨立同日原件、
正式差異說明與修訂證據。

2026-12-16 以[手動爬蟲](FINANCIAL_CRAWLER.md)取得 11387，原件 SHA-256 與前一晚保存的
第三個交易日 CSV 相同。另取得同交易日的同源 OpenAPI，沿用上方映射，
核對兩份資料的日期、代號唯一性及代號集合，931 列共 19,551 格皆相符。
此次核對無法判定前一晚 API 切換時間或跨日餘額差異原因。

## 上市資券原件與產製日期

```bash
uv run --locked python -m local.crawl_financial --datasets 11680
```

[政府資料集 11680](https://data.gov.tw/dataset/11680) 由金融監督管理委員會證券期貨局提供，
臺灣證券交易所發布。2026 年 12 月 17 日核對目錄的全部類別 CSV、
[政府資料開放授權條款第 1 版](https://data.gov.tw/license)與署名。限私有保存及查核。
目錄 2026 年 7 月 22 日的機關回覆說明檔名標示資料產製日期。保留整個批次目錄。

- 從 `report.json` 查 `filename`、`production_date` 及 `sha256`，對照
  `11680/manifest.json` 的實際取得時間與原件雜湊。原始位元組保存於 `11680/11680.response`。
  檔名只用於核對資料來源，不用來組成路徑。只接受一個 `Content-Disposition`，
  格式為 `attachment; filename="MI_MARGN_ALL_YYYYMMDD.csv"`。缺失、重複、格式變動、
  日期無效或晚於臺北收件日均回報 `invalid_filename`。
- 核對 16 欄、代號唯一、非空名稱。13 個數量欄只接受空白或至多 16 位非負整數。
  `blank_cells` 與 `zero_cells` 分開計數。當前日餘額、買進、賣出、償還與今日餘額
  五欄都有值，融資以前日加買進扣賣出和現金償還，融券以前日加賣出扣買進和現券償還。
  `checked_balances` 分別記錄可驗算列數。完整列不符等式時拒收整檔。
- CSV 未明載交易日。報告省略 `trade_date`，同批其他日檔仍按其自身的交易日檢查。
  明示 `--trade-date` 時請另批下載。研究入口 `local.margin_import --market TWSE` 仍拒絕匯入。

2026 年 12 月 17 日 WSL2 取得檔名產製日 12 月 16 日的 CSV。以
[同源 OpenAPI 規格](https://openapi.twse.com.tw/v1/swagger.json) 的
`/exchangeReport/MI_MARGN` 核對欄名，按代號匹配、只去除首尾空白後，
1,321 列共 21,136 格相符。數量欄有 7,164 個空白，無明示零。融資 317 列、
融券 34 列可驗算，皆相符。兩個介面缺少相同的交易日資訊。
詳見 [M3-11](../.scratch/m3-evidence-sources/issues/11-margin-sources.md) 的待補證據。

## 上櫃融資排行與餘額對照

在同一批次擷取三份當前日檔，檢查報告中每份的 `status` 及 `trade_date`。
端點可能在不同時間更新。日期不同時保留成功原件，不拼接不同交易日。

```bash
uv run --locked python -m local.crawl_financial --datasets 20212 20213 11387
```

- [20212](https://data.gov.tw/dataset/20212) 只取 `type=Marg`。按代號核對名稱及 11387 的資使用率。
- [20213](https://data.gov.tw/dataset/20213) 只取 `type=MargGain`。按代號核對名稱及 11387 的前資餘額、資餘額。
  報告的 `change_differences` 只計 20213 表內「本日餘額減前日餘額」與使用張數不符的列數，保留原值。

爬蟲要求每份排行從一開始連號、代號唯一、名稱非空、資料日期一致。使用率接受一至三位整數及可選的一至兩位小數。
餘額、使用張數接受一至十六位非負整數。跨表核對另做。排行只保存原件和收據，
未上榜不能當成零。研究匯入仍只用 11387，不能藉由排行欄名推定其他資料集的數量單位。

2026-12-17 WSL 取得 12 月 16 日三份原件。依櫃買中心 OpenAPI 的欄名逐列核對，
20212 與 `tpex_margin_trading_margin_used` 共 20 列 100 格相符，
20213 與 `tpex_margin_trading_short_sell` 共 20 列 140 格相符，餘額差與使用張數全符。
兩表本次無重疊代號。40 個代號與同日 11387 共 931 列對照，名稱及上述欄位均相符。
各選一股從 11387 匯入、重送，兩版各 34 筆事實。整批原件與研究庫一併備份，
還原後 24 檔、17 個引用及兩版稽核通過。仍缺獨立來源、歷史差異說明及同日修訂。
