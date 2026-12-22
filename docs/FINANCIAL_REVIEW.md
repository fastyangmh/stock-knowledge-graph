# 財務資料抽檢與數值比對

[文件中心](README.md) · [資料來源](DATA_SOURCES.md) · [歷史版本稽核](RESEARCH_HISTORY.md)

## 本工具做什麼

`local.financial_review`比較兩份**分別準備的正規化金融快照**，產生逐股票／指標／期別差異與來源證據。它不自動認定其中一份是真的，不下載財報，不改寫SQLite，也不把抽檢當成完整財務審計。

`--reference`可由研究者將合法取得的官方公告／財報獨立對照整理為既有normalized JSON契約。它不是要求把目前待確認的官方季報API當成已驗收的來源，也不會從PDF自動辨識數字。

## 指令

```bash
uv run --locked python -m local.financial_review \
  --input local/private/normalized-watchlist.json \
  --reference local/private/independent-reference.json \
  --symbols 2330 2317 \
  --output local/private/financial-review.json
```

代碼只是參數格式示例，不是成分股證明或投資建議。兩份檔案均須符合既有`research_history.validate_payload`契約，包含stocks、sources、financial_metrics與metadata.observed_at；每筆指標需要source_id及available_at。只檢查指定股票，未指定範圍不能宣稱已抽檢。

## 比對規則

配對鍵是`stock_id,metric,period_end,period_type`。不同期別不湊在一起；同鍵有多來源時標記ambiguous_sources，不自行取平均或挑數值。

- **單位與幣別**：字串必須一致，金額必須有已確認的 currency。不在抽檢階段換算幣別、元／千元；`source_reported`、空值或unknown即使數字相同，也列為unit_unverified。
- **月／季度／年度定義**：需要`statement_scope`（consolidated或separate）與`report_basis`（single_period、cumulative或point_in_time）。不同合併範圍、累計／單期不得直接比較；缺欄位標記statement_definition_unverified。
- **數值精度**：使用Decimal比較已提供的數值，不用二進位浮點相減製造誤差；但無法還原上游曾經丟掉的精度。
- **容許誤差**：預設絕對與相對誤差均為0。選用`--absolute-tolerance`與`--relative-tolerance`時，門檻與公式會寫入報告；相對值以小數比例表示（0.01 = 1%），不是百分點。

公式：`abs(input-reference) <= max(absolute, relative * max(abs(input), abs(reference)))`。

## 結果分類

`equal`／`within_tolerance`表示在**已宣告相同定義**下數值相符；`value_mismatch`表示超過設定差距。其餘包含缺資料、來源不唯一、單位或幣別不一致、報表定義不明或不同等，不視為自動通過。

報告保留兩側數值、資料時間、來源URL、正規化內容及原始輸入bytes的SHA256。若某指定股票在兩檔都沒有金融紀錄，明確列入stocks_without_financial_records，不能用「比較0筆」冒充成功。

Exit code：**0** = 指定範圍都相符；**2** = 報告已生成但仍需人工審閱；其他非0／exception = 檔案或設定有錯。輸出必須在私有路徑，禁止覆寫任一來源；預設最多20,000個比較鍵，超限停止。

## 現金流量表的期間與時點

[現金流量表六個指標](QUARTERLY_STATEMENTS.md#現金流量表人工核對)另比對 `period_start` 與 `instant_date`。
兩者都會列在報告的兩側資料中。原本的期末配對鍵、單位、版本、合併範圍與基準檢查維持不變。

- 起日必須是有效的 YYYY-MM-DD 且不能晚於期末。期初和期末餘額的 `report_basis` 須為
  `point_in_time`，並提供有效的時點。其餘四種流量沿用此格式的 `cumulative` 累計定義，時點欄須省略或為 `null`。
  六個指標都屬金額。沿用季度金額單位 `TWD`、`TWD_thousands`、`TWD_millions`，
  幣別須為 `TWD`。兩側倍率不同不換算。比率、每股等不適用單位均列為 `unit_unverified`。
- 已知的報表範圍或基準若兩側不同，優先列為 `statement_definition_mismatch`。
  一致後才核對指標定義。每側若宣告 `issuer-cashflow-notes-v1` 或沿用筆記來源識別碼，
  其來源識別碼須對應該公司和期末，且須符合該版
  已核對的公司及季末、當年 1 月 1 日起算、合併季報與新臺幣千元。其他版本保留明示起日。
  宣告該筆記匯入器的快照，各現金流列版本也必須一致。沿用筆記來源識別碼另行正規化時，
  必須明示比對版本。違反上述版本條件列為 `normalization_version_mismatch`。抽檢不查證筆記真偽。
- 日期缺漏、格式無效、基準與指標矛盾或不符上述筆記定義時，標為 `statement_definition_unverified`。
  雙方日期格式有效但起日或餘額時點不同，標為 `statement_definition_mismatch`。
  若雙方填了相同時點，仍須核對期初等於起日、期末等於期末日，否則列為未驗證。
- 未通過定義核對時不計算數值差額，CLI 退出 2。設定容差無法讓這些紀錄通過。
  其他指標沿用既有檢查。歷史報告不會被更新，舊抽檢如需確認日期應用原輸入重新執行。

## 還沒完成的部分

此工具完成的是獨立抽檢的工程入口，**不是季度／年度財報API全量介接**。真實欄位、金額倍率、最新修訂與公告時間仍要以對應官方文件核對，並保存實際取得的快照。比對結果不能重建從未保存的歷史修訂，也不構成回測或投資有效性證明。

## 有證據的月營收單位版本（2026-11-17）

`official_import --unit-evidence <private.json>` 可選用 `official-monthly-twd-v1`。

月營收換算前會排除明指[新聞索引](NEWS_INDEX.md#單位佐證)的佐證。拒絕時不改寫原輸出。
預設匯入仍保留 `source_reported`；此選項只轉換 manifest 明列的來源、股票及月份。
每個決策綁定被測 CSV 的 SHA256，並要求可重讀且 SHA256 相符的獨立參考 bytes、
HTTPS URL 與定位文字。與被測 CSV 相同的 bytes 會被拒絕。參考是人工核對的主張，雜湊不會自動證明金融正確性。

```json
{
  "schema_version": "financial-unit-evidence-1.0",
  "normalization_version": "official-monthly-twd-v1",
  "decisions": [{
    "source_id": "twse_monthly_revenue",
    "stock_id": "TW:1000",
    "period_end": "2026-10-31",
    "raw_snapshot_sha256": "<被核對原始CSV的64位SHA256>",
    "raw_unit": "TWD_thousands",
    "currency": "TWD",
    "statement_scope": "consolidated",
    "report_basis": "single_period",
    "references": [{
      "path": "independent-statement.pdf",
      "sha256": "<參考檔案的64位SHA256>",
      "url": "https://example.org/independent-statement.pdf",
      "locator": "頁碼、表名、公司與月份；此例為格式示意"
    }]
  }]
}
```

參考路徑相對 manifest，不能跳出其目錄；manifest 與參考總讀取預算 32 MiB，
最多 1,000 個決策、每個最多 10 個參考。不接受重複、未使用、錯誤 raw hash、
不支援的版本／幣別／尺度／期間，缺證據不換算。公司無子公司時官方採個別申報，
所以不得把整個市場預設為 consolidated。

金額要求來源為精確整數仟元，轉成整數元（`unit=TWD`、`currency=TWD`），
增率保留 percent 及原數字。每筆保留 `raw_value`、`raw_unit`、
`normalization_version`、倍率、raw CSV hash、manifest hash 與參考定位；
raw bytes 不改寫。`statement_scope` 與 `consolidation`、`report_basis` 與
`value_basis` 一一對應；兩名稱同時出現卻不同時，驗證／抽檢／研究即拒絕。

**同一來源變更版本時，遷移採獨立 ledger 與輸出目錄。**
`record_snapshot` 按每份輸入列出的 `source_id` 比對 `metadata.normalization_version`。
上市及上櫃月營收額外共用一項版本政策，舊版無版本與 `official-monthly-twd-v1` 不能混用，
即使分兩個市場登錄亦然。一般輸入的同一來源還要保持 `adapter_version` 一致。
來源修訂通知保留目標的單位版本，通知本身不代表原始轉換器版本。
沒有共用來源或共同版本政策的資料可獨立登錄，包含[月營收與季度三表](QUARTERLY_STATEMENTS.md#共用研究歷史)。

採用月營收換算的官方批次至少須有一筆核對決策。未核對的其他列維持原尺度。
登錄時按數值列核對版本、原件與決策檔雜湊、原始及輸出單位、倍率、幣別、範圍與期間基準。
官方月營收列須指向月營收來源，期間用曆月末。每個正規化輸入保留其轉換器原本的範圍，
按檔分批登錄。同份輸入、來源、公司與月份的金額和增率須共用核對範圍與參考定位。未核對列只保留
`source_reported` 金額或 `percent` 增率，不附推測的幣別與報表範圍。整批檢查限新登錄，
`financial_review` 仍可抽取單獨未核對列。
一般輸入中，股票若標示上市或上櫃公司基本資料來源，須在本批次宣告來源。
月營收批次附收據時，核對收據來源集合、最晚取得時間與批次觀察時間，以及月營收文件與數值列
的可得時間與該來源取得時間。舊式未換算且無收據的輸入無法執行收據核對。
一般輸入的已核對列還須保留轉換器產出的同來源、同公司、同月文件及識別碼，
同一份來源的已核對列限單一月份。正式撤回不要求另附換算列。登錄僅核對輸入內部的一致性，原始證據仍須透過
`official_import --unit-evidence` 重新讀取核對。
使用新 `--history-db`、`--output-root` 重新產生研究；不要更改 observed_at 或
available_at 來迴避同時衝突，不修改原 ledger 或 bundle。
新版本記錄原擷取時間，本地首次登錄時間仍為現在，不能倒填為早已知道。

抽檢 `financial-review-1.1` 對金額要求已知幣別，對月／季／年都要求已知 scope/basis；
缺失或 unknown 定義不通過。兩側 normalization_version 必須相同，包含一側缺失的情況；
獨立 reference 只有在確實整理成同一定義時才可標同版，逐筆來源 hash 不充當版本鍵。
事件分析與營收趨勢提醒同樣區分版本／scope/basis，未知幣別金額不可計算。

### 容差必須按指標拆分

CLI 的絕對容差適用該次全部比較列。金額及百分比分別準備僅含對應 financial_metrics
的 input/reference，分次執行；不可用 500,000 元容差同時接受錯誤增率。
預設 0 的報告先保存；有顯示精度證據後才另產生容差報告，不覆蓋原差異。
