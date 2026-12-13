# M2 價格歷史 01　按區間檢視未還原價格及公司行為

**Status:** resolved

**Blocked by:** 無。早版行情的獨立單位抽檢由 M1-09 另案追蹤。

基準 `18994e6af781a7115099a19fe280653767e8a568`。從兩個已稽核版本擷取同股、同市場的實際端點。逐股列明原始收盤價、證據和比較限制，並核回官方原件在研究截止時可見的生效日期。市場、交易範圍或價格基準改變時，必須辨識差異；涵蓋不足時保留未知。

## 驗收

- Mac arm64、Python 3.11.11。基準 `uv run --locked python -m local.check` 通過 543 個測試、257 個子測試；加入測試後先重現 CLI 無法辨識 `--price-review`，並重現逐欄收盤範圍改變仍能比較的情況。
- `.venv/bin/python -m pytest -q local/tests/test_price_action_review.py local/tests/test_official_sources.py` 通過 18 個測試、5 個子測試。包含 CLI、本機 HTTP 比較、未知區間、不同市場和幣別、下一日生效、民國／西元日期、原件驗證與已保存值。
- 候選執行 `uv run --locked python -m local.check` 及 `uv run --locked python -m local.check --frontend`，558 個 Python 測試、262 個子測試與 55 個前端測試通過。`scripts/history_browser_smoke.py --live-http` 以 Chromium 通過。
- 從私有封存的兩市場、三個原交易區間，依原 run ID 執行 `local.research_compare --price-review --action-manifest`，每組重跑兩次。已逐股核回收盤價、原件雜湊、實收時間、事實 ID 及報告判讀；六組重跑的輸出雜湊皆一致。本機收據在 `local/private/price-interval-check/commands.json`。

原件類型及範圍見[價格區間說明](../../../docs/PRICE_ACTION_REVIEW.md)。如有已授權的新原件，以原始 CSV、實收時間與版本化收據重驗；缺少適用證據的區間仍列未知。

延伸區間的個股均列為 `coverage_unknown`。保存的開放資源只有日期列；原續驗曾收到 HTTP 403。另核對區間以外人工個案的封存識別。各市場逐股結果、日期、來源定位及當時的取得紀錄在本地私有交付索引 `price-interval-acceptance.md`。
