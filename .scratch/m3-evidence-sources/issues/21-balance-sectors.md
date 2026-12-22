# M3-21 依產業欄名擴充季度資產負債表

**Status:** resolved

**Parent:** [P1-03](../../../docs/DEVELOPMENT_BACKLOG.md#p1-03季度財報) · [M3-02](02-balance.md)

**Blocked by:** 無。基準 cc21375f0b489f620e3917b3345964ede9168cf9。

## 驗收條件及邊界

- 登錄兩市證券期貨業、上市金控業與異業各自的政府目錄、表頭和收據。
  限已保存的私有原件，不啟用下載器或公開。無期間及公司資料的來源不支援。
- 從 `local.quarterly_import`、研究 CLI 和稽核檢查總權益、母公司權益與每股參考淨值
  能獨立追溯。保留原欄名、季末存量與缺值。金控業核對現金及約當現金，其餘核對流動資產。
  用合成資料驗錯表、表頭異動、資源錯置、負值與缺值。
- 以四份實際原件逐公司核回季末、原值、雜湊與欄位定位。重送同一份收據，
  核對原截止重播、未裁剪事實與整組還原。另每組抽一家公司，依同期發行人
  合併報表核對有直接依據的欄位。未獲佐證的欄位保留 `source_reported`，
  不推算每股淨值、權益或更正。程式稽核無法證明報表真偽及未列明的單位。

## 2026-12-15 WSL2 驗收

依[來源與權利](../../../docs/DATA_SOURCES.md#季度資產負債表)及[匯入方式](../../../docs/QUARTERLY_STATEMENTS.md#共用匯入方式)，
四份 CSV 皆 HTTP 200，出表日期 1151215，115 年第三季。Linux x86_64、Python 3.11.14、uv 0.9.26。

| 資料集 | 公司 | 欄數 | 選取事實 | 缺值 | 發行人核對相符／比較 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 94830 | 3 | 26 | 18 | 0 | 5／5 |
| 91966 | 7 | 26 | 41 | 1 | 4／4 |
| 94832 | 13 | 61 | 78 | 0 | 5／5 |
| 94834 | 4 | 25 | 24 | 0 | 5／5 |

各閱覽一家發行人季末合併財報，只留私有核對筆記。以零容差核對直接列示的金額。
上櫃樣本未單列母公司權益，上市金控該欄依權益變動表期末合計核對。
每股參考淨值無獨立佐證。[補驗條件](22-balance-evidence.md)另列。

每個資料集各用一份獨立審閱檔。以 `uv run --locked python -m local.quarterly_import`
指定同一收據目錄、各資料集 ID、該份全部代號、審閱檔及新輸出。
逐份用 `local.research --analysis none --max-information-nodes 0` 共用 ledger 與版本目錄，
第二次用該份首版 `--known-at` 重跑。每次均執行 `local.bundle_audit`。
逐公司按原 CSV 核對期末、值、來源、SHA-256、欄名和列號。四次登錄、八個研究版本、
161 個來源欄值及一個缺值。以 `local.portable_backup create` 列全四份輸入及原件目錄，再驗證、還原
和重跑稽核。105 檔、103 引用，八份報告雜湊一致。共 24 次鎖版 CLI 退出 0。

新增適配前，兩市證券期貨、上市金控與上市異業案例分別因 CLI 不支援資料集失敗。
變更後各自通過。下列相關驗收退出 0，130 passed、150 subtests，完整回歸見 PR。

```bash
uv run --locked python -m pytest -q local/tests/test_quarterly_import.py \
  local/tests/test_quarterly_balance.py local/tests/test_quarterly_cashflow.py \
  local/tests/test_official_sources.py local/tests/test_source_revisions.py \
  local/tests/test_portable_backup.py
```
