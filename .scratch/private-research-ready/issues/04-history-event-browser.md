# M1-04 歷史與事件頁真實 HTTP 瀏覽

**Status:** resolved

**Blocked by:** 無

**Parent:** [P0-02](../../../docs/DEVELOPMENT_BACKLOG.md)

分支基準 `c04862ab3120956689de289d3a57dea0ee9a0d0c`。由合成資料產生持久化研究版本、比較及事件報告，以本機 HTTP、Chromium 桌機與手機驗收選取、分母、證據、返回圖譜、晚到回應與錯誤恢復。驗瀏覽器及實際服務的存取範圍。兩個既有記憶體驗收入口繼續保留。

基準的 `uv run --locked python -m local.check` 通過 416 個測試及 154 個子測試。歷史與事件 CLI 均因無法辨識 `--live-http` 退出 2。加入實作後，兩個瀏覽器入口皆以真實 HTTP 通過。操作指令見[歷史與事件頁的瀏覽器驗收](../../../docs/FRONTEND_AND_PREVIEW.md)。

## 2026-12-13 候選驗收

在 macOS arm64、Python 3.11.11、Playwright 1.65.2、Chromium 159.0.8154.6 執行前端文件的兩條 `--live-http` 命令。乾淨提交 `468a39c` 的歷史頁 9 組、事件頁 7 組通過，兩個命令退出 0，均無頁面錯誤。報告位於工作區 `local/private/history-468a39c.json` 與 `local/private/event-468a39c.json`。在 1280 與 390 像素寬度核對兩類提醒及每組可見分母、四種狀態件數、統計或無樣本說明。瀏覽器驗 HTTP 取得的報告與畫面一致。

同候選 `uv run --locked python -m local.check` 及 `uv run --locked python -m local.check --frontend` 均退出 0，416 個 Python 測試、154 個子測試、前端另有 53 個 Node 測試通過。此票的研究資料皆為合成；真實來源與 Linux／NAS 移轉依各自票據另驗。
