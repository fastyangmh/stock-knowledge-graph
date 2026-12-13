# M1-05 公司／月營收全檔到私有研究

**Status:** claimed

**Blocked by:** 無

**Parent:** [P1-01](../../../docs/DEVELOPMENT_BACKLOG.md)

分支基準 `891b80dbdbcb4312f2d5dc4b18577662da1943e4`。從已核准的公司與月營收來源收集全檔，以明確指定的兩個股票代碼核對覆蓋。保存原 bytes、HTTP 回應、雜湊、列數、欄位及日期分布。公司出表日、營收期別與取得日期分別記錄。來源或驗證失敗時留下私有失敗收據，保留上一份成功批次。

用 `local.collect_official --symbols`、`local.official_import`、`local.research --analysis none` 及 `local.bundle_audit` 驗收。原行情或財報尺度依來源保留；獨立單位核對另見 M1-08。

基準 `uv run --locked python -m local.check` 通過 416 個測試與 154 個子測試。指定股票的 CLI 在基準退出 2，合成回歸測試也無法呼叫該介面。移入實作後，`python -m pytest -q local/tests/test_official_collection.py` 通過 9 個測試與 9 個子測試。
