# M1-08 月營收單位版本與獨立抽檢

**Status:** resolved

**Parent:** [P1-02](../../../docs/DEVELOPMENT_BACKLOG.md)

基準 `f32261190aa8a32a6be00a941f4114de006f177a`。以原件及獨立參考核對指定發行人和月份的金額、月增及年增。轉換保留原始值、倍率、來源與可得時間，並以新的 ledger 和輸出目錄重建。缺少幣別、尺度或報表定義的金額留待查核。詳見[財務抽檢契約](../../../docs/FINANCIAL_REVIEW.md)。

## 2026-12-13 驗收

macOS arm64、Python 3.11.11。基準 `uv run --locked python -m local.check` 通過 479 個測試及 199 個子測試。先以正式 CLI 重現缺少 `--unit-evidence` 選項，再實作到通過。兩軸審查補驗同一原件自作參考、錯標百分比的金額、缺少報表範圍、舊版定義差異及提醒去重。五項回歸均先失敗再通過。

候選 `890b44f` 執行 `uv run --locked python -m local.check` 及 `uv run --locked python -m local.check --frontend`，各通過 496 個 Python 測試及 207 個子測試，前端另通過 55 個 Node 測試。Chromium 實際執行 `scripts/event_browser_smoke.py --live-http` 及 `scripts/event_facts_browser_smoke.py`，均退出 0。

在獨立工作樹重播原票保存的兩市場月營收原件、逐筆參考與企業揭露，重核參考 SHA256。實際執行 `local.official_import --unit-evidence`、`local.financial_review`、`local.research` 與 `local.bundle_audit`。兩市場金額與增率均有非零比較。金額的零容差核對通過；兩市場增率的零容差報告均退出 2，另依參考顯示精度核對後退出 0。企業揭露補充比較以各自精度重驗。兩市場的新研究版本均通過 audit。原件、個別數字與收據保存在本機 `local/private/financial-review/`。

本票限已核對的來源、公司與月份。季度來源依 P1-03 驗收，行情的交易範圍與金額依 M1-09 驗收。
