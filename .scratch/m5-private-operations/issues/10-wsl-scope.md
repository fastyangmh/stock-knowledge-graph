# M5-10 復原驗收限於 WSL 本機

**Status:** resolved

**Parent:** [P0-03](../../../docs/DEVELOPMENT_BACKLOG.md#p0-03復原與備份) · [維運規格](../spec.md)

**Blocked by:** 無。基準 `67dc9e8dc80369a3b619fc336ae1160267bbf532`。

依 2026-12-18 範圍決策，移除 NAS、異機與斷電還原的開發及驗收需求。
不將三者列為研究、發布或維運的前置條件。歷史實驗保留當時的測試環境與限制。已結案票即使寫有其他設備「另驗」，
復原範圍均以本次決策為準，詳見[範圍驗證](../../../docs/VERIFICATION-2026-12-18-WSL-SCOPE.md)。

- [x] 核對架構、使用說明、待辦和現行細票。保留 WSL 本機 SQLite 及原件整組封存。
- [x] 核對原始檔案和備份測試未改，重跑備份、還原及拒絕覆寫測試。
- [x] 核對變更文件的連結與差異。此為範圍調整，無新增程式行為或硬體測試。

## 驗收紀錄

2026-12-18 WSL2、Python 3.11.14，本機合成資料驗證
`uv run --locked python -m pytest -q local/tests/test_portable_backup.py local/tests/test_backup.py`
退出 0，33 項及 9 個子測試通過。現行還原範圍見[維運手冊](../../../docs/OPERATIONS.md#私有研究整組備份與還原)。
`git diff --check` 通過。範圍外項目不計為通過。
