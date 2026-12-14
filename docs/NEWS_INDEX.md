# 私有全市場新聞索引

## 證交所新聞

[政府目錄 11546](https://data.gov.tw/dataset/11546) 的提供機關為金融監督管理委員會證券期貨局。
[政府資料開放授權條款第 1 版](https://data.gov.tw/license)及
[證交所使用條款](https://www.twse.com.tw/zh/terms/use.html)的開放資料例外適用於目錄列出的三欄清單。
保留目錄、原始資源、顯名、提供者及授權連結。使用範圍記為 `private_metadata_index_only`。

| 資料 | 本機私有使用 | 排除範圍 |
| --- | --- | --- |
| 原始 CSV 及收據 | 原件保存、校驗、歷史版本及還原 | 下載器維持停用，未核准公開發布 |
| 標題、網址、日期 | 原題純文字、發布日、連結及列號供檢索 | 不連股、不摘要、不做 Embedding 或提醒、不加入公開圖 |
| 連結指向的文章及附件 | 本票未存取 | 全文、摘錄、模型衍生和顯示均須另查 |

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

## 版本與稽核

只讀固定三欄 UTF-8 CSV，表頭為第 1 列。確認民國七碼日期不晚於臺北取得日。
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

臺北 19 時 30 分取得 814 筆，814 個相異連結、808 個相異標題。
19 時 34 分依目錄所列 [OpenAPI](https://openapi.twse.com.tw/) 另取同名清單。
810 筆的標題、連結和日期全部相符，最晚日期 12 月 11 日。
CSV 多出的四筆均為 12 月 14 日。只記兩次觀察的差異，原因未查明，屬同源對照。

逐筆核回原件和正規化索引。在同一私有庫，以上市季度分類兩家公司驗證有無新聞的截止、
重送及回讀。五版有效，整組還原 46 檔、43 引用。合成案例另驗同時衝突、缺列與晚到。
[跨期與獨立佐證](../.scratch/m3-evidence-sources/issues/17-news-samples.md)仍待原件。
