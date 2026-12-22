# M2-11 未裁剪研究數值的保存與稽核

**Status:** resolved

**Parent:** [P2-01](../../../docs/DEVELOPMENT_BACKLOG.md)

基準 `1a8a5a359b947fbf4bc240f9ecf0a88ce4fb7456`。由 `local.research` 產生指定選股、cutoff 及市場內的完整數值，連結正規化輸入與原件，並由 `local.bundle_audit` 稽核。行情登錄時間未知時保留 unknown，展示裁剪只影響圖譜。舊版可讀，私有 HTTP 預覽維持檔案允許清單。契約與容量限制見[研究事實](../../../docs/RESEARCH_FACTS.md)。

## 2026-12-13 驗收

macOS arm64、Python 3.11.11。基準 `uv run --locked python -m local.check` 通過 442 個測試及 176 個子測試。雙展示上限案例在基準因研究入口缺少參數而失敗，實作後通過。審查發現行情來源對帳、超大整數隔離、寫檔前容量與並行匯入的一致性問題。修正前各有可重現的失敗，修正後由專項與整合驗證覆蓋。

- 候選 `094916e` 執行 `python -m pytest -q local/tests/test_research_facts.py`，23 個測試及 17 個子測試通過。涵蓋合成超展示量歷史、舊版、錯誤文件、容量限額與並行修訂。
- `uv run --locked python -m local.check` 及 `uv run --locked python -m local.check --frontend` 各通過 465 個 Python 測試及 193 個子測試，前端另通過 53 個 Node 測試。兩次執行的 Python 結果僅計一次。
- 依前端文件執行 `scripts/browser_smoke.py --live-cdn`、`scripts/history_browser_smoke.py --live-http`、`scripts/event_browser_smoke.py --live-http`，以 Chromium 159 驗證合成私有圖譜、歷史頁與事件頁及唯讀示範，三者均退出 0。
- 以 M1-07 收據對應的上櫃輸入、行情資料庫及保存原件執行 `local.research --price-market tpex` 與 `local.bundle_audit`，兩者退出 0。重播證據留在獨立工作樹的 `local/private/candidate-facts/`。

事件讀者與分母屬 M2-12。金融單位的獨立參考與異機還原依原票分別驗收。
