# M2-12 事件統計讀取完整事實並揭露新舊版本範圍

**Status:** resolved

**Parent:** [P2-01](../../../docs/DEVELOPMENT_BACKLOG.md)

**Blocked by:** [M2-11 保存與稽核](11-unpruned-facts.md) 已合併。

基準 `5c712ddd5a031376fab0757eee89df1e2c2d99ba`。事件工具讀取已稽核的完整事實及穩定識別碼。兩種展示上限的事件與各狀態分母須相同，首次實際保存的基準與後續值維持既有定義。純舊目錄可讀，混合目錄由使用者選定範圍；報告與頁面列出未納入樣本及理由。契約見[事件統計](../../../docs/EVENT_STUDY.md)。

## 2026-12-13 驗收

macOS arm64、Python 3.11.11。基準 `uv run --locked python -m local.check` 通過 465 個測試及 193 個子測試。先以未知事實版本案例重現舊讀者錯用展示資料，實作後案例通過。審查再重現財務來源 URL 改變仍可比較、多股輸入重複全掃、排除原因筆數互換仍被接受。三項均已修正。

候選 `2e2a89e` 的 `uv run --locked python -m local.check` 與 `uv run --locked python -m local.check --frontend` 各通過 479 個 Python 測試及 199 個子測試，前端另通過 55 個 Node 測試，退出 0。使用 Chromium 159 執行下列專案入口，均以合成研究版本經實際 loopback HTTP 驗證。

- `scripts/event_facts_browser_smoke.py --chromium … --report local/private/review/facts.json` 通過 9 組，涵蓋純新、純舊、混合目錄的兩種選擇、390px 版面及私有檔案允許清單。
- `scripts/event_browser_smoke.py --live-http` 通過 7 組，`scripts/history_browser_smoke.py --live-http` 通過 9 組，三個瀏覽器報告均無頁面錯誤。

本票驗收事件讀者與呈現。真實來源的尺度、資料完整性及異機復原依各票的證據驗收。
