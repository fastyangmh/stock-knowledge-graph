# M1-07 TPEx 行情全檔到私有研究

**Status:** resolved

**Blocked by:** 無

**Parent:** [P1-01](../../../docs/DEVELOPMENT_BACKLOG.md)

基準 `2c9032c99fc3e64bbeb3ad6ac2870da97b098557`。使用已登錄、逐來源核定的上櫃公司、月營收與日行情，獨立建立上櫃兩股的正規化輸入及行情資料庫，產生可核回原件的單市場研究版本。收據保留實際來源、日期、欄位與選股涵蓋。

原票是既有行為驗收。基準 `uv run --locked python -m local.check` 通過 438 個測試及 170 個子測試。移入四個上櫃專項合成案例後，`python -m pytest -q local/tests/test_tpex_research.py` 在同一產品程式通過 4 個測試及 6 個子測試。案例涵蓋成功批次、失敗保全、修訂重播及原件查驗。

## 2026-12-13 驗收

macOS arm64、Python 3.11.11，候選 `4a23e1b`。以既有核准的上櫃雙來源 registry 執行 `local.collect_official` 和 `local.official_import`，取得獨立的上櫃財務輸入，並核回兩份原件的 SHA256 與 HTTP 200。正式 `local.market_prices --market tpex` 核對 12/11 交易日及原票兩個明確代碼。首次研究命令省略市場參數，預設查詢上市行情，依預期報覆蓋不足。補上 `local.research --price-market tpex` 並傳入行情 DB、原件位置、交易日後，研究及 `local.bundle_audit` 均退出 0。將同一行情原件以錯日重跑會失敗，已核對成功收據、資料庫與舊版 audit。原件與命令紀錄分別留在 `local/private/tpex-4a23e1b/` 與 `local/private/market-4a23e1b/`。

`063a4ab` 補明研究參數，並將測試綁定兩個固定來源。四個上櫃專項與六個子測試通過；同候選 `uv run --locked python -m local.check` 通過 442 個測試與 176 個子測試，退出 0。交易範圍與數值尺度另由 M1-09 驗證。
