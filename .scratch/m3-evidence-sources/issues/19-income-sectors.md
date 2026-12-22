# M3-19 擴充季度綜合損益表的產業別對應

**Status:** resolved

**Parent:** [P1-03](../../../docs/DEVELOPMENT_BACKLOG.md#p1-03季度財報) · [M3-01](01-income.md)

**Blocked by:** 無。基準 78edee785cde0218b374df7b8f7f7584d9f2bf8e。

## 驗收條件與邊界

- 僅支援本次有公司和期別的兩市證券期貨業、上市金控業和上市異業四份季度綜合損益表。
  各自確認政府目錄、資源、使用條件和實際表頭，僅登錄為停用的離線讀者。
- 由 `local.quarterly_import` 的收據與合成資料驗欄位、來源、缺值、負值、異業錯用、
  期別與欄位變動拒絕。以研究入口及稽核核對未裁剪事實、重送和截止重播。
- 以 WSL 實際私有原件逐公司核對選取欄位、原件摘要、選股、季度與列號。
  執行整組封存、還原、版本稽核。另查發行人可閱覽的當期財報，
  只對取得同公司、同期間同口徑證據的欄位作單位核對。
- 工程及原檔一致性不能證明幣別、累計口徑、合併範圍或資料發布時點。
  缺佐證仍為 `source_reported`。無有效資料的組合不啟用。資產負債表另票，
  不增加現金流、提醒、跨業比較、連網收集器或公開範圍。

## 2026-12-15 WSL2 驗收

依[來源與權利](../../../docs/DATA_SOURCES.md#季度綜合損益表)及[匯入方式](../../../docs/QUARTERLY_STATEMENTS.md#共用匯入方式)，
四份 CSV 皆 HTTP 200，出表日 1151215，期別 115 年第三季。Linux x86_64、Python 3.11.14、uv 0.9.26。

| 資料集 | 公司 | 欄數 | 選取事實 | 發行人核對相符／比較 |
| --- | ---: | ---: | ---: | ---: |
| 91996 | 3 | 25 | 12 | 3／4 |
| 94852 | 7 | 25 | 28 | 3／4 |
| 91999 | 13 | 25 | 39 | 3／3 |
| 92001 | 4 | 21 | 12 | 3／3 |

兩份證券期貨業樣本的收益與發行人報告小計不同，已驗原值與未知單位保留。
[不同口徑及空檔的補驗](20-income-evidence.md)仍待進行。發行人僅閱覽當期合併報告，
每組一家公司，採前九月欄與零容差。不保存發行人 PDF，核對筆記僅供私有重播。

每個資料集各用一份獨立審閱檔。以 `uv run --locked python -m local.quarterly_import`
指定同一收據目錄、各資料集 ID、該份全部代號、審閱檔及新輸出。
逐份用 `local.research --analysis none --max-information-nodes 0` 共用 ledger 與版本目錄，
第二次用該份首版 `--known-at` 重跑。每次均執行 `local.bundle_audit`。
逐公司按原 CSV 核對期末、值、來源、SHA-256、欄名和列號。四次登錄、八個研究版本、
91 個來源欄值。以 `local.portable_backup create` 列全四份輸入及原件目錄，再驗證、還原
和重跑稽核。105 檔、103 引用，八份報告雜湊一致。共 24 次鎖版 CLI 退出 0。

新增適配前，兩市證券期貨、上市金控與上市異業案例分別因 CLI 不支援資料集失敗。
變更後各自通過。下列相關驗收退出 0，128 passed、138 subtests，完整回歸見 PR。

```bash
uv run --locked python -m pytest -q local/tests/test_quarterly_import.py \
  local/tests/test_quarterly_balance.py local/tests/test_quarterly_cashflow.py \
  local/tests/test_official_sources.py local/tests/test_source_revisions.py \
  local/tests/test_portable_backup.py
```
