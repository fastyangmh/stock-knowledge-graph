# 季度財報私有匯入

`local.quarterly_import` 離線重讀私有原件。依 [逐資料集核對紀錄](DATA_SOURCES.md#季度綜合損益表) 及明確代號選取。
更換原件、選取範圍或抽檢紀錄時，輸出新檔並保留舊版。

## 綜合損益表

| 市場與產業 | 政府資料集 | 選取欄位 |
| --- | --- | --- |
| 上市一般業 | 91998 | 營業收入、營業利益、本期淨利、基本每股盈餘 |
| 上櫃一般業 | 94853 | 與上市一般業相同，另用上櫃原件 |
| 上市金融業 | 91995 | 利息淨收益、本期稅後淨利、基本每股盈餘 |
| 上市保險業 | 92000 | 保險服務結果、本期淨利、基本每股盈餘 |

## 資產負債表

[四份資料集](DATA_SOURCES.md#季度資產負債表) 各自讀取資產總計、負債總計、權益總計、
歸屬於母公司業主之權益合計與每股參考淨值。權益總計與母公司權益分欄，即使數值相同也不合併。
每股參考淨值使用來源欄，缺值不自行推算。

| 市場與產業 | 政府資料集 | 另選欄位 |
| --- | --- | --- |
| 上市一般業 | 94831 | 流動資產 |
| 上櫃一般業 | 91967 | 流動資產 |
| 上市金融業 | 94829 | 貼現及放款－淨額 |
| 上市保險業 | 94833 | 保險合約資產 |

季末存量的 `report_basis` 固定為 `point_in_time`，未核對金額、核對不符以及手工更正也要保留。
核對表須用同一天的金額欄，不能用百分比、比較期間或流量。
未核對時不推定單位、幣別與合併範圍。

## 共用匯入方式

按曆季解讀民國年度與季別。未支援非曆年、上櫃金融／保險及其他未列產業。
檢查全檔標頭集合、日期及期別，選中公司的數值另行解析。缺少公司不推斷撤回。
空字串、`-`、`--`、`N/A` 為明示缺值，保留原欄名、去除首尾空白的來源字串與資料列序號。序號從 1 開始，排除標頭與全空列，精確 bytes 留在私有原件。
同來源同公司同期間已有數值時，後續明示缺值可取代舊欄位。初次全缺不計為財務樣本。
同來源同時觀察到不同原件時停止，人工查證後再使用新版本。

以損益表為例。資產負債表改用對應 ID、原件及審閱檔，另選新輸出路徑。
每份原件存為 `<資料集 ID>.response`。同目錄的 `manifest.json` 為 UTF-8 陣列，
每個使用的 ID 必須有唯一成功紀錄。整數 `id`、`bytes`、`exit`（0），
字串 `catalog`、`url`（與 registry 一致）、`status`（"200"）、含時區的 `received_at`
及原始 `sha256`。重讀舊檔沿用原取得時間。未核對時省略 `--review`。

```bash
p=local/private/income
uv run --locked python -m local.quarterly_import --manifest "$p/manifest.json" \
  --dataset 91998 --symbols 2454 --review "$p/91998-review.json" --output "$p/91998.json"
uv run --locked python -m local.research --input "$p/91998.json" --symbols 2454 \
  --history-db "$p/ledger.db" --output-root "$p/runs" --analysis none --max-information-nodes 0
uv run --locked python -m local.bundle_audit --root "$p/runs"
```

## 獨立抽檢

人工確認同一發行人、期間、合併或個別範圍及對應欄位。程式不下載審閱 URL，網址檢查無法代替人工確認來源獨立性。
下例為虛構資料，須替換為實際原件的 SHA256 與審閱紀錄。

```json
{
  "schema_version": "quarterly-review-v1", "dataset": 91998,
  "raw_sha256": "<原始 CSV 的 SHA256>", "reviewed_at": "2020-11-12T02:00:00Z",
  "rows": [{
    "stock_id": "TW:1234", "period_end": "2020-09-30", "source_field": "營業收入",
    "raw_unit": "TWD_thousands", "reference_unit": "TWD_millions", "reference_value": "1.234",
    "report_basis": "cumulative", "statement_scope": "consolidated",
    "reference_url": "https://issuer.example/report.pdf", "locator": "第 5 頁，前九月合併營收"
  }]
}
```

- `reference_value` 用十進位字串。金額尺度採 `TWD`、`TWD_thousands`、`TWD_millions`，每股採 `TWD_per_share`。按倍率精確比對，零容差。損益表期間採 `cumulative` 或 `single_period`，範圍採 `consolidated` 或 `separate`。不換算單季值。
- `issuer_review.status` 為 `equal` 才採用核實定義。未比對及 `value_mismatch` 保留來源數值與 `source_reported`，不算抽檢成功。審閱時間決定該欄可得時間，原始取得時間決定修訂排序，ledger 另記首次登錄。原截止重播不提前套用後來核對的結果。
- [整組備份](OPERATIONS.md#私有研究整組備份與還原) 時，原件和審閱檔列入 `--raw`，每份輸入各用一次 `--input`。
- 明示缺值的版本可作為同一欄位後續更正的父證據。資產負債表通知須完整沿用目標的來源物件，包含市場、產業與報表。損益表仍可用 `source_id`、`provider`、`url` 三欄通知，若附上市場、產業或表別，須與資料集一致。替代列若提供 `measure`，必須與指標映射一致。選填的 `source_year`、`source_quarter` 及 `period_end_basis` 必須與通知目標的曆季期末一致。手工更正及重新發布的替代列沒有完整的新 CSV 審閱證據，使用 `source_reported`，不可沿用舊版 `issuer_review` 或已確認定義。以更正通知及父版本追溯來源，替代列省略 `raw_sha256`、`source_record`、`source_report_date` 與 `source_field`。新原件與核對紀錄須分開留存。
