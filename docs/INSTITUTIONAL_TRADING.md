# 上櫃三大法人買賣明細的私有匯入

## 來源與範圍

僅支援[政府資料開放平臺資料集 11856](https://data.gov.tw/dataset/11856) 的單日 CSV。
提供機關為金融監督管理委員會證券期貨局，來源為證券櫃檯買賣中心。
依[政府資料開放授權條款第 1 版](https://data.gov.tw/license)保留顯名。
[櫃買中心使用條款](https://www.tpex.org.tw/zh-tw/gtsm_disclaimer.html?l=zh-tw)對已授權政府平臺的資料有例外。
本次只取目錄所列資源及同資料集 OpenAPI 對照。registry 採 `offline_saved_receipt_only`，
下載器停用，未授權發布。此資料集不分產業。其他商品、日期及其他資源須另驗。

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
