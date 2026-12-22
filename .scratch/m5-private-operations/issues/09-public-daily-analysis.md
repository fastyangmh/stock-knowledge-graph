# M5-09 同交易日上市、上櫃盤後分析預覽

**Status:** resolved

**Parent:** [REL-01](../../../docs/DEVELOPMENT_BACKLOG.md#rel-01正式公開) · [行情](../../../docs/MARKET_PRICES.md)

**Blocked by:** 無。基準 2ca5ddf3c06c1d2bb63c75fdcc9b53d152f07c28。

## 驗收條件及邊界

- [x] 私有 CLI 僅讀指定的 11549、11371 原件與收據。核來源、雜湊、時序、全檔日期與重複代號。
  兩市都必須有指定交易日可比較樣本。收據只供重播，不能保證來源完整或已定稿。
- [x] 分市場統計四位數代號的未還原收盤價高於、等於、低於當日開盤價及缺價筆數。
  缺價不進比例分母。含上市七欄全空與上櫃已確認的缺價格式，不推定成分股、單位或昨收漲跌。
- [x] 在新私有目錄產生可驗證預覽。沿用公開圖譜，索引僅增交易日和兩市計數。
  驗證器及前端拒絕錯誤日期、無效計數及額外摘要欄位，舊索引可讀。
- [x] 桌機與手機顯示交易日、分母、缺價、比例、來源及授權，與示範圖分區。重載失敗清除舊摘要。
  以原件離線驗算與本機 Chromium 核對。此票不驗正式發布、即時取件或完整研究驗收。

## 驗收紀錄

2026-12-18，WSL2、Python 3.11、Node 26。兩批同一交易日的私有原件以開收盤差額
獨立重算，兩市各組筆數相符。改指定次日會拒絕輸出。桌面 1280px 及手機 390px
皆核回實際交易日、分母、缺價及六個比例。使用本機固定版 Cytoscape，合成資料
HTTP 13 項、記憶體 15 項通過。詳見[維運手冊](../../../docs/OPERATIONS.md#雙市場盤後分析預覽)。
正式發布仍依 REL-01 前置條件另驗。

重跑私有驗算使用上方維運手冊命令，改用各批原件目錄、正確日期和新的輸出目錄。
前端依[瀏覽器說明](../../../docs/FRONTEND_AND_PREVIEW.md)準備本地 JS 與 Chromium，
在 WSL Linux 以 Playwright 1.66.0 執行，兩種模式各退出 0。

```bash
uv run --locked --with playwright==1.66.0 python scripts/browser_smoke.py \
  --chromium "$CHROMIUM" --cytoscape-js "$CYTOSCAPE" --report local/private/daily-http.json
uv run --locked --with playwright==1.66.0 python scripts/browser_smoke.py \
  --chromium "$CHROMIUM" --cytoscape-js "$CYTOSCAPE" --in-memory --report local/private/daily-memory.json
```
