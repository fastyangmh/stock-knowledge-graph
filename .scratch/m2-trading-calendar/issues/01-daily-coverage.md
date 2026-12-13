# M2 交易日曆 01　逐日行情覆蓋

**Status:** resolved

基準 `9fedb5c26cf7c6281e03e68767c273c583bb1554`。私有 CLI 以指定市場、股票、日期與截止時間，彙整已稽核行情及有封存依據的日曆。報告須區分休市、開市缺觀察、日曆不足、研究範圍不足及證據衝突，並可逐列核回分母。格式見[逐日覆蓋](../../../docs/CALENDAR_COVERAGE.md)。

## 2026-12-13 驗收

macOS arm64、Python 3.11.11。基準 `uv run --locked python -m local.check` 通過 496 個測試及 207 個子測試。新增 CLI 案例因缺少模組失敗後，再實作日曆與已保存行情的逐日比對。審查補驗未來截止，以及同股同日同時首存的相異數值。調換 run 名稱的排序仍須拒絕判定並保留舊輸出。

候選 `18526f0` 的 `python -m pytest -q local/tests/test_calendar_coverage.py` 通過 12 個測試及 16 個子測試。以合成日曆與行情、實際 SQLite 及 CLI 驗證跨年、公告取代、兩股不同觀察、損壞與超額保全。`uv run --locked python -m local.check` 通過 508 個測試及 223 個子測試，退出 0。市場官方原件及真實缺口原因依後續票驗收。
