# M1-06 TWSE 行情全檔到私有研究

**Status:** claimed

**Blocked by:** 無

**Parent:** [P1-01](../../../docs/DEVELOPMENT_BACKLOG.md)

基準 `9fa33e47927a3245bc02baf35e400bcef9d1cfe3`。固定端點下載時以預期交易日核對全檔日期，保存原件、欄位與股票覆蓋，再將兩檔所選股票經 SQLite 連結私有研究並稽核。錯誤批次留下失敗收據及舊版，重複輸入與晚到版本沿用既有觀察時間語意。

基準 `uv run --locked python -m local.check` 通過 429 個測試及 163 個子測試。原入口無法透過 `test_cli_stale_full_file_retains_success_and_saves_failure_bytes`；移入實作後 `python -m pytest -q local/tests/test_market_prices.py local/tests/test_market_graph.py` 通過 53 個測試與 52 個子測試。

完整命令與參數見[資料流程](../../../docs/DATA_PIPELINE.md)。來源尺度及交易範圍留待 M1-09 證明。
