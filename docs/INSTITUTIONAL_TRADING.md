# 上櫃三大法人買賣明細的私有匯入

## 來源與範圍

研究匯入僅支援[政府資料開放平臺資料集 11856](https://data.gov.tw/dataset/11856) 的單日 CSV。
提供機關為金融監督管理委員會證券期貨局，來源為證券櫃檯買賣中心。
依[政府資料開放授權條款第 1 版](https://data.gov.tw/license)保留顯名。
[櫃買中心使用條款](https://www.tpex.org.tw/zh-tw/gtsm_disclaimer.html?l=zh-tw)對已授權政府平臺的資料有例外。
保存目錄所列資源及同資料集 OpenAPI 對照。另於瀏覽器核對[同源列印頁](#法人股數逐欄核對)，不保存頁面。registry 採 `offline_saved_receipt_only`，
一般下載器停用，另可用[手動爬蟲](FINANCIAL_CRAWLER.md)取件，未授權發布。此資料集不分產業。其他商品、日期及其他資源須另驗。

## 單日收據與操作

每次取得使用獨立私有目錄。由目錄所列資源保存原始 UTF-8 CSV 為 `11856.response`，
同目錄保存原始收據 `manifest.json`。收據為單一物件的 JSON 陣列，限下列欄位。

| 欄位 | 要求 |
| --- | --- |
| `id`、`catalog`、`url` | 整數 11856、政府資料集網址及 registry 的完整資源網址，包含查詢參數順序 |
| `started_at`、`received_at` | 含時區的實際起訖時間，取得時刻不可晚於現在 |
| `status`、`exit`、`error` | 字串 `"200"`、整數 0 及空字串 |
| `mime` | `application/csv` 或 `text/csv`，可附媒體參數 |
| `bytes`、`sha256` | 原件實際位元組數及 SHA256 小寫十六進位 |

原件上限 16 MiB，收據 1 MiB，整份正規化輸入沿用 32 MiB 上限。指定交易日與 1 至 500 個
四位數代號，不推定指數成分。以下假設已備妥同日私有收據及原件，代號只作格式範例。

```bash
p=local/private/institutional
uv run --locked python -m local.institutional_import \
  --manifest "$p/raw/manifest.json" --trade-date 2026-12-14 --symbols 1000 \
  --output "$p/normalized.json"
uv run --locked python -m local.research --input "$p/normalized.json" --symbols 1000 \
  --history-db "$p/ledger.db" --output-root "$p/runs" --analysis none
uv run --locked python -m local.bundle_audit --root "$p/runs"
uv run --locked python -m local.portable_backup create --ledger "$p/ledger.db" \
  --runs "$p/runs" --input "$p/normalized.json" --raw "$p/raw" --output "$p/backup"
uv run --locked python -m local.portable_backup verify --bundle "$p/backup"
uv run --locked python -m local.portable_backup restore --bundle "$p/backup" --destination "$p/restored"
```

新輸出須在收據目錄之外，檔案系統須支援同目錄硬連結。相同內容可重送，改變選股、日期、原件或收據需新檔。
每份原件、收據和正規化檔都須保留。多批次備份時逐一指定輸入與原件，使用可區分的目錄名。封存會核對每份收據與相符的 `11856.response` 在同一目錄。
[整組備份限制](OPERATIONS.md#私有研究整組備份與還原)同樣適用。

## 數值與重播

全檔核對 25 欄的名稱及順序、交易日、非空名稱、唯一代號和股數。缺值或非整數停止，
不補零或推算張數。買進與賣出非負，各組買進減賣出等於帶號淨額，整數絕對值不超過
`2**53-1`。外資及陸資小計包括外資自營商，自營商小計包含自行買賣與避險。
[櫃買中心計算說明](https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php?l=zh-tw&o=htm&se=E)
指出外資自營商已計入自營商。外資自營商買進與賣出各自不可超過自營商對應小計。核對三大法人淨額時使用排除外資自營商的外陸資淨額、
投信淨額及自營商淨額。保留來源總計，不重複加總或產生投資訊號。

每股每日 7 組各 3 欄加總計，共 22 筆 `chip_metrics`，`unit=shares`。
事實記錄原件雜湊、`source_column`、`row_number`（表頭為第 1 筆 CSV 記錄）及交易日。
文件只含公司、日期和分類說明，數值不送入文字編碼器。公司主檔優先於日報名稱。
來源發布時刻未知，以取得時刻作觀察時間，首次登錄時間仍採本機實際時間。
同時取得不同原件即停止，後續完整日檔可重播較早的 `--known-at`。未出現的列不作撤回，
11856 正式通知尚未支援。

`tpex-institutional-2` 的正規化輸入含完整 CSV 及收據的 Base64，ledger 與使用該快照的
私有研究版本 `chips/<sha256>.json` 均包含全檔。登錄及稽核由原件重建，稽核在記憶體
重播當版使用的籌碼輸入，核對未裁剪的事實及來源。驗證無法辨別整組證據一併遭改寫的真偽。
每版重存會增加容量，沿用研究庫重播和目錄稽核預算。請勿將檔案交付公開前端或提交。

## 驗收範圍

2026-12-14 WSL2 以當日原件全檔 887 列驗證。兩檔自選股票的 44 個事實及 SQLite
逐一回對，重送後兩版稽核有效且只登錄一次。整組備份還原成功。
[同目錄 OpenAPI](https://www.tpex.org.tw/openapi/) 的 `tpex_3insti_daily_trading` 回應
有 20 個欄位。三個身分欄與可對照的 17 個股數欄全數相符。自行買賣三欄與避險買進、淨額
缺直接對照。當日外資自營商全為零，另用合成非零資料測公式。兩個介面共用上游，
獨立佐證與實際修訂仍待取得。

[上市 T86](https://www.twse.com.tw/zh/trading/foreign/t86.html) 與
[交易所含或不含鉅額交易的商品](https://eshop.twse.com.tw/zh/product/detail/c4c87ac184e44896a05fcab5a9d544ec)
另有範圍與使用條件。[政府平臺上的建議](https://data.gov.tw/suggests/137032)未附可用的上市下載授權。
本票未下載或啟用上市來源。

## 兩日重播與單日缺列

2026 年 12 月 14 日與 15 日兩份 11856 原件，各自依[單日收據與操作](#單日收據與操作)
核對欄位、分類算式與總計。對照同源 OpenAPI 時按代號配對，再以欄位說明對應中文表頭，
逐列核對三個身分欄及 17 個股數欄。只對本次原件計算代號交集，不推定缺列原因。

| 代號範圍 | 兩日都有 | 僅 14 日 | 僅 15 日 |
| --- | ---: | ---: | ---: |
| 原檔所有代號 | 835 | 52 | 42 |
| 四位數代號 | 717 | 49 | 41 |

1. 在兩份各自的 `local.institutional_import` 輸入中，選相同兩檔及僅該日出現的四位數代號，
   分別為 51 與 43 檔。每份獨立保留交易日、收據及原件。
2. 共用新的 ledger 與研究目錄，採 `--analysis none --max-information-nodes 0`。
   首版選 51 檔，記下 `known_at`。次版登錄 15 日輸入並查兩日聯集 92 檔。
3. 重送 15 日輸入，以 `--known-at` 指定首版截止和原 51 檔。再重送一次查當前聯集。
   逐版檢查 `local.bundle_audit`、未裁剪事實與 SQLite 的 `chip_metrics`。
   每檔每天逐一核對 22 欄的整數值、單位、欄名、列號、取得時間與原件雜湊。
4. 整組備份帶齊兩組 `--input`、`--raw`，還原後重新稽核並核對每份研究檔案。

[實測結果](../.scratch/m3-evidence-sources/issues/10-institutional-sources.md)確認
首日獨有的 49 檔仍可查首日事實，未在次日補零。未證明來源曾正式撤回或修訂。

## 上櫃自營商彙總表與法人明細對照

```bash
uv run --locked python -m local.crawl_financial --datasets 11857 11856
```

[11857](https://data.gov.tw/dataset/11857) 只取目錄指定的 `type=buy` 日檔。
在終端列出的 `report.json` 檢查兩份日報是否都為 `saved` 且同日。
批次下的 `11857/11857.response` 保存原件，`11857/manifest.json` 保存收據。
可用 `--trade-date YYYY-MM-DD` 要求兩檔符合指定交易日，不能指定歷史日期補抓。
本工具只保存彙總表。上方 `local.institutional_import` 僅接收 11856 的收據。

- 按目錄順序核對十一欄，資料日期為單一民國七碼日期（年份不可為零），排行從 1 逐列遞增，
  代號為 4 至 12 個英數字且唯一，名稱不可空白。保留前導零。
- 自行買賣和避險各列買進金額、賣出金額與買賣超，末欄為買賣超合計。
  數值須為 1 至 16 位十進位整數，僅三個買賣超欄允許正負號。缺值、錯欄、
  同檔多日或無效排行會拒收。金額未核實倍率，不換算成股數或交易單位。
- `net_differences` 按原值檢查三個算式。`proprietary`、`hedging` 各計買進減賣出
  與該組買賣超不相等的列數。`total` 計兩組**表列**買賣超之和與末欄不符的列數。
  `rows` 計至少一式不符的列數，每列只計一次。有差異仍保留原件供查核。
  `saved` 只代表通過取件檢查，不能推論差異來自取整、修訂或錯報。

### 同日兩份報表的驗收

2026-12-17 在 WSL2 取得資料日期 12 月 16 日的兩份 CSV。按
[櫃買中心 OpenAPI](https://www.tpex.org.tw/openapi/swagger.json) 的欄位說明，
各檔分別與同日 API 按代號核對，檢查集合一致與逐列欄值。名稱去除首尾空白，
數值去除千分位後以整數比較。下表含日期及識別欄。

| CSV | 日報列數 | 同源 API | 可對照欄數 | 相符格數 |
| --- | ---: | --- | ---: | ---: |
| 11857 | 1,401 | `tpex_3insti_dealer_trading` | 8 | 11,208 |
| 11856 | 893 | `tpex_3insti_daily_trading` | 20 | 17,860 |

11857 有 42 列至少一式不符，分別為自行買賣 2 列、避險 36 列、合計 9 列。
同源 API 未列自行買賣三欄。兩份 CSV 共有 301 個代號，僅彙總表有 1,100 個，
僅法人明細有 592 個。不能將未見代號補零，或用彙總表的金額佐證明細的股數。
當時明細的五個股數欄仍缺直接對照。本日明細仍未見外資自營商買賣非零正例。

從交集和明細獨有代號各取一個四位數代號，僅用 11856 收據依上方操作匯入並重送，
兩版各有 44 筆事實。備份時以 `--raw` 指向整批目錄。還原後核對所有批次檔案、
研究版本與輸入雜湊，再以 `local.bundle_audit` 確認兩版有效。
詳見 [M3-10](../.scratch/m3-evidence-sources/issues/10-institutional-sources.md)。

## 法人股數逐欄核對

2026-12-23 在 WSL2 Chromium 閱覽櫃買中心[三大法人日報](https://www.tpex.org.tw/zh-tw/mainboard/trading/major-institutional/detail/day.html)
的[列印頁](https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php?l=zh-tw&se=EW&t=D&o=htm&d=115%2F12%2F17)。
逐日核對標題日期及範圍，包含普通股、鉅額、零股及綜合帳戶之投信買賣成交量。
以「代號」配對，確認兩邊代號唯一、集合與名稱相同。按群組及其買進、賣出、買賣超子欄
對應原始 CSV 表頭，另外核對合計。去除千分位，以帶正負號的整數股數比較。
每列比 22 欄，列號只用於定位原件。以下日期為 2026 年 12 月，時間為臺北時間。

| 交易日 | CSV 取得時間 | 共同代號 | 有差異的代號 | 不同股數格 |
| --- | --- | ---: | ---: | ---: |
| 14 日 | 14 日 16:31 | 887 | 10 | 36 |
| 15 日 | 15 日 19:37 | 877 | 0 | 0 |
| 16 日 | 17 日 09:55 | 893 | 0 | 0 |
| 17 日 | 17 日 15:31 | 887 | 7 | 23 |
| 17 日 | 18 日 09:41 | 887 | 0 | 0 |
| 22 日 | 23 日 09:54 | 869 | 0 | 0 |

OpenAPI 缺少的自行買賣三欄和避險買進、買賣超兩欄，在列印頁都有明列。
六份原件的這五欄全部相符。17 日只計一次，五日共 4,413 列、22,065 格，
五欄各有非零樣本。六份原件的外資自營商買進及賣出都為零，仍缺這個類別的非零正例。

14 日原件與回查頁有差異，只保留比較結果，不從頁面重建原件。
17 日兩份 CSV 的差異涉及外陸資買賣及小計、投信買賣及淨額、三大法人合計，
位置與早版對照列印頁的差異相同。17 日 16:12 取得的同源 OpenAPI
與早版的三個身分欄及 17 個股數欄共 17,740 格相符，與晚版差 23 格。
三個介面同源。這些觀察無法確定更新時刻、差異成因或正式更正及撤回。
本機只留列印頁查核時間、網址、雜湊與差異定位。

## 同日兩版重播

在 WSL2、Python 3.11.14 使用兩份 12 月 17 日真實原件，按實際收件時間分為早版和晚版。
按照[單日收據與操作](#單日收據與操作)執行鎖版指令，調整下列參數。

1. 將兩份 CSV 和各自的 `manifest.json` 分置不同名稱的目錄。兩次
   `local.institutional_import` 均指定 `--trade-date 2026-12-17`，
   `--symbols` 使用全部七個股數有差異的四位數代號，`--output` 分別指定不同的新檔。
2. 開兩個空的研究目錄與獨立歷史庫。每次 `local.research` 都選同七檔，
   使用 `--analysis none --max-information-nodes 0`。依下表送入對應的 `--input`，
   每次完成後都執行 `local.bundle_audit`。第四次另指定 `--known-at`，
   值取自該庫第一版 `report.json` 的 `known_at`，其餘不指定截止。
   沿用首版研究的[系統已知截止時間](PRIVATE_RESEARCH.md#修訂與時間界線)，
   不以快照的首次登錄時間 `recorded_at` 或原件取得時間代替。

| 登錄順序 | 五次送入 | 五次研究採用的原件 |
| --- | --- | --- |
| 先早後晚 | 早、晚、早、晚、晚 | 早、晚、晚、早、晚 |
| 先晚後早 | 晚、早、早、晚、晚 | 晚、晚、晚、晚、晚 |

3. 每庫只登錄兩份快照。逐版核對 `research-facts.json` 的 154 筆股數事實，
   包括交易日、來源取得時間、欄名、列號、單位及原件雜湊。另比對 `graph.db`
   的 `chip_metrics` 值與單位。回查首版截止的事實與首版一致，重送早版未覆蓋晚版。
4. 每庫分別以兩組 `--input` 和 `--raw` 建立整組備份，執行驗證、還原和
   `local.bundle_audit --root "$p/restored/runs"`，其中 `p` 為該庫目錄。
   每組 71 檔、68 項引用、五版有效，原件、收據、輸入和研究目錄逐檔核對雜湊。
   兩次匯入與兩庫各 14 次操作合計 30 次 CLI，退出碼均為 0。
