# 季度公司產業分類

以各市場 EPS 表的「產業別」建立可回查的公司分類文件。原件每列代表一家公司。
`relation_basis=source_reported_industry` 表示來源在該期列出的分類。資料未證明供應鏈、
公司間關係或獨立產業指數，文字相似度也不會改動該欄。

## 來源及使用範圍

| 目錄 | 私有原件與索引 | 摘要、Embedding 與顯示 |
| --- | --- | --- |
| [上市 20756](https://data.gov.tw/dataset/20756) | TWSE，完整 CSV 及收據，採前六欄定位季別、公司與分類 | 自組分類文字及其相似度比較僅供本機私用。沒有文章全文。另見[核准的分類欄位](PUBLIC_NETWORK.md) |
| [上櫃 20757](https://data.gov.tw/dataset/20757) | TPEx，獨立保存 CSV、收據與來源 ID，同樣只解讀前六欄 | 適用該表的私有分類文字與比較。沒有匯入連結文章。另見[核准的分類欄位](PUBLIC_NETWORK.md) |

提供機關為金融監督管理委員會證券期貨局。兩份目錄均明列
[政府資料開放授權條款第 1 版](https://data.gov.tw/license)，保留提供者、顯名聲明、
目錄、資源及授權連結。兩項 registry 均停用一般下載器，使用 `offline_saved_receipt_only`。
數值六欄只隨 CSV 保存，不匯入事實表、文章、摘要或模型，不對 EPS、金額作推論。

## 手動取得兩市原件

```bash
uv run --locked python -m local.crawl_financial --datasets 20756 20757
```

[手動爬蟲](FINANCIAL_CRAWLER.md) 僅取得上述兩個目錄各自指定的 CSV。
打開指令列出的 `report.json`，逐份檢查 `status`。每份成功報告的 `period_end` 是季末，
`report_date` 是出表日，`rows` 是公司列數，`industries` 是去除首尾空白後的相異分類數。
兩市各自核對期別與出表日，不要求同步。混合行情取件時 `--trade-date` 只核行情等日檔，
無法用來指定季度或補抓歷史。下載不會直接更新研究庫。

將 Bash 變數 `batch` 設為此次報告的父目錄。以下示範匯入已確認 `saved` 的上市原件。

```bash
uv run --locked python -m local.industry_import --dataset 20756 \
  --manifest "$batch/20756/manifest.json" --output "$batch/$(basename "$batch")-20756.json"
```

上櫃須將三處編號改為 20757。跨批次一併備份時，請將每份原件和同目錄收據
完整複製到各自名稱唯一的目錄，再分別傳給 `--raw`。保留原始檔名和內容。

2026-12-17 在 WSL2 取得兩市 2026 年第三季季表。與 12 月 14 日的原件相比，
出表日及雜湊改變，上市 1,088 家、上櫃 900 家的代號、公司全名、分類及列號均不變。
兩市各分類抽一家公司，共 60 家，分庫驗證原觀察、新觀察、重送及早截止，
圖譜的來源雜湊與對應原件相符。兩份封存還原各 158 檔、142 檔，八版稽核通過。
相同季度的兩次出表仍缺另季資料、同期獨立對照與正式修訂通知。

## 操作

依[單日收據格式](INSTITUTIONAL_TRADING.md#單日收據與操作)，每個目錄有一份
`manifest.json` 和同目錄 `20756.response` 或 `20757.response`。每份收據只登記該市場
的完整原件。收據所列目錄和資源須符合 `local/official_datasets.json`。
以下代號為示意，須換成已存檔兩市各一個實際代號。

```bash
set -e
p=local/private/industry
for dataset in 20756 20757
do
  uv run --locked python -m local.industry_import --dataset "$dataset" \
    --manifest "$p/source$dataset/manifest.json" --output "$p/$dataset.json"
done
uv run --locked python -m local.research --input "$p/20756.json" --symbols 1000 \
  --history-db "$p/ledger.db" --output-root "$p/runs" --analysis none
uv run --locked python -m local.research --input "$p/20757.json" --symbols 1000 2000 \
  --history-db "$p/ledger.db" --output-root "$p/runs" --analysis none
uv run --locked python -m local.bundle_audit --root "$p/runs"
uv run --locked python -m local.portable_backup create --ledger "$p/ledger.db" \
  --runs "$p/runs" --input "$p/20756.json" --input "$p/20757.json" \
  --raw "$p/source20756" --raw "$p/source20757" --output "$p/backup"
uv run --locked python -m local.portable_backup verify --bundle "$p/backup"
uv run --locked python -m local.portable_backup restore --bundle "$p/backup" --destination "$p/restored"
uv run --locked python -m local.bundle_audit --root "$p/restored/runs"
```

## 時間、版本與限制

固定十二欄，CSV 引號內換行屬同一筆，表頭為第一筆。出表日期採民國七碼、
年度三碼及季別 1 到 4，同表同季同出表日。四位數公司代號不得重複，名稱與產業不得空白。
同次產表的名稱和分類保留在 `industry_report`，公司主檔可優先提供股票節點的名稱與產業代碼。
節點與文件分別附「公司代號」與「產業別」的原件 SHA256、列號與欄位。

期末日和出表日各自保存。原表缺少發布時刻，`published_at` 相容欄取取得時間並標記
`availability_basis=observed_at_retrieval_not_original_publication`。回讀還須滿足實際登錄時間。
文件 ID 由市場來源、代號與期末組成，各期保留。相同輸入可重送，後續原件使用另一份目錄和輸出。
同源同時不同原件會停止。已登錄的同一期依取得時間選版，舊觀察可由 `--known-at` 回查，
下一表少列不視為撤回。明示撤回及公司代號歷史歸屬仍須另有證據。

每次正規化和登錄都含整份 CSV 及收據。適用的研究版本封存於
`industry/<sha256>.json`，稽核重建分類、來源、可見連結和欄位。混庫若同時有非日報主檔，
股票來源優先順序的完整驗證仍需主檔原件和 ledger。沿用每份 32 MiB、
重播 128 MiB 及既有整組備份上限。保留可信原始雜湊，另見[整組還原](OPERATIONS.md#私有研究整組備份與還原)。

## 2026-12-14 WSL2 驗收

兩市當日出表，民國 115 年第三季。上市 1,088 列、32 個分類，上櫃 900 列、28 個分類。
完整正規化檔逐列核對代號、名稱、期間、產業、時間、原件雜湊及欄位定位。
使用同期保存的[上市公司主檔](https://data.gov.tw/dataset/18419)與
[上櫃公司主檔](https://data.gov.tw/dataset/25036)核對，季表每筆代號與全名均相符。
每市有對應的主檔產業碼在此次各對一個分類。上市主檔另有十家缺季表列，未補值。
這些對照來自同一上游，不能推定其他季度的代碼或證明獨立分類。

每市場每類抽一家公司共 60 家，以 `--analysis none` 跑私有研究。先上市、再加上櫃，
各重送一次，兩份快照、四版。核回 SQLite 的文字與股票對應和圖上的產業出處。
整組備份 214 檔、211 引用，還原後四版均有效。使用者名單仍暫緩。
[其他期別、獨立分類及實際通知](../.scratch/m3-evidence-sources/issues/15-industry-samples.md)尚待驗收。

## 2026-12-15 主檔與季表覆蓋補驗

重讀 12 月 14 日保存的兩市原件，依收據的資源網址與 SHA256 核回。
上櫃主檔實際使用 25036 的 `t187ap03_O.csv`，原文件誤連至上市月營收 18420。
兩市主檔和季表分別以「公司代號」原字串建立索引，確認無重複，逐列核對全名。
用主檔「上市日期」或「上櫃日期」與 2026 年 9 月 30 日比較。

| 市場 | 主檔 | 季表 | 主檔有而季表缺列 | 缺列且季末後才掛牌 | 有列且季末後才掛牌 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 上市 | 1,098 | 1,088 | 10 | 0 | 4 |
| 上櫃 | 900 | 900 | 0 | 0 | 9 |

上市缺列的十個代號正好是主檔「產業別」為 `91` 的全部代號。
另以[集中保管 TDR 月分析表 58210](https://data.gov.tw/dataset/58210)
的[集保 CSV](https://opendata.tdcc.com.tw/getOD.ashx?id=2-44) 核對。
提供機關為金融監督管理委員會證券期貨局，2026-12-15 查核
[政府資料開放授權條款第 1 版](https://data.gov.tw/license)，限本次私有名單核對。
將「資料年月」及「證券代號」去除首尾空白，保留完整代號，包含六位數代號。
2026 年 11 月的 11 個不同代號中，十個對應上述缺列，一個未見於 12 月上市主檔。

上市主檔、季度表和集保月表的時點與用途不同。不能據此斷定季表排除規則、判定未見代號已下市，
或以集保資料證明季末產業分類。未新增自動下載、研究輸入、代號篩選或補值。

## 公司主檔與財報混庫

股票節點的名稱、產業碼與出處優先採用截止時可見的公司主檔。
同市場較晚取得的損益表、資產負債表和現金流筆記仍提供文件和數值，
不以其簡式股票列覆蓋主檔。季報股票列只接受匯入器的 `stock_id`、`ticker`、`market` 和 `name`，
不得另帶來源或產業欄。季報屬另一市場時，不沿用先前市場的主檔。
這項選擇不提供跨市場代號沿革。同一代號的主檔與季報若觀察時間相同、
來源市場卻不同，即使同名也拒絕登錄。舊庫在兩份矛盾資料都可見時停止重播，
不改寫已保存的版本。
判斷公司身分先後時，使用公司收據的 `retrieved_at`，舊格式缺收據才沿用批次觀察時間。
舊格式指完全省略 `source_snapshots`。若提供清單，其中的公司來源必須與宣告的公司來源一致。
公司收據明列來源卻缺時間、同來源重複或時間晚於批次時拒收。
月營收較晚到件不推遲主檔的身分排序。原有的同批次時刻衝突檢查仍適用。
同一時刻相符的四欄簡式股票列與主檔先合併，保留主檔，再依取得時間處理之後的季報。
若期間另有無來源的四欄股票列，僅在代碼、識別碼、市場與名稱皆相符時保留先前主檔。
後續不同身分仍依觀察更新，不跨市場補回先前主檔。
整批資料觀察時間與本機首次登錄時間均須符合截止，重新產生圖時才套用此規則。

### 兩市核對方法

2026-12-17 在 WSL 用 12 月 14 日的公司主檔、月營收及產業季表，
搭配 12 月 16 日取得的[十六份第三季財報](QUARTERLY_STATEMENTS.md)。

1. 按市場、年度、季別及代號核對。各市場分別合併損益表各業名單、資產負債表各業名單，
   檢查同表別有無重複代號。兩種表別的代號集合各自與產業季表相同，上市 1,088 家、上櫃 900 家。
   產業季表的「公司名稱」逐列符合主檔「公司名稱」，兩種財報的同名欄則符合主檔「公司簡稱」。
   這三張季表均未列入上述上市十家。資料來自相同上游，仍缺編表範圍的正式說明。
2. 各市場選一檔同時有月營收及一般業兩表的公司。用 `local.official_import`、
   `local.industry_import` 和 `local.quarterly_import` 各產生獨立輸入。
   以 `local.research --analysis none` 共用新歷史庫，逐版執行 `local.bundle_audit`。
3. 上市依序登錄公司與月營收、產業、損益、資產負債。上櫃先登錄資產負債，
   再加入公司與月營收、產業及損益。以 `--known-at` 重播第一、五版，
   確認上櫃主檔不會提前出現。重送上市資產負債表，兩檔共 26 筆事實與第八版相同。
4. 逐版核對圖譜和 SQLite 股票名稱、產業碼，另查節點來源、產業文件及各項數值。
   用 `local.portable_backup` 帶入八份輸入和原件，建立、驗證、還原，再稽核十一版。
   結果見 [M3-24](../.scratch/m3-evidence-sources/issues/24-company-identity.md)。
