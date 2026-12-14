# M5-05 登錄前核對整組備份引用的來源收據格式

**Status:** resolved

**Blocked by:** 無。承接 [M5-02](02-restore.md) 與 [M3-09](../../m3-evidence-sources/issues/09-financial-ledger.md)。

**Parent:** [P0-03](../../../docs/DEVELOPMENT_BACKLOG.md#p0-03復原與備份)

基準 `959f919319df36cacbca82a0bc52606c01caf5d8`。若已宣告的公司收據缺少雜湊，整組備份無法解析其原件。
限新登錄的 `metadata.source_snapshots` 格式。既有快照和封存內容不改寫。

## 驗收與測試邊界

- 由官方轉換器輸出重現公司收據缺件，經研究入口拒絕，保留既有登錄、版本與最新指標。
- 以公開 `record_snapshot` 和 `replay` 驗證每份宣告須為物件，含十六進位小寫 SHA256。
  選填的 `bytes` 須為非負整數。保留未附收據、空清單與未宣告大小的既有輸入。
- 用 WSL 兩市及三表樣本再驗整組備份、驗證與還原。登錄不開啟外部原件，
  無法發現內容與格式正確的宣告不符，仍由整組備份核對原件。獨立媒體、NAS 另驗。

## 2026-12-14 驗收

公司收據少雜湊時原本仍可登錄，另重現錯誤清單、項目與大小。修正後 7 檔
`test_financial_units`、`test_research_history`、`test_research_facts`、`test_quarterly_import`、
`test_quarterly_balance`、`test_portable_backup`、`test_source_revisions` 以 WSL Python 3.11
執行 pytest 共 179 項、201 個子測試通過。M3-09 樣本再驗 26 次 CLI，八版、
94 檔及 104 個引用通過整組還原。操作限制見[備份說明](../../../docs/OPERATIONS.md#私有研究整組備份與還原)。
