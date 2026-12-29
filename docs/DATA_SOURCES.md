# 官方資料來源與使用範圍核對

核對日期：2026-11-15。以下是逐資料集的工程採用記錄，不是對所有 TWSE、TPEx、MOPS 網頁的概括下載或轉載授權。

| 資料 | 官方資料集頁 | 機器可讀資源 | 本階段設定 |
| --- | --- | --- | --- |
| 上市公司基本資料 | https://data.gov.tw/dataset/18419 | https://mopsfin.twse.com.tw/opendata/t187ap03_L.csv | 手動 collector 啟用 |
| 上市公司每月營業收入彙總表 | https://data.gov.tw/dataset/18420 | https://mopsfin.twse.com.tw/opendata/t187ap05_L.csv | 手動 collector 啟用 |
| 上櫃公司基本資料 | https://data.gov.tw/dataset/25036 | https://mopsfin.twse.com.tw/opendata/t187ap03_O.csv | 已記錄，預設停用 |
| 上櫃公司每月營業收入彙總表 | https://data.gov.tw/dataset/56510 | https://mopsfin.twse.com.tw/opendata/t187ap05_O.csv | 已記錄，預設停用 |

四個資料集頁均標示提供機關為金融監督管理委員會證券期貨局、免費、政府資料開放授權條款第1版；表中的 URL 取自各資料集的資源連結。資源雖託管於 MOPS 的 mopsfin 主機，不能因此推定 MOPS 表單、重大訊息或其他服務都適用相同授權。

## 授權條件

依 [政府資料開放授權條款第1版](https://data.gov.tw/license)，符合條件的資料可複製、編輯與散布，無須逐次取得書面許可；利用及衍生物必須履行顯名義務。授權不包括專利、商標，亦不表示政府背書。應遵守來源的技術限制，不繞過驗證、封鎖、拒絕存取或另有契約的付費服務。

專案在 registry、私有擷取 manifest、衍生文件／股票節點保存 provider、資料集連結、license_url、attribution；匯出 manifest 列出有使用的來源。實際公開頁面仍須檢查署名顯示是否清楚且持續可見。

## 資料日期與尺度

平台的更新頻率欄位不構成盤後發布保證。以每次快照的出表日期、資料年月、擷取時間及完整性檢查判斷，不假設每天都有新月營收。

原始 bytes 以 SHA256 定址保存，成功批次產生歷史 manifest；變動或失敗不得覆寫舊快照。adapter 使用擷取時間作為 observed availability，絕不把營收期末日當成當時已公開的時間。舊快照須配對當時的成分股資料；目前 importer 不允許把新快照回填為歷史當時資料。

CSV 的金額尺度尚未完成真實下載與倍率核對，因此保留 `source_reported`，不先乘 1,000，也不標成確認的新台幣元。百分比保留 `percent`。在尺度、修訂與可得時間尚未確認前，不進行跨來源金額排序或回測績效宣稱。

## 台灣 50 成分股：獨立待辦

[證交所指數授權頁](https://www.twse.com.tw/zh/indices/indices/auth.html) 指示指數授權洽臺灣指數公司；[TW50 指數頁](https://taiwanindex.com.tw/indexes/TW50) 描述相關指數權利。這些不等於本專案已取得可自動下載、使用歷史名單與公開再散布的授權，也不直接證明任何用途都必須付費。

[臺灣指數公司網站聲明](https://taiwanindex.com.tw/statement) 的智慧財產權段落要求相關使用事前取得權利人書面同意；不能把能瀏覽網頁當成已取得自動抓取與再散布授權。另須區分 [資料集 20220](https://data.gov.tw/dataset/20220) 是「富櫃五十」而非臺灣50，[資料集 11670](https://data.gov.tw/dataset/11670) 是指數值而非成分股名單，均不能拿來冒充所需名單。

目前未找到足以確認此專案全部預定用途的開放授權成分股來源。需取得使用者有權使用的有效日期名單與來源說明，或向權利方確認相應使用範圍；不以 ETF 持股、媒體列表或自行選取的 50 檔代替指數名單。未經確認，不購買服務、不啟用名單爬蟲、不發布真實名單。

## 驗證範圍

本次已讀取官方 metadata 與授權頁，並使用官方欄位名稱建立**虛構測試資料**。下載／轉換流程經模擬 HTTP、SHA256 完整性、SQLite 及 JSON 測試；執行環境未成功連線下載官方 CSV 全檔，因此不能標示為已完成 live integration。下一次真實下載若遇欄位變動、空表、編碼差異或權限拒絕，應停止並更新映射，不以測試資料補空缺。

上櫃公司行為的私有重播可讀 11633 已保存的原始 CSV 與收據。`local/official_datasets.json` 保留一般下載器停用，依 `manual_capture_reviewed_at` 另准[手動私有取件](PRICE_ACTION_REVIEW.md#手動取得上櫃除權息原件)。各類商品、可查期間及來源限制見[價格區間說明](PRICE_ACTION_REVIEW.md)。[官方資料集](https://data.gov.tw/dataset/11633)

## 季度綜合損益表

2026-12-14 分別核對下列政府資料開放平臺目錄，提供機關為金融監督管理委員會證券期貨局。
各資料集採 [政府資料開放授權條款第 1 版](https://data.gov.tw/license)，保留署名。
[映射與重播方式](QUARTERLY_STATEMENTS.md)。四筆登錄均限已保存原件的離線私有研究，
不開啟 collector 或再發布。發行人季報只作閱覽與必要欄位核對，不匯入全文。

| 資料集 | 對應 CSV |
| --- | --- |
| [上市一般業 91998](https://data.gov.tw/dataset/91998) | [t187ap06_L_ci](https://mopsfin.twse.com.tw/opendata/t187ap06_L_ci.csv) |
| [上櫃一般業 94853](https://data.gov.tw/dataset/94853) | [t187ap06_O_ci](https://mopsfin.twse.com.tw/opendata/t187ap06_O_ci.csv) |
| [上市金融業 91995](https://data.gov.tw/dataset/91995) | [t187ap06_L_basi](https://mopsfin.twse.com.tw/opendata/t187ap06_L_basi.csv) |
| [上市保險業 92000](https://data.gov.tw/dataset/92000) | [t187ap06_L_ins](https://mopsfin.twse.com.tw/opendata/t187ap06_L_ins.csv) |

2026-12-15 另逐份核對以下四份資料集。提供機關均為金融監督管理委員會證券期貨局，
採[政府資料開放授權條款第 1 版](https://data.gov.tw/license)。保留提供機關、目錄、
資源與顯名，限私有離線重播。收集器及再發布維持停用。

| 資料集 | 對應 CSV |
| --- | --- |
| [上市證券期貨業 91996](https://data.gov.tw/dataset/91996) | [t187ap06_L_bd](https://mopsfin.twse.com.tw/opendata/t187ap06_L_bd.csv) |
| [上櫃證券期貨業 94852](https://data.gov.tw/dataset/94852) | [t187ap06_O_bd](https://mopsfin.twse.com.tw/opendata/t187ap06_O_bd.csv) |
| [上市金控業 91999](https://data.gov.tw/dataset/91999) | [t187ap06_L_fh](https://mopsfin.twse.com.tw/opendata/t187ap06_L_fh.csv) |
| [上市異業 92001](https://data.gov.tw/dataset/92001) | [t187ap06_L_mim](https://mopsfin.twse.com.tw/opendata/t187ap06_L_mim.csv) |

## 季度資產負債表

2026-12-14 逐筆核對下列政府資料開放平臺目錄，提供機關為金融監督管理委員會證券期貨局。
四份皆採[政府資料開放授權條款第 1 版](https://data.gov.tw/license)。各保留機關、資料集連結與授權聲明。
僅支援私有離線重播，不啟用 collector 或再發布。發行人報表限閱覽與必要核對，未收進圖譜。
[選取欄位及限制](QUARTERLY_STATEMENTS.md#資產負債表)。

| 資料集 | 對應 CSV |
| --- | --- |
| [上市一般業 94831](https://data.gov.tw/dataset/94831) | [t187ap07_L_ci](https://mopsfin.twse.com.tw/opendata/t187ap07_L_ci.csv) |
| [上櫃一般業 91967](https://data.gov.tw/dataset/91967) | [t187ap07_O_ci](https://mopsfin.twse.com.tw/opendata/t187ap07_O_ci.csv) |
| [上市金融業 94829](https://data.gov.tw/dataset/94829) | [t187ap07_L_basi](https://mopsfin.twse.com.tw/opendata/t187ap07_L_basi.csv) |
| [上市保險業 94833](https://data.gov.tw/dataset/94833) | [t187ap07_L_ins](https://mopsfin.twse.com.tw/opendata/t187ap07_L_ins.csv) |

2026-12-15 另逐份核對以下四份資料集。提供機關均為金融監督管理委員會證券期貨局，
採[政府資料開放授權條款第 1 版](https://data.gov.tw/license)。保留提供機關、目錄、
資源與顯名，限私有離線重播。收集器及再發布維持停用。

| 資料集 | 對應 CSV |
| --- | --- |
| [上市證券期貨業 94830](https://data.gov.tw/dataset/94830) | [t187ap07_L_bd](https://mopsfin.twse.com.tw/opendata/t187ap07_L_bd.csv) |
| [上櫃證券期貨業 91966](https://data.gov.tw/dataset/91966) | [t187ap07_O_bd](https://mopsfin.twse.com.tw/opendata/t187ap07_O_bd.csv) |
| [上市金控業 94832](https://data.gov.tw/dataset/94832) | [t187ap07_L_fh](https://mopsfin.twse.com.tw/opendata/t187ap07_L_fh.csv) |
| [上市異業 94834](https://data.gov.tw/dataset/94834) | [t187ap07_L_mim](https://mopsfin.twse.com.tw/opendata/t187ap07_L_mim.csv) |

## 季度現金流量表

2026-12-14 核對[環球晶投資人專區](https://www.sas-globalwafers.com/en/investor/financial-information_en/)。
網站保留權利。僅供本機必要人工核對，未確認 PDF 存檔或再散布權，不啟用收集器。
[私有匯入](QUARTERLY_STATEMENTS.md#現金流量表人工核對)只接受兩個已閱覽的上櫃一般業合併報告與對照版。

| 當期 | 中文主表 | 同發行人英文對照 | 董事會通過日 |
| --- | --- | --- | --- |
| 2025 前九月 | [第 7、7-1 頁](https://www.sas-globalwafers.com/wp-content/uploads/2025/11/GlobalWafers_2025Q3-consolidated-financial-statement_CN.pdf) | [譯本第 7、7-1 頁](https://www.sas-globalwafers.com/wp-content/uploads/2025/11/GlobalWafers_2025Q3-consolidated-financial-statement_EN.pdf) | 2025-11-04 |
| 2026 前九月 | [第 7、7-1 頁](https://www.sas-globalwafers.com/wp-content/uploads/2026/05/GlobalWafers_2026Q3-consolidated-financial-statement_CN.pdf) | [簡明版 PDF 第 3 頁](https://www.sas-globalwafers.com/wp-content/uploads/2026/05/GlobalWafers_2026Q3-concise-financial-statement_EN.pdf) | 2026-11-03 |

兩次董事會通過日見各中文附註第 8 頁。簡明版未在該頁標明合併範圍，以主表認定。
同公司跨語與跨年比較無法證明原件完整或替代獨立來源。發行人 PDF、其他公司及產業均未存入研究庫。

2026-12-17 另依[證交所說明](https://academy.twse.com.tw/page/library/tips/6.html)使用
[財務比較e點通](https://mopsfin.twse.com.tw/)的匯出功能，透過 Playwright 操作畫面取得兩份 Excel，
供[兩期逐欄抽檢](QUARTERLY_STATEMENTS.md#兩期現金流量表的匯出與逐欄抽檢)。操作說明列出 Excel 下載分析用途。
其後查閱[證交所網站使用條款](https://www.twse.com.tw/zh/terms/use.html)第 6、8 節，
下載方式及資料再利用另有約束。未確認這兩份工作簿適用政府資料開放授權，
也未確認以程式操作匯出及長期保留的許可。已停止此方式取件及新增工作簿副本。
使用範圍維持待核，不納入下載清單、模型、公開或再散布。

## 上櫃法人單日明細

2026-12-14 核對[政府資料集 11856](https://data.gov.tw/dataset/11856) 與
[政府資料開放授權條款第 1 版](https://data.gov.tw/license)。提供機關為金融監督管理委員會證券期貨局，
來源為櫃買中心。本次使用政府資料集的 CSV，同目錄指引的 OpenAPI 只作交叉核對。
兩者共用發布上游。手動取得原件見[爬蟲清單](FINANCIAL_CRAWLER.md)，未啟用一般下載器與公開發布。收據、欄位及適用範圍見[上櫃法人](INSTITUTIONAL_TRADING.md)。

2026-12-17 核對[上櫃股票自營商買賣超彙總表 11857](https://data.gov.tw/dataset/11857)，
由金融監督管理委員會證券期貨局提供，櫃買中心發布，適用[政府資料開放授權條款第 1 版](https://data.gov.tw/license)。
僅以手動爬蟲取得目錄所列的買超 CSV，依署名保存原件與收據。目錄指向的同源 API 僅作查核。
[單位查核與差異統計](INSTITUTIONAL_TRADING.md#上櫃自營商彙總表與法人明細對照)不匯入研究庫或發布。

## 融資融券日報

2026-12-14 核對[上櫃 11387](https://data.gov.tw/dataset/11387) 及
[上市 11680](https://data.gov.tw/dataset/11680)。金融監督管理委員會證券期貨局提供，
適用[政府資料開放授權條款第 1 版](https://data.gov.tw/license)。僅取政府目錄所列資源供私有驗收。
兩市均可用[手動爬蟲](FINANCIAL_CRAWLER.md)私有取件，同一發布者的 OpenAPI 僅作對照。
上櫃可匯入 11387 的單日 CSV。2026-12-17 複核上市 11680，檔名僅標示產製日，CSV 未載交易日。
上市須[逐股查證交易日](MARGIN_TRADING.md#上市交易日查證與匯入)才可匯入。
兩者均未開啟公開發布。見[資券操作與尺度](MARGIN_TRADING.md)。

2026-12-17 核對金融監督管理委員會證券期貨局提供的[上櫃融資融券使用率報表 20212](https://data.gov.tw/dataset/20212)
及[上櫃融資融券增減排行表 20213](https://data.gov.tw/dataset/20213)，均列[政府資料開放授權條款第 1 版](https://data.gov.tw/license)。
限目錄指定的融資使用率與增加排行 CSV，供[同源私有核對](MARGIN_TRADING.md#上櫃融資排行與餘額對照)。

2026-12-17 核對金融監督管理委員會證券期貨局提供、證券櫃檯買賣中心發布的
[上櫃股票融券借券賣出餘額 11632](https://data.gov.tw/dataset/11632) 與
[上櫃當日融券賣出與借券賣出成交量值 17249](https://data.gov.tw/dataset/17249)，
均為免費 CSV，依[政府資料開放授權條款第 1 版](https://data.gov.tw/license)保留顯名。
限手動取得政府目錄所列網址，供[同日私有對照](MARGIN_TRADING.md#上櫃融券與借券賣出交叉核對)及備份。
未啟用一般收集器、研究匯入或公開發布。

## 每日重大訊息

2026-12-14 分別核對[上市 18415](https://data.gov.tw/dataset/18415)、
[上櫃 18418](https://data.gov.tw/dataset/18418) 的 MOPS 原始 CSV。提供機關為金融監督管理委員會
證券期貨局，均列[政府資料開放授權條款第 1 版](https://data.gov.tw/license)。
只在私有區保留九欄及審閱證據，不擷取內文引述的外部資料。2026-12-17 核回兩份目錄的 CSV 及條款，僅允許[手動取件](ANNOUNCEMENTS.md#手動取得兩市原件)，一般收集器與發布維持停用。
詳見[公告用途、版本及抽檢](ANNOUNCEMENTS.md)。

### 公司產業分類

[兩市 EPS 季表](INDUSTRY.md) 20756 與 20757 僅取公司和產業文字、季別及出表日。
完整 CSV 與收據只作私有證據。可用[手動爬蟲](INDUSTRY.md#手動取得兩市原件)取件，財務數值未納入研究，一般下載器維持停用。

2026-12-15 核對[集保 TDR 月分析表 58210](https://data.gov.tw/dataset/58210)，
依[來源與使用紀錄](INDUSTRY.md#2026-12-15-主檔與季表覆蓋補驗)私存原件與收據。
只按年月比對證券代號，不將數量、比率或戶數納入研究，不用於模型或公開展示。

### 全市場新聞索引

[證交所索引](NEWS_INDEX.md) 11546 只採標題、連結與日期，保留原件及收據。
[金管會新聞稿](NEWS_INDEX.md#金管會新聞稿-rss) 6040 私存 RSS 原件及收據，僅取識別與索引欄位。
2026-12-17 逐一核對政府目錄的提供者、授權、欄位及下載網址，開放[手動取件](NEWS_INDEX.md#手動取得兩份新聞清單)。
僅用於私有市場索引，保留署名。一般下載器維持停用，不開啟文章網址、連股或進入文字模型。

## 手動擷取私有原件

2026-12-16 逐一核對[爬蟲清單](FINANCIAL_CRAWLER.md)的 20 份目錄、提供者與 CSV 連結。
在上述 16 份季報、上櫃法人和上櫃資券之外，新增
[上市估值 11764](https://data.gov.tw/dataset/11764) 與
[上櫃估值 11373](https://data.gov.tw/dataset/11373)。兩份均由金融監督管理委員會證券期貨局
提供，依[政府資料開放授權條款第 1 版](https://data.gov.tw/license)保留署名。

僅 `local.crawl_financial` 可按編號手動取得這些原件，需同時符合固定網址及
`manual_capture_reviewed_at` 審核紀錄。前述離線限制繼續適用於匯入與研究。
`local.collect_official` 的啟用清單未變。禁止將私有回應、收據或研究資料提交到版本庫。

## 開市日成交佐證

2026-12-17 核對[上市每日市場成交資訊 11672](https://data.gov.tw/dataset/11672)及
[上櫃股票行情 11370](https://data.gov.tw/dataset/11370)的 CSV 連結、成交欄位與授權。
兩份均由金融監督管理委員會證券期貨局提供，依[政府資料開放授權條款第 1 版](https://data.gov.tw/license)保留署名。
限[手動擷取與私有日曆查核](CALENDAR_COVERAGE.md#手動取得兩市開市佐證)，一般下載器及公開發布維持停用。
上櫃日曆佐證不代替 11371 的個股研究行情。

### 鉅額交易日成交量值統計

2026-12-18 分別核對[上市 11756](https://data.gov.tw/dataset/11756)、
[上櫃 17265](https://data.gov.tw/dataset/17265)的提供機關、CSV 連結、七個欄位和
[政府資料開放授權條款第 1 版](https://data.gov.tw/license)。
金融監督管理委員會證券期貨局提供，分由證交所、櫃買中心供檔。
手動擷取保留原件、收據、來源署名及條款連結，限[私有行情核對](MARKET_PRICES.md#手動核對兩市鉅額交易統計)。
交易類別與市場統計不作獨立個股參考，未啟用自動擷取或再發布。

### 上市零股與盤後定價交易

2026-12-23 核對[零股交易行情單 11676](https://data.gov.tw/dataset/11676)、
[盤後定價交易 11678](https://data.gov.tw/dataset/11678)的提供機關、CSV 連結與欄位。
金融監督管理委員會證券期貨局提供，由證交所供檔，依[政府資料開放授權條款第 1 版](https://data.gov.tw/license)
保留署名。限[手動擷取與私有核對](MARKET_PRICES.md#上市零股與盤後定價交易)，未開啟自動取得或再發布。

## 兩市個股日報

2026-12-18 重核[上市 11549](https://data.gov.tw/dataset/11549)
與[上櫃 11371](https://data.gov.tw/dataset/11371)。提供機關為金融監督管理委員會證券期貨局，
目錄標示免費及政府資料開放授權條款第 1 版。原始資源及欄位見[行情文件](MARKET_PRICES.md)。
手動擷取沿用目錄參數順序。上櫃 `se=EW`、`o=data` 的兩種既有排列可供分析重播。
通用下載保持停用，收據只供本機，未核可公開原件或個股資料。

## 歷史資料核對

2026-12-18 核對 FinMind [服務說明](https://finmind.github.io/quickstart/)、
[聲明](https://finmind.github.io/Disclaimer/)與[使用條款](https://finmind.github.io/PrivacyPolicy/)。
本次僅手動查詢免費免登入的 `https://api.finmindtrade.com/api/v4/data`，
留作私有研究核對，不納入政府開放資料登錄或公開再散布。
資訊來源為臺灣證券交易所 TWSE、證券櫃檯買賣中心 TPEx，芬麥數據股份有限公司處理提供。

- [日行情](https://finmind.github.io/tutor/TaiwanMarket/Technical/) 使用 `TaiwanStockPrice`。
- [法人與資券](https://finmind.github.io/tutor/TaiwanMarket/Chip/) 使用
  `TaiwanStockInstitutionalInvestorsBuySell`、`TaiwanStockMarginPurchaseShortSale`。
- [月營收與季報](https://finmind.github.io/tutor/TaiwanMarket/Fundamental/) 使用
  `TaiwanStockMonthRevenue`、`TaiwanStockFinancialStatements`、
  `TaiwanStockBalanceSheet`、`TaiwanStockCashFlowsStatement`。

使用方式見[指定期間的歷史資料擷取](FINANCIAL_CRAWLER.md#指定期間的歷史資料擷取)。
