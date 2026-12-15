# 季度公司產業分類

以各市場 EPS 表的「產業別」建立可回查的公司分類文件。原件每列代表一家公司。
`relation_basis=source_reported_industry` 表示來源在該期列出的分類。資料未證明供應鏈、
公司間關係或獨立產業指數，文字相似度也不會改動該欄。

## 來源及使用範圍

| 目錄 | 私有原件與索引 | 摘要、Embedding 與顯示 |
| --- | --- | --- |
| [上市 20756](https://data.gov.tw/dataset/20756) | TWSE，完整 CSV 及收據，採前六欄定位季別、公司與分類 | 自組分類文字及其相似度比較僅供本機私用。沒有文章全文，未核准公開展示 |
| [上櫃 20757](https://data.gov.tw/dataset/20757) | TPEx，獨立保存 CSV、收據與來源 ID，同樣只解讀前六欄 | 適用該表的私有分類文字與比較。沒有匯入連結文章或核准公開展示 |

提供機關為金融監督管理委員會證券期貨局。兩份目錄均明列
[政府資料開放授權條款第 1 版](https://data.gov.tw/license)，保留提供者、顯名聲明、
目錄、資源及授權連結。兩項 registry 均停用下載，使用 `offline_saved_receipt_only`。
數值六欄只隨 CSV 保存，不匯入事實表、文章、摘要或模型，不對 EPS、金額作推論。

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
