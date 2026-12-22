# M1-05 公司／月營收全檔到私有研究

**Status:** resolved

**Blocked by:** 無

**Parent:** [P1-01](../../../docs/DEVELOPMENT_BACKLOG.md)

分支基準 `891b80dbdbcb4312f2d5dc4b18577662da1943e4`。從已核准的公司與月營收來源收集全檔，以明確指定的兩個股票代碼核對覆蓋。保存原 bytes、HTTP 回應、雜湊、列數、欄位及日期分布。公司出表日、營收期別與取得日期分別記錄。來源或驗證失敗時留下私有失敗收據，保留上一份成功批次。

用 `local.collect_official --symbols`、`local.official_import`、`local.research --analysis none` 及 `local.bundle_audit` 驗收。原行情或財報尺度依來源保留；獨立單位核對另見 M1-08。

基準 `uv run --locked python -m local.check` 通過 416 個測試與 154 個子測試。指定股票的 CLI 在基準退出 2，合成回歸測試也無法呼叫該介面。移入實作後，`python -m pytest -q local/tests/test_official_collection.py` 通過 9 個測試與 9 個子測試。

## 2026-12-13 驗收

在 macOS arm64、Python 3.11.11 的乾淨候選 `11351eb`，依序以正式入口收集兩個核准來源、依收據的臺北取得日正規化、建立 SQLite 研究版本及執行 audit，四個命令均退出 0。正式回應與命令紀錄保存在工作區 `local/private/finance-11351eb/`。在同一份成功批次以合成的第二來源 403 驗證，舊 manifest、latest、SQLite 及既有研究檔案雜湊均維持一致；再驗舊版 audit 通過。

審查修正了片段回應、來源歸因及錯誤正文無法取得時的收據。完整候選 `41f7d6e` 核回兩份原檔雜湊後，用 `local.official_import`、`local.research`、`local.bundle_audit` 重建到新目錄，全部退出 0。正式重播紀錄在 `local/private/replay-41f7d6e/`。合成收集回歸共 13 個測試及 9 個子測試通過，完整 `uv run --locked python -m local.check` 通過 429 個測試與 163 個子測試，退出 0。驗收涵蓋指定的上市公司／營收批次，其他市場、金額尺度與公開授權依各自票據辦理。
