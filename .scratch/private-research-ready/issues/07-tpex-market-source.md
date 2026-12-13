# M1-07 TPEx 行情全檔到私有研究

**Status:** claimed

**Blocked by:** 無

**Parent:** [P1-01](../../../docs/DEVELOPMENT_BACKLOG.md)

基準 `2c9032c99fc3e64bbeb3ad6ac2870da97b098557`。使用已登錄、逐來源核定的上櫃公司、月營收與日行情，獨立建立上櫃兩股的正規化輸入及行情資料庫，產生可核回原件的單市場研究版本。收據保留實際來源、日期、欄位與選股涵蓋。

原票是既有行為驗收。基準 `uv run --locked python -m local.check` 通過 438 個測試及 170 個子測試。移入四個上櫃專項合成案例後，`python -m pytest -q local/tests/test_tpex_research.py` 在同一產品程式通過 4 個測試及 6 個子測試。案例涵蓋成功批次、失敗保全、修訂重播及原件查驗。
