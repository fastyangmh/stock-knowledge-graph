# M2 交易日曆 03　交易日與保存報價序號

**Status:** resolved

基準 `835fe10166a4d3d73d965b91e8b6c7904c03dd1d`。以實際首次保存事件的台北日期為錨點，並列其後第 1、5、20 個交易日及該市場的第 1、5、20 筆保存行情，分別交代缺收盤、未到期、區間不足與日曆未決。既有事件依其原定義計算，報告另外保留其目標與理由。入口見[日曆手冊](../../../docs/CALENDAR_COVERAGE.md)。

## 2026-12-13 驗收

macOS arm64、Python 3.11.11。基準 `uv run --locked python -m local.check` 通過 520 個測試與 235 個子測試。CLI 驗收先因缺少 `--event-id` 失敗。歷史測試所引用的事件識別與本分支基準不同，已在未修改的基準上以相同合成輸入執行事件工具，將實測識別鎖入相容性回歸。審查另重現空序列與短區間的遠期標記問題，修正後逐一驗證。

候選 `af8ff35` 以 `python -m pytest -q local/tests/test_calendar_ordinals.py local/tests/test_calendar_coverage.py local/tests/test_gap_evidence.py` 通過 35 個測試及 34 個子測試。合成 SQLite 與真實 CLI 涵蓋跨年、台北日界線、兩市場範圍及首次觀察。`uv run --locked python -m local.check` 通過 531 個測試及 241 個子測試，退出 0。兩市場官方日曆與樣本長度另依 04、05、06 核對。
