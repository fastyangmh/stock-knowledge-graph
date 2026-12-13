# M1-06 TWSE 行情全檔到私有研究

**Status:** resolved

**Blocked by:** 無

**Parent:** [P1-01](../../../docs/DEVELOPMENT_BACKLOG.md)

基準 `9fa33e47927a3245bc02baf35e400bcef9d1cfe3`。固定端點下載時以預期交易日核對全檔日期，保存原件、欄位與股票覆蓋，再將兩檔所選股票經 SQLite 連結私有研究並稽核。錯誤批次留下失敗收據及舊版，重複輸入與晚到版本沿用既有觀察時間語意。

基準 `uv run --locked python -m local.check` 通過 429 個測試及 163 個子測試。原入口無法透過 `test_cli_stale_full_file_retains_success_and_saves_failure_bytes`；移入實作後 `python -m pytest -q local/tests/test_market_prices.py local/tests/test_market_graph.py` 通過 53 個測試與 52 個子測試。

完整命令與參數見[資料流程](../../../docs/DATA_PIPELINE.md)。來源尺度及交易範圍留待 M1-09 證明。

## 2026-12-13 驗收

macOS arm64、Python 3.11.11，乾淨候選 `bd2c184`。以固定 TWSE 端點執行 `local.market_prices --market twse`，使用原票的兩個明確代碼與 12/11 交易日斷言，搭配經 M1-05 驗收的財務輸入，執行 `local.research --analysis none --alerts` 與 `local.bundle_audit`，三個命令均退出 0。收據、原件及執行紀錄存於 `local/private/market-bd2c184/`。對保存的同份原件傳入不同日期，CLI 依預期失敗；逐次收據與原件的 SHA256 符合，最新行情、資料庫與研究指標相同，舊研究版本 audit 通過。

審查增加逐次成功收據、失敗原件路徑檢查、全檔重複列的分布核對及本機超限片段證據。行情與財務相關測試共 69 個測試、61 個子測試通過。完整 `uv run --locked python -m local.check` 通過 438 個測試與 170 個子測試，退出 0。獨立行情單位抽檢屬 M1-09。
