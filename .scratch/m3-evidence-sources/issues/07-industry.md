# M3-07 兩市季度公司產業分類

**Parent:** [P1-05](../../../docs/DEVELOPMENT_BACKLOG.md#p1-05重大訊息新聞與產業證據)

**Status:** resolved

**Blocked by:** 兩市本季匯入無。其他期別和獨立證據另追。

基準 670b394ec905a487ff641b276d5546e6080f4dbb。參照封存 775e4f0 第 07 票及 P1-05，本票只採用 20756、20757
的發行人與期間、產業文字、出表日期，不解讀六項財務數值。全市場新聞另由 M3-14 處理。

## 驗收與測試邊界

- 私有 CLI 從各自一份原始 CSV 和收據匯入整表。核對欄名、代號、期間、重複列、空值、
  可追溯欄位及錯誤保全。使用範圍分來源記錄。公開示範與下載器不變。
- 研究與 SQLite 按市場、公司與期末保存來源明列的分類，主檔優先，同一時刻矛盾停止。
  測試晚到、重送、改版、截止重播與 audit、整組備份還原。純文字不推定供應鏈或產業指數。
- WSL 兩市原件各自核對完整結構與主檔，區分同源與獨立對照，實跑各市個股私有研究。
  不以合成資料代表市場。無新前端、不驗瀏覽器或正式發布。

## 驗收證據

2026-12-14 WSL2、Python 3.11.14。[操作與兩市實測](../../../docs/INDUSTRY.md)含來源邊界、
欄位定位、重送與還原。各市場每類抽一筆，60 家、四版，兩份整表共 1,988 筆核回原件。
公告、資券、法人與產業四組私有驗收 58 次 CLI 均退出 0。

合成回歸先重現原件改寫、同時矛盾、混合主檔被蓋、缺收據、可見欄位型別與股票分類改寫，以及公告冒用季表分類。
修正後下列焦點測試 329 項和 356 個子測試通過，退出 0。完整驗收和提交另見本票 PR。

```bash
uv run --locked python -m pytest -q --tb=short local/tests/test_financial_units.py local/tests/test_research_history.py local/tests/test_research_facts.py local/tests/test_quarterly_import.py local/tests/test_quarterly_balance.py local/tests/test_portable_backup.py local/tests/test_source_revisions.py local/tests/test_institutional_import.py local/tests/test_bundle_audit.py local/tests/test_research.py local/tests/test_official_sources.py local/tests/test_quarterly_cashflow.py local/tests/test_margin_import.py local/tests/test_announcement_import.py local/tests/test_industry_import.py
uv run --locked python -m local.check
```

[獨立證據及跨期樣本](15-industry-samples.md)另追。
