# M3-14 私有全市場新聞索引與證交所標題清單

**Parent:** [P1-05](../../../docs/DEVELOPMENT_BACKLOG.md#p1-05重大訊息新聞與產業證據)

**Status:** resolved

**Blocked by:** 已核實本票官方索引範圍。金管會 RSS 另依 P1-05 追蹤。

基準 0dd4b6137eb175eec06307e866f8f51470a20f49。參考封存 775e4f0 M3 第 07 票。限資料集 11546 標題、連結及日期。
先有私有個股觀察，才可登錄全市場清單。文章按來源與連結識別，來源不支持的股票關聯、
標題推論、全文抓取、摘要、Embedding、公開頁面與下載器均排除。

## 驗收與測試邊界

- CLI 單一官方收據與 CSV，逐列核對時間、出處、網址、欄名與唯一鍵。含惡意文字、
  欄位變動、同名異文、重送、空清單、缺原件與錯誤保全測試。
- 實跑研究與 SQLite，報告僅顯示截止時每個來源的最新整份索引，無股票及數值污染。
  舊截止、晚到舊檔、同時衝突、消失及修訂可重播。清單少列不能推定撤回。
  核對來源、檔案定位、版本稽核、整組備份還原。明示撤回需要另有來源通知。
- WSL2 對照實際合法原件。記錄同源、獨立及限制。無前端、瀏覽器或發布變更。

## 驗收證據

2026-12-14 WSL2、Python 3.11.14。[操作及實測](../../../docs/NEWS_INDEX.md)含來源、授權、
重播與還原。814 筆全數核對原件，810 筆核回同源 OpenAPI。新聞 17 次 CLI、產業 16 次
CLI 均退出 0，未開啟文章連結。[同源差異、獨立佐證及跨期原件](17-news-samples.md)另追。

合成回歸修正未驗證的清單、早截止掩蓋同時衝突、清單缺檔、收據缺失、空庫直接登錄、個股及提醒冒用新聞來源
及不合法財務收據相容性。另補舊目錄、名單和單位證據回歸，16 檔 358 項和 408 個子測試通過。
補驗早版圖誤用晚版新聞雜湊和網址控制字元後，新聞及備份兩檔 44 項和 59 個子測試通過，退出 0。
加入未選用的行情單位佐證後，新聞、備份、行情單位三檔 61 項和 79 個子測試通過。
完整驗收和對應提交另見本票 PR。

```bash
uv run --locked python -m pytest -q --tb=short local/tests/test_financial_units.py local/tests/test_research_history.py local/tests/test_research_facts.py local/tests/test_quarterly_import.py local/tests/test_quarterly_balance.py local/tests/test_portable_backup.py local/tests/test_source_revisions.py local/tests/test_institutional_import.py local/tests/test_bundle_audit.py local/tests/test_research.py local/tests/test_official_sources.py local/tests/test_quarterly_cashflow.py local/tests/test_margin_import.py local/tests/test_announcement_import.py local/tests/test_industry_import.py local/tests/test_news_index.py
uv run --locked python -m pytest -q --tb=short local/tests/test_news_index.py local/tests/test_portable_backup.py
uv run --locked python -m pytest -q --tb=short local/tests/test_news_index.py local/tests/test_portable_backup.py local/tests/test_market_unit_review.py
uv run --locked python -m local.check
```
