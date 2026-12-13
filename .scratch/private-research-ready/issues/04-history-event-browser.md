# M1-04 歷史與事件頁真實 HTTP 瀏覽

**Status:** claimed

**Blocked by:** 無

**Parent:** [P0-02](../../../docs/DEVELOPMENT_BACKLOG.md)

分支基準 `c04862ab3120956689de289d3a57dea0ee9a0d0c`。由合成資料產生持久化研究版本、比較及事件報告，以本機 HTTP、Chromium 桌機與手機驗收選取、分母、證據、返回圖譜、晚到回應與錯誤恢復。驗瀏覽器及實際服務的存取範圍。兩個既有記憶體驗收入口繼續保留。

基準的 `uv run --locked python -m local.check` 通過 416 個測試及 154 個子測試。歷史與事件 CLI 均因無法辨識 `--live-http` 退出 2。加入實作後，兩個瀏覽器入口皆以真實 HTTP 通過。操作指令見[歷史與事件頁的瀏覽器驗收](../../../docs/FRONTEND_AND_PREVIEW.md)。
