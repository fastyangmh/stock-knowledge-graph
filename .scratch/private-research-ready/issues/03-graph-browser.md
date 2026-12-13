# M1-03 圖譜真實瀏覽器與固定 CDN

**Status:** claimed

**Blocked by:** 無

**Parent:** [P0-02](../../../docs/DEVELOPMENT_BACKLOG.md)

分支基準 `56eb93ac13816acb206148b34d20a5f32ee34a19`。以真實預覽 HTTP、原生 fetch／WebCrypto、原 CDN 3.30.4 與唯讀 Pages 為入口，驗桌機與手機操作、回應錯誤、版本不符、重載恢復、來源顯示與預覽存取範圍。完整命令見[前端驗收](../../../docs/FRONTEND_AND_PREVIEW.md)。

基準的 `uv run --locked python -m local.check` 通過 416 個測試及 154 個子測試。原瀏覽器 CLI 對 `--live-cdn` 要求提供本地資產並退出 2。加入新模式後，實際 Chromium 可讀取合成預覽與既有 Pages 頁面。舊的本地資產模式仍使用原入口。
