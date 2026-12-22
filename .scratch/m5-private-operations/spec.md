# M5 手動維運、容量與私有研究復原

## Problem Statement

單一 SQLite 備份不足以重播一個研究版本。維護者還需要原始證據、設定、ledger、各 bundle 與其引用。手動串接命令時也難以判別哪一階段失敗，或現有磁碟與模型是否承受下一批工作。

## Solution

提供唯讀容量報告、整組備份與驗證還原、固定負載的效能量測，以及可逐階段重跑的私有更新入口。每項交付可用已有資料或合成資料單獨驗證。整體復原驗收使用 WSL 本機的新目錄。

## User Stories

1. 身為維護者，我要找出超限的目錄與增長來源，以決定私有儲存配置。
2. 身為研究者，我要列出封存版本的所有來源引用，以便重讀歷史。
3. 身為維護者，我要從一致資料重建完整目錄，以在新位置執行同樣的 audit。
4. 身為維護者，我要重跑失敗階段，以保留仍可讀取的最後成功版本。
5. 身為研究者，我要得知報表期別與交易日，以辨識來源是否到齊。
6. 身為維護者，我要量測實際的精確搜尋成本，以決定可用的樣本規模與預算。
7. 身為接手者，我要重播本機還原版本，核對雜湊、事件、圖譜與設定。

## Implementation Decisions

沿用既有 SQLite 備份及私有路徑保護，以新目的地及逐檔驗證支援整組封存。手動更新需等 audit 成功才將候選提升為最後成功版本；重試沿用已驗、未受損的證據。盤點與封存計畫採唯讀，真正刪除仍需保存政策與授權。

## Testing Decisions

每票透過對應的使用者 CLI 重跑，使用真實臨時 SQLite、原始 bytes 與已知檔案大小的 fixture。復原後走原 bundle audit、事件統計與來源讀者。效能報告保存量測條件、原始計數、流程時間與環境。真實資料及量測原始輸出放私有位置。

## Out of Scope

排程、外部通知、公開金融資料、刪除歷史、額外主機採購、NAS、異機及斷電還原。

## Further Notes

[原 backlog 與各項完成條件](../../docs/DEVELOPMENT_BACKLOG.md) · [備份現有介面](../../local/backup.py) · [精確搜尋預算](../../local/semantic.py)

- [P2-06 盤點容量、增長與封存候選](issues/01-storage.md)
- [P0-03 可攜的私有研究封存與還原](issues/02-restore.md)
- [P2-05 量測精確搜尋的成本與容量上限](issues/03-scale.md)
- [OPS-01 分階段手動更新到已稽核的私有研究版本](issues/04-manual-update.md)
- [來源收據格式](issues/05-receipts.md)
- [OPS-01 手動盤後預覽輸入覆蓋](issues/06-preview-input.md)
- [OPS-01 聯集匯入獨立回歸](issues/07-union-import-test.md)
- [P0-03 同機兩顆實體磁碟的封存與還原](issues/08-independent-media.md)
