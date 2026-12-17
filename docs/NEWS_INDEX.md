# 私有全市場新聞索引

## 證交所新聞

[政府目錄 11546](https://data.gov.tw/dataset/11546) 的提供機關為金融監督管理委員會證券期貨局。
[政府資料開放授權條款第 1 版](https://data.gov.tw/license)及
[證交所使用條款](https://www.twse.com.tw/zh/terms/use.html)的開放資料例外適用於目錄列出的三欄清單。
保留目錄、原始資源、顯名、提供者及授權連結。使用範圍記為 `private_metadata_index_only`。

| 資料 | 本機私有使用 | 排除範圍 |
| --- | --- | --- |
| 原始 CSV 及收據 | 原件保存、校驗、歷史版本及還原 | 一般下載器維持停用，未核准公開發布 |
| 標題、網址、日期 | 原題純文字、發布日、連結及列號供檢索 | 不連股、不摘要、不做 Embedding 或提醒、不加入公開圖 |
| 連結指向的文章及附件 | 本票未存取 | 全文、摘錄、模型衍生和顯示均須另查 |

## 金管會新聞稿 RSS

[政府目錄 6040](https://data.gov.tw/dataset/6040) 提供金融監督管理委員會的
[新聞稿清單](https://www.fsc.gov.tw/RSS/Messages?serno=201202290009&language=chinese)，適用[政府資料開放授權條款第 1 版](https://data.gov.tw/license)。
保留來源顯名、授權、取得收據及私有原始 XML。一般下載器仍停用。
使用範圍同為 `private_metadata_index_only`。XML 可能包含 HTML 和引文，封存及備份均須維持私有。
研究只保存下列投影，未取用文章及附件，沒有摘要、Embedding、公開展示或自動推論。

- 識別鍵為來源與完整 GUID，`external_id` 保留 XML 解讀後的 GUID 字串。當期 GUID 和 link
  均在 CDATA 中包含字面 `&amp;`。只在 `link` 將分隔符還原一次。文章路徑限定金管會
  `/ch/home.jsp` 的已核對新聞稿格式，要求 `id=96` 和 12 碼 `dataserno` 等欄位。
- 取原題、從 1 起算的 item 序位、三組分類代碼、非空 description 有無及 GMT 發布時間。
  `published_at` 以 UTC 保存。來源樣本均為 GMT 零時，不能據此判斷盤中何時可見。
  重播仍依取得與首次登錄。RSS 和證交所清單各保留截止時最新一份。
- 僅接受當期 UTF-8 XML 宣告、RSS 2.0、單一中文頻道、固定欄位順序及至多 5,000 筆。
  不接受空清單、額外元素或屬性、DTD、實體宣告、處理指令、重複 GUID 或晚於取得的時間。
  來源改版時須先核對格式。單份原件上限 16 MiB，仍適用 32 MiB 正規化限制。
- 保留來源 ID `fsc_news_6040`、目錄編號 `6040`、指定 RSS、新聞列表和新聞稿出處給市場清單。
  個股或單位證據不可冒用這些出處。

## 手動取得兩份新聞清單

```bash
uv run --locked python -m local.crawl_financial --datasets 11546 6040
```

可單獨指定其中一份。每批重新讀取來源登錄，逐份核對資源網址、擷取審核日期、格式、
來源類型及 `private_metadata_index_only` 用途。兩份清單沿用下方離線匯入器的原件檢查與容量限制。
只請求目錄指定的清單，拒絕轉址。清單的發布日不參與混合批次的交易日核對。
收據所列時間代表實際取得時間。

終端會顯示 `report.json` 的位置。成功項目的 `rows` 代表 CSV 標題清單筆數或 RSS 的 item 數，
不包括表頭或頻道資料。失敗時檢查 `reason` 或 `http_status`。例如格式或日期不符會列為
`invalid_csv` 或 `invalid_xml`，MIME 不符會列為 `invalid_receipt`。報告不列標題、文章網址或說明。
檢查各項 `status` 為 `saved` 後，把 `batch` 設為該報告的父目錄。以下各行可獨立執行。

```bash
uv run --locked python -m local.news_import --dataset 11546 \
  --manifest "$batch/11546/manifest.json" --output "$batch-11546.json"
uv run --locked python -m local.news_import --dataset 6040 \
  --manifest "$batch/6040/manifest.json" --output "$batch-6040.json"
```

`batch` 末尾不要加斜線。兩份輸出在批次目錄旁，含原件的 Base64，只能保存在私有區。
依下節登錄研究時改用新輸入路徑。備份可用一次 `--raw "$batch"` 包含兩份原件與收據，
另為各份輸入指定 `--input`。下載本身不會更新研究版本。

## 操作

先依[產業分類操作](INDUSTRY.md#操作)備妥個股觀察。以下沿用已存的上市分類輸入，
在新庫選一個實際代號，`1000` 僅示意。新聞原件依[單份收據格式](INSTITUTIONAL_TRADING.md#單日收據與操作)
備妥 `source11546/manifest.json` 與同目錄 `11546.response`。每次取得另用新目錄，
不同內容或收據使用新輸出檔。全程不要求開啟任何新聞連結。

```bash
set -e
p=local/private/news
base=local/private/industry
uv run --locked python -m local.news_import --dataset 11546 \
  --manifest "$p/source11546/manifest.json" --output "$p/11546.json"
for input in "$base/20756.json" "$p/11546.json"
do
  uv run --locked python -m local.research --input "$input" --symbols 1000 \
    --history-db "$p/ledger.db" --output-root "$p/runs" --analysis none
done
uv run --locked python -m local.bundle_audit --root "$p/runs"
uv run --locked python -m local.portable_backup create --ledger "$p/ledger.db" \
  --runs "$p/runs" --input "$base/20756.json" --input "$p/11546.json" \
  --raw "$base/source20756" --raw "$p/source11546" --output "$p/backup"
uv run --locked python -m local.portable_backup verify --bundle "$p/backup"
uv run --locked python -m local.portable_backup restore --bundle "$p/backup" --destination "$p/restored"
uv run --locked python -m local.bundle_audit --root "$p/restored/runs"
```

金管會收據使用同一結構，`id` 為 6040，`catalog` 與 `url` 須符合當期登錄的完整網址及參數順序。
MIME 為 `text/xml` 或 `application/xml`，可附 `charset=utf-8`。原件為同目錄的 `6040.response`。
接續上例，在另一個目錄建立兩來源的整組備份。

```bash
uv run --locked python -m local.news_import --dataset 6040 \
  --manifest "$p/source6040/manifest.json" --output "$p/6040.json"
uv run --locked python -m local.research --input "$p/6040.json" --symbols 1000 \
  --history-db "$p/ledger.db" --output-root "$p/runs" --analysis none
uv run --locked python -m local.bundle_audit --root "$p/runs"
uv run --locked python -m local.portable_backup create --ledger "$p/ledger.db" \
  --runs "$p/runs" --input "$base/20756.json" --input "$p/11546.json" --input "$p/6040.json" \
  --raw "$base/source20756" --raw "$p/source11546" --raw "$p/source6040" --output "$p/combined"
uv run --locked python -m local.portable_backup verify --bundle "$p/combined"
uv run --locked python -m local.portable_backup restore --bundle "$p/combined" --destination "$p/restored-combined"
uv run --locked python -m local.bundle_audit --root "$p/restored-combined/runs"
```

## 版本與稽核

證交所只讀固定三欄 UTF-8 CSV，表頭為第 1 列。確認民國七碼日期不晚於臺北取得日。
目前只接受 `https://www.twse.com.tw/zh/about/news/news/content.html?` 加上 32 位小寫十六進位字串，
格式若改變即停止。識別鍵使用來源與完整連結。相同標題可有多個連結，同份索引不能重複連結。
無法由發布日得知精確時刻，先前未知的內容不會回填到取得及首次登錄之前。

研究先有選股觀察，才可產生含全市場清單的研究版本。不同選股共用當時可見的市場索引。
`report.json` 的 `quality.news_indexes` 每來源一份，按取得時間保留最新完整清單。
透過 `snapshot_sha256` 對到 `quality.snapshots` 的收據、取得與登錄時間。
舊版可將當版 `known_at` 傳入 `local.research --known-at`。完全相同輸入重送沿用首次登錄。
同源同時收到不同版本會拒絕。舊清單晚到不覆蓋新清單。少列不推定撤回。
新聞不建立個股文件、個股關係、數值事實或文字模型輸入，標題僅代表來源提供的索引。
結構化來源欄位不可把目錄 11546、證交所清單、對應 API 或上述文章網址當作個股或提醒證據。
同庫個股收據 `metadata.source_snapshots[].sha256` 不得重用新聞原件或新聞快照的雜湊。
核對圖節點、提醒和事實的 `input_snapshot_sha256`、`raw_sha256`、已知來源 ID 和出處網址。
新聞 ID 包含 `twse_news_11546` 與目錄編號 `11546`。個股名單的來源也納入檢查。
含單位和發行人審閱的來源，網址比對限於 `url`、`source_url`、`reference_url`、
`resource_url`、`dataset_url`、`link`、`external_id`、`source_id`、`dataset_id` 和修訂
`source_reference`。僅比對已知主機及路徑，不追蹤別名、重新導向或檢查自由文字。舊版自訂輸入若借用這些出處，重新登錄或稽核可能失敗。
須保留舊庫、原件和可讀取原版的程式，另以有佐證的個股來源建立新輸入。

`news/<sha256>.json` 保存當版已知的各份輸入，含原件及收據的 Base64。
單版稽核核對封存原件、來源、清單內容與截止時選擇，拒絕僅含新聞的快照清單。
完整的個股歷史、首次登錄與未列入版本的資料，須透過整組還原另以 ledger 核對。
沿用正規化、重播及版本容量限制。保留可信雜湊及私有原件，以便獨立核回。

## 單位佐證

月營收單位換算和行情單位匯入時，若佐證明指上述新聞來源，會在寫入換算結果或行情庫前停止。
獨立匯入工具沒有研究庫，無法僅由一個未註明來源的雜湊識別新聞。審閱者仍須檢查真實出處及獨立性。

建立研究版本時，會用本次登錄所見的全庫新聞雜湊核對所載入的行情與單位佐證，包含歷史交易日。
衝突會中止寫入並回滾本次登錄。選用舊截止仍只顯示截止前可見的內容。未載入的行情由整組備份另核。
舊行情可單獨讀取。需更正時保留舊庫，另用核對後的佐證與新庫重建。

## 2026-12-14 WSL2 實測

### 證交所 CSV

臺北 19 時 30 分取得 814 筆，814 個相異連結、808 個相異標題。
19 時 34 分依目錄所列 [OpenAPI](https://openapi.twse.com.tw/) 另取同名清單。
810 筆的標題、連結和日期全部相符，最晚日期 12 月 11 日。
CSV 多出的四筆均為 12 月 14 日。只記兩次觀察的差異，原因未查明，屬同源對照。

逐筆核回原件和正規化索引。在同一私有庫，以上市季度分類兩家公司驗證有無新聞的截止、
重送及回讀。五版有效，整組還原 46 檔、43 引用。合成案例另驗同時衝突、缺列與晚到。
[跨期與獨立佐證](../.scratch/m3-evidence-sources/issues/17-news-samples.md)仍待原件。

### 金管會 RSS 與兩來源還原

臺北 21 時 17 分取得 593 個 item、593 個不同 GUID、592 種標題，12 筆沒有 description。
另以 XML DOM 讀取同一份原件，逐筆重建投影並核回私有報告和 SQLite。
依[金管會新聞稿列表](https://www.fsc.gov.tw/ch/home.jsp?id=96&parentpath=0,2)首頁核對，
15 個相交的 `dataserno` 都找到相同原題和相鄰日期。15 筆的列表網址皆未與 RSS 一次解碼後的
網址尾段完全相符。首筆列表用相對路徑並少了 `toolsflag=Y`。未追蹤目的地或推論內容相同。
網站與 RSS 屬同一機關，獨立及跨期佐證仍待取得。

以上市產業分類兩家公司、證交所 814 筆與金管會 593 筆各一份私有原件，
重送、早截止及回讀共九個有效版本。整組還原 84 檔和 80 個引用，核回各版檔案。

## 兩次取得與收據重播

2026-12-15 臺北 05 時 28 分在 WSL2 再取得上述三份清單。逐份核對來源網址、
取得時間、大小及 SHA256。兩次證交所 CSV 的原始位元組完全相同，兩次金管會 RSS 也相同。
證交所同源 API 第二次有 814 筆，逐筆以標題、連結及日期三欄對照，和 CSV 全數相符。
比第一次 API 多出的四筆就是前次僅見於 CSV 的四筆。尚未確認差異成因或各筆首次可見時間。

沿用上節九版與同兩家公司，依[操作](#操作)分別匯入第二次 CSV、RSS，以兩份新收據
各建立一版。再依序重送第二次 CSV、RSS 及第一次 CSV、RSS。最後用 `--known-at`
分別回讀首次兩份已登錄、只更新 CSV、兩份均已更新的截止。每個截止逐一比對兩份索引的
`snapshot_sha256` 及各筆內容。不同收據可分別追溯，相同輸入重送沿用首次登錄。
兩來源都可見時共 1,407 筆，未新增個股文件或數值事實。SQLite 共五份登錄，含產業分類一份。

備份時用 `--input` 和 `--raw` 帶齊五份輸入與各自的原件目錄，目錄名稱分開。
同源 API 僅供比對，不納入研究庫。還原 18 版、185 檔、179 引用，核回各版檔案及原件。
本次只驗證相同內容在不同時間取得的重播。不同內容與正式通知的驗收見
[M3-17](../.scratch/m3-evidence-sources/issues/17-news-samples.md)。

## 第三批清單的增減與歷史截止

2026-12-15 臺北 19 時 37 分在 WSL2 取得兩份清單。核對收據及原件 SHA256，
依[操作](#操作)匯入，另從 CSV 和 XML 逐欄核回索引。以第二次取得為基準，
證交所依完整連結、金管會依原始 GUID 比對。移位只計共同項目，欄位變動排除列號。

| 清單 | 前次 | 本次 | 新增 | 本次缺列 | 移位 | 共同項目欄位變動 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 證交所 CSV | 814 | 816 | 2 | 0 | 814 | 0 |
| 金管會 RSS | 593 | 596 | 4 | 1 | 592 | 0 |

20 時 23 分取得的證交所同源 OpenAPI 與第二次的 JSON 清單相同。按原題、連結與發布日
三欄逐筆比對，814 筆均與本次 CSV 相符，只有 CSV 多出當日的兩筆。兩次取樣時間不同，
未確認原因或各筆首次可見時間。RSS 此次缺列的一筆仍保留於舊版，不能據此判定撤回。

從前次 18 版的整組備份還原至新目錄。先重送第二次 CSV，再依序匯入第三次 CSV 和 RSS，
接著逐份重送三批輸入。只有兩份新收據新增登錄。用 `--known-at` 核對第二批齊備、
只更新 CSV 和第三批齊備的截止，兩份清單合計依序為 1,407、1,409、1,412 筆。
每次均核回兩份索引的雜湊與內容，兩家公司各自只連產業報告，沒有新增數值事實。

SQLite 共七份登錄。備份時帶齊七份輸入與七個原件目錄，驗證並還原 30 版、
341 檔和 333 個引用。逐檔核對各版、輸入和原件。獨立佐證與官方通知仍待補件。

## 舊清單首次晚到

2026-12-17 臺北 15 時 35 分在 WSL2 取得第四批證交所 CSV 和金管會 RSS。
兩份清單與第三批的共同項目，在排除列號後欄位相同。證交所多四筆，
金管會多兩筆、少三筆。少列的項目仍可從第三批原件查到，沒有據此判定撤回。

15 時 36 分取得的同源 OpenAPI 有 819 筆。逐筆核對原題、完整連結及發布日，
第三批 CSV 的 816 筆都在其中，包含上次僅在 CSV 看到的兩筆。
本次 API 的 819 筆均見於第四批 CSV，另有當日一筆僅見於 CSV。
這三次差異的原因與各筆首次可見時間仍待查明。

### 重現補登與截止檢查

從第二批 18 版的整組備份還原到空目錄，使用[匯入及研究指令](#操作)與原先兩家公司。
每份清單各用一個輸入和原件目錄。從第二批最後一版記下兩份清單與截止。
依下表順序登錄。可在每版 `report.json` 核對 `registered_snapshot.inserted`、
`known_at` 與 `quality.news_indexes`，以索引的 `snapshot_sha256` 及完整項目判別可見版本。

| 依序執行的動作 | 新增登錄 | 報告中的 CSV 批次與筆數 | 報告中的 RSS 批次與筆數 |
| --- | --- | --- | --- |
| 重送第二批 CSV | 否 | 第二批 814 | 第二批 593 |
| 匯入第四批 CSV | 是 | 第四批 820 | 第二批 593 |
| 匯入第四批 RSS | 是 | 第四批 820 | 第四批 595 |
| 首次補登第三批 CSV | 是 | 第四批 820 | 第四批 595 |
| 首次補登第三批 RSS | 是 | 第四批 820 | 第四批 595 |

兩份晚到清單都有獨立登錄，重送第三、四批共四份輸入皆沿用原登錄。
用 `--known-at` 回讀第二批齊備、只更新 CSV 和第四批齊備的三個截止，
清單合計依序為 1,407、1,413、1,415 筆。補登後第四批仍可見，歷史截止的內容也不變。
在新增的各版中，兩家公司各自只有產業報告，清單沒有產生數值事實。

SQLite 九份登錄包含一份產業分類及八份清單。備份帶齊九份輸入與各自原件，
驗證並還原 30 版、358 檔和 348 個引用。逐檔核回研究版本、原件及輸入。

## 第五批新聞清單驗收

2026 年 12 月 17 日在 WSL2 以手動爬蟲取得兩份原件。用 CSV 讀者和 XML DOM
分別核回索引及原始定位，再與同日下午第四批比對。以原連結或 GUID 識別，
只在共同項目檢查位置和其他索引欄位。RSS 說明僅檢查有無。

| 來源 | 下午 | 晚間 | 新增 | 未再見到 | 移位 | 其他欄位變動 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 證交所 CSV | 820 | 827 | 7 | 0 | 820 | 0 |
| 金管會 RSS | 595 | 596 | 3 | 2 | 593 | 0 |

臺北時間 22 時 22 分收到 CSV，22 時 23 分另取同源 OpenAPI 核對。API 回應雜湊與下午相同，
819 筆的標題、連結及日期皆可在兩份 CSV 找到。下午僅見於 CSV 的一筆及晚間新增七筆
未見於該次 API。無法據此確定差異成因、首次發布時間或撤回。

在新庫先匯入兩家公司的既有產業資料，再逐批登錄 CSV 和 RSS。
重送下午 CSV 及晚間 RSS，均保留晚間兩份清單。用晚間 RSS 輸入指定下午兩份均已登錄、
以及僅 CSV 已更新的兩個 `--known-at` 截止，分別核回 1,415 和 1,422 筆。
再次重送晚間 CSV，核回 1,423 筆。全程未新增個股文件或數值事實。
整組封存還原後核回 117 檔、108 個引用，十版稽核通過。
