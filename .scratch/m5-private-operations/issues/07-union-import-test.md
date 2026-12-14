# M5-07 讓聯集匯入驗收不依賴測試載入順序

**Status:** resolved

**Parent:** [OPS-01](../../../docs/DEVELOPMENT_BACKLOG.md#ops-01完整手動更新流程) · [規格](../spec.md)

**Blocked by:** 無。基準 d7b527beda36112f64d405a397103319bce7db66。

## 驗收條件及邊界

在 [M5-06](06-preview-input.md) 的相容性驗收發現，單獨執行雙來源正規化測試時，
整個替代的資料轉換模組缺少季度讀者所需的 `number`，完整測試的載入順序掩蓋了問題。

- [x] 單一案例、整份聯集測試、手動入口相關測試及完整檢查都通過。
- [x] 保留合成 50 股與 30 股中重疊 10 股的驗收，確認匯入適配器收到 70 個相異識別碼，
  以及寫入臨時目錄的 JSON 具有正確聯集與重疊數。

使用 `local.official_import.main` 的參數和實際檔案。只替代官方快照讀取與轉換，
不連網、不變更正式行為、不驗收真實名單或來源權利。

## 驗收紀錄

WSL2 Python 3.11.14，以下命令修正後均退出 0，各次有重複案例，不相加。完整檢查見 PR。

```bash
python -m pytest -q local/tests/test_combined_universe.py::CombinedUniverseTests::test_official_import_passes_union_not_fixed_50
python -m pytest -q local/tests/test_combined_universe.py
python -m pytest -q local/tests/test_after_close.py local/tests/test_combined_universe.py local/tests/test_trading_calendar.py local/tests/test_pipeline.py
```

第一條在基準重現 `ImportError`，退出 1。僅替代 `from_snapshots` 後單例通過，
整檔 28 passed、8 subtests，四檔 43 passed、19 subtests。
