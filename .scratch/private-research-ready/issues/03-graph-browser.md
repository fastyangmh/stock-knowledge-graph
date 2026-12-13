# M1-03 圖譜真實瀏覽器與固定 CDN

**Status:** resolved

**Blocked by:** 無

**Parent:** [P0-02](../../../docs/DEVELOPMENT_BACKLOG.md)

分支基準 `56eb93ac13816acb206148b34d20a5f32ee34a19`。以真實預覽 HTTP、原生 fetch／WebCrypto、原 CDN 3.30.4 與唯讀 Pages 為入口，驗桌機與手機操作、回應錯誤、版本不符、重載恢復、來源顯示與預覽存取範圍。完整命令見[前端驗收](../../../docs/FRONTEND_AND_PREVIEW.md)。

基準的 `uv run --locked python -m local.check` 通過 416 個測試及 154 個子測試。原瀏覽器 CLI 對 `--live-cdn` 要求提供本地資產並退出 2。加入新模式後，實際 Chromium 可讀取合成預覽與既有 Pages 頁面。舊的本地資產模式仍使用原入口。

## 2026-12-13 候選驗收

在 macOS arm64 以 Playwright 1.65.2、Chromium 159.0.8154.6 對乾淨提交 `b22c670` 執行前端文件的 `--live-cdn` 指令。私有預覽 12 組與唯讀 Pages 1 組通過，退出 0，無頁面錯誤。兩處原 CDN 均回應 HTTP 200，內容 SHA256 與已知固定資產一致。實際瀏覽器先載入新選股，再放行先前延遲的回應，等待請求結束並核對畫面。來源欄使用含標記的合成文字，核對其以純文字顯示及連結過濾。原始記錄與截圖在 `local/private/graph-live-b22c670.*`。

`uv run --locked python -m local.check` 及 `uv run --locked python -m local.check --frontend` 均退出 0，共通過 416 個 Python 測試、154 個子測試，前端另有 53 個 Node 測試。以 Python 最佳化模式啟動瀏覽器驗收會明確拒絕執行。私有預覽使用合成資料，僅既有公開示範經 Pages 讀取。
