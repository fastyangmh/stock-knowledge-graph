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

## 手動取得上櫃除權息原件

基準 `cc1b2e1`。依 [P2-03](../../../docs/DEVELOPMENT_BACKLOG.md#p2-03公司行為與價格基準)、
[手動爬蟲](../../m3-evidence-sources/issues/23-financial-crawler.md) 和
[既有證據格式](../../../docs/PRICE_ACTION_REVIEW.md#上櫃除權息原件)，新增可指定的 11633。
只取目錄指定的 CSV，最大 2 MiB。保存前依現有讀取器核對表頭、列寬、日期、代號及權息標記，
拒絕無資料列及無效格式。列出相異日期、可辨識事件及僅有日期的列數。允許多日及未來日期，
不參與交易日比對，也不從缺列推論無事件。不換算或驗證參考價，不回寫行情或開放一般下載。

以模擬 HTTP、CLI 和原件讀取器核對混批、失敗、收據、截止與列號。
WSL 另驗官方端點、重播及私有保存。只證實取件與可用正例，無法證實完整歷史或跨來源獨立性。

2026-12-17 在 WSL2 Python 3.11.14 依[取件與重播操作](../../../docs/PRICE_ACTION_REVIEW.md#手動取得上櫃除權息原件)
實取六筆正例。逐列核對兩個日期、代號、標記及截止，七版研究連同新原件還原後重播相符。
模擬測試另驗僅含日期的列、異常格式與大小上限。沒有獨立來源或完整期間佐證。
