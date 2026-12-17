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
| 上市證券期貨業 | 91996 | 收益、營業利益、本期淨利、基本每股盈餘 |
| 上櫃證券期貨業 | 94852 | 同四欄，以獨立上櫃原件及收據核對 |
| 上市金控業 | 91999 | 利息淨收益、本期稅後淨利、基本每股盈餘 |
| 上市異業 | 92001 | 收入、本期淨利、基本每股盈餘 |

證券期貨業的收益用 `securities_income`，異業的收入用 `mixed_industry_income`，
一般業營業收入沿用 `revenue`。金控業的利息淨收益與淨收益分欄，只選前者。
[發行人抽檢](../.scratch/m3-evidence-sources/issues/19-income-sectors.md)發現兩市各一筆收益與
財報小計有差異，維持 `value_mismatch` 和 `source_reported`。勿自行重分類、換算或跨業加總。

### 證券期貨業的收益差異與審閱截止

2026-12-17 在 WSL2 核對 91996、94852 各三份原件，出表日為 12 月 15、16、17 日。
兩市各有 3 家、7 家。逐列比對三批 CSV，只有出表日期改變。
每列均符合收益減支出及費用等於營業利益。

沿用[原抽檢](../.scratch/m3-evidence-sources/issues/19-income-sectors.md)的兩家期貨公司，
逐份核回發行人報告雜湊。以第三季合併損益表前九月的金額欄對照 15 日原件。
兩家均有收益差異。將報告的支出及費用小計按絕對值與 CSV 比較，
各家支出差額與該家收益差額的方向及金額一致，營業利益相符。
這項對照只用來定位差異。支出未加入研究指標，不從差額推定欄位組成、重分類或正式更正。

依[共用匯入方式](#共用匯入方式)使用同一個新歷史庫，逐批選取全檔公司，
每批先上市再上櫃，每次研究選已匯入公司的聯集。按下表順序，每匯入一份就保存一版並稽核。
每一列結束時記下最後一版的 `known_at`。相符與不符只計可見的 `issuer_review`，
未審閱欄位不列入兩者。

| 依序執行的動作 | 可見事實 | 相符 | 不符 |
| --- | ---: | ---: | ---: |
| 匯入 15 日兩份原件，先不帶審閱 | 40 | 0 | 0 |
| 用相同兩份原件各帶原審閱重新匯入 | 40 | 6 | 2 |
| 換入 17 日上市原件，不帶審閱 | 40 | 3 | 1 |
| 換入 17 日上櫃原件，不帶審閱 | 40 | 0 | 0 |

接著首次登錄 16 日兩份原件，仍可見 17 日資料。以 `--known-at` 重播表中四個截止，
逐欄核回原件雜湊、列號、值、單位、期間口徑及審閱狀態。兩筆收益不符時保留
`value_mismatch` 和 `source_reported`。換版後審閱消失只表示新原件沒有附審閱，
不能當作差異已解決。最後不指定截止重送 15 日舊輸入，仍可見 17 日資料。

八份登錄及 13 個研究版本經整組備份、驗證與還原，核回 207 檔、247 個引用。
截止時間依本次首次登錄及查詢記錄，沒有將登錄時間回填到出表日。

## 資產負債表

[八份資料集](DATA_SOURCES.md#季度資產負債表) 各自讀取資產總計、負債總計、權益總計、
母公司權益與每股參考淨值。權益總計與母公司權益分欄，即使數值相同也不合併。
每股參考淨值使用來源欄，缺值不自行推算。

| 市場與產業 | 政府資料集 | 另選欄位 |
| --- | --- | --- |
| 上市一般業 | 94831 | 流動資產 |
| 上櫃一般業 | 91967 | 流動資產 |
| 上市金融業 | 94829 | 貼現及放款－淨額 |
| 上市保險業 | 94833 | 保險合約資產 |
| 上市證券期貨業 | 94830 | 流動資產 |
| 上櫃證券期貨業 | 91966 | 流動資產 |
| 上市金控業 | 94832 | 現金及約當現金 |
| 上市異業 | 94834 | 流動資產 |

母公司權益保留各表原欄名。兩市證券期貨業用「歸屬於母公司業主權益合計」，
上市金控業用「歸屬於母公司業主之權益」，其餘五份用「歸屬於母公司業主之權益合計」。
即使選取相同欄位，也會核對各產業完整表頭。

季末存量的 `report_basis` 固定為 `point_in_time`，未核對金額、核對不符以及手工更正也要保留。
核對表須用同一天的金額欄，不能用百分比、比較期間或流量。
未核對時不推定單位、幣別與合併範圍。

### 跨日重播資產負債表

同季財報重新取件時，保留兩批原件和收據。用下方匯入方式分別產生輸入檔，
只對有相符原件雜湊的批次提供 `--review`。即使只有出表日期變動，
也不能把前一份核對紀錄套到另一份原件。

2026-12-17 在 WSL 重播 91966、94830、94832、94834 的第三季資料。

1. 依上述順序匯入 12 月 15 日取得的四份原件及各自的核對表，
   用同一歷史庫逐份產生研究版本，股票以已匯入各組的聯集為準。
   記下第四版 `report.json` 的 `known_at`。
2. 同順序匯入 12 月 17 日取得的四份原件，不帶核對表。
   另記第六、八版的截止時間。兩批 27 家僅出表日期改變，
   各有 161 筆事實與一個缺值。逐份換入後，含相符審閱的事實從 19 筆
   依序降至 15、10、5、0 筆。其餘保留 `source_reported`。
3. 重送已匯入的輸入檔，以 `--known-at` 分別指定三個截止時間。
   在 `research-facts.json` 核回原件雜湊、列號、欄位、值及審閱，
   相符審閱依序為 19、10、0 筆。另不指定截止重送第一份舊輸入，
   仍取到最新四份，歷史庫維持八份快照。

這些截止時間是本次寫入歷史庫後的查詢時間。兩批收件日不能用來回填入庫時間，
出表日期變動也不足以認定來源正式更正。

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

## 現金流量表人工核對

只處理[兩期環球晶資料](DATA_SOURCES.md#季度現金流量表)。按原表當期欄人工記錄，金額用新台幣仟元。
先在本機另存筆記檔案的 SHA256，匯入時提供該值。命令只讀本機，格式參考
[合成案例](../local/tests/test_quarterly_cashflow.py)。

```bash
uv run --locked python -m local.quarterly_cashflow \
  --notes local/private/review.json --sha256 "$NOTE_SHA256" \
  --output local/private/normalized-review.json
```

筆記為 UTF-8 JSON，最多 32 KiB。鍵名與內容如下。

- `schema_version` 固定為 `issuer-cashflow-notes-v1`，`symbol` 為 `6488` 字串，
  `period_end` 為 `2025-09-30` 或 `2026-09-30`。含時區的 `observed_at` 記實際完成核對時間。
  台北日期至少為通過日，不能在未來。發布欄保守使用核對時間，另存董事會日期，實際可得時間還須等到登錄。
- `editions` 依中文、英文順序各有 `url`、`view_sha256`、`retrieved_at`、`context` 與 `cells`。
  個別取得時間須含時區，不早於董事會通過日的台北零時，也不可晚於核對時間。
  使用表列連結。兩份暫閱文件雜湊各為相異的 64 位小寫十六進位字串。程式僅檢查格式與相異性，
  未存 PDF，不能重新驗證頁面內容或確認網址仍提供同版。
- `context` 內的 `period_start` 是當年 1 月 1 日，`period_end` 與外層相同，皆為 YYYY-MM-DD。
  `unit` 為 `TWD_thousands`，`report_basis` 為 `cumulative`，`statement_scope` 為
  `consolidated`。僅 2026 英文簡明版必須填 `not_stated`。
- `cells` 的六個鍵依下表。各有 `locator`（頁、欄與列的定位文字，最多 256 字）
  與 `raw_value`（整數字串，可用千分位、正負號或括號負數，絕對值小於 2 的 53 次方）。
  明示缺值用 `--`、`-` 或 `N/A`。兩版逐欄比對，缺值與零不互換。

| 欄位 | 意義 | 研究基準 |
| --- | --- | --- |
| `operating_cash_flow` | 營業活動淨流量 | 期內累計 |
| `investing_cash_flow` | 投資活動淨流量 | 期內累計 |
| `financing_cash_flow` | 籌資活動淨流量 | 期內累計 |
| `opening_cash_equivalents` | 期初現金及約當現金 | 期初時點 |
| `closing_cash_equivalents` | 期末現金及約當現金 | 期末時點 |
| `net_change_cash_equivalents` | 現金及約當現金淨增減 | 期內累計 |

最後三欄齊全時驗算期初加淨增減等於期末。匯率變動另有影響，三活動合計不能取代淨增減。
每期有獨立來源識別。相同內容重送沿用原登錄，同期同時不同筆記拒收，變更須用新時間與新輸出路徑。
較晚完整筆記可取代前次六欄，包含明示缺值。第一次全缺不建立數值觀察。未支援正式通知。
私有快照、ledger、報告、事實與備份含筆記，請勿填入無關文字或敏感資訊。
稽核由筆記重建完整正規化版本與最新各欄，無法驗證整套私有檔案同時遭改寫的真偽。

## 共用研究歷史

已核對單位的月營收可與季報使用相同的私有研究歷史。各檔採自己的轉換器，
不需將月營收的版本或倍率填入季報。單位政策見[月營收遷移](FINANCIAL_REVIEW.md#有證據的月營收單位版本2026-11-17)。

1. 先用 `local.official_import`、`local.quarterly_import`、`local.quarterly_cashflow`
   各自輸出新檔。若兩市使用不同 registry，分批準備並分開核對月營收單位。
2. 每個檔案各執行一次 `local.research`。首次使用新的 `--history-db` 和 `--output-root`，
   後續沿用兩個路徑。只選已登錄或這次輸入涵蓋的股票。
3. 每版以 `local.bundle_audit --root` 核對。重送同一輸入加 `--known-at` 可驗先前截止。
   舊截止仍檢查即將登錄的版本，重新跑研究時保留各來源首次登錄時間。
   整組備份應包含各份輸入、原始 CSV、收據與可保留的私有核對證據。

```bash
uv run --locked python -m local.research --input "$NORMALIZED" --symbols "$SYMBOL" \
  --history-db local/private/combined/ledger.db --output-root local/private/combined/runs \
  --analysis none --max-information-nodes 0
uv run --locked python -m local.bundle_audit --root local/private/combined/runs
```

同期間同指標的多來源衝突仍須明確調解。月營收單月元、季報累計仟元與未核對尺度分開保留。
同一資料庫中的數值仍受原本定義及可得時間限制。

遇到相同觀察時間的月營收輸入，登錄時比對共同的股票、來源、同可得時間的文件及月營收列。
不同核對決策不可冒充同一時間的同一筆資料，即使當次使用較早截止。股票代碼、市場、名稱及識別碼完全一致，
且一列僅有這四欄、另一列出自上市或上櫃公司基本資料時，重播保留後者。名稱差異仍須人工釐清。

同一月營收鍵或同一月營收文件即使分屬不同批次，仍按各自來源的取得時間檢查同時衝突。
官方月營收文件的來源須與文件識別碼前綴一致。若公司等其他收據把批次觀察時間推遲，
使兩批的先後順序與月營收取得順序相反，停止登錄並保留原收據供人工核對。
正常晚到的較早批次仍可登錄，重播不更換既有排序規則。
