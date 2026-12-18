# M3-26 兩市個股日報爬蟲與盤後分析收據

**Status:** resolved

**Blocked by:** 無，基準 `348e84151b2d7d778cd5343a7009c5989bd912af`。

**Parent:** [P1-01](../../../docs/DEVELOPMENT_BACKLOG.md#p1-01正式來源全檔驗收最高資料優先)，支援 REL-01。

依使用者要求爬蟲取得盤後行情。沿用[個股日報欄位契約](../../../docs/MARKET_PRICES.md)
及 `daily_analysis` 的開收比較範圍，維持私有驗算。

- [x] CLI 手動指定政府目錄 11549、11371，限固定網址及核對過的資源。
  保留既有通用下載器停用設定。將原始 CSV 與單份收據交給分析 CLI 直接重播。
- [x] 逐檔檢查全檔日期、列寬與重複代號，四位數代號沿用既有解析和缺價規則。
  同批日報須同交易日。錯日、未來日期、破損檔不保存，已成功的獨立原件保留。
- [x] 合成回應測試 CLI、檔案、重播和錯誤路徑。WSL 實抓兩市，核對 SHA-256、
  列數與當日開收統計，重跑私有分析。收件時間不替代交易日期。
  無法證明上游獨立尺度、當日供應時刻或未到件的盤後數值。不開排程或發布。

## 驗收記錄

WSL2、Python 3.11.14。2026-12-18 上午執行[同批擷取與分析](../../../docs/FINANCIAL_CRAWLER.md#兩市個股日報與盤後分析)。
未指定日期時兩份交易日均為前一日，原件共 2,423 列。核對收據位元組數與 SHA-256，
逐檔獨立重算開收統計，與批次及預覽一致，退出碼均為 0。另指定 12 月 18 日，
兩份皆為 `unexpected_trade_date`，退出碼 2，沒有寫入原件。當日盤後仍須再抓。
`uv run --locked python -m pytest -q local/tests/test_crawl_financial.py local/tests/test_daily_analysis.py local/tests/test_market_prices.py`
通過 128 項測試和 285 個子測試，退出碼 0。
