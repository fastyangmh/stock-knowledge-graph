# WSL 本機還原範圍驗證

2026-12-18 依[維運規格](../.scratch/m5-private-operations/spec.md)及
[M5-10](../.scratch/m5-private-operations/issues/10-wsl-scope.md)調整
[P0-03](DEVELOPMENT_BACKLOG.md#p0-03復原與備份)。此範圍也適用於容量規劃、手動更新及發布前置條件。

| 項目 | 驗收方式 |
| --- | --- |
| 單一 SQLite | 在 WSL 本機建立一致性副本，還原至不存在的目標並核對已提交的 WAL |
| 研究封存 | 在本機驗證原件、設定、歷史與研究版本，還原後重播稽核與事件 |
| 失敗保全 | 模擬中斷、既有目錄及同名競爭，拒絕不安全覆寫 |
| NAS、異機、斷電還原 | 已移出目標，無須設備、連線或演練，不計為通過 |

已結案的測試記錄及同機跨磁碟實驗按當時範圍保留。早期票中列出的外部設備
待驗事項自本次調整起不再追蹤。只需一台 WSL 主機，整組封存及還原使用支援
獨佔更名的本機檔案系統。可依[維運手冊](OPERATIONS.md#私有研究整組備份與還原)操作。

受測程式基準為 `67dc9e8dc80369a3b619fc336ae1160267bbf532`，本次僅調整文件。於 WSL2 Linux x86_64、Python 3.11.14 使用合成樣本重跑
`uv run --locked python -m pytest -q local/tests/test_portable_backup.py local/tests/test_backup.py`，
退出 0，33 項測試及 9 個子測試通過。沿用既有備份實作與測試。真實資料品質、
使用權及正式部署仍各自驗收。
