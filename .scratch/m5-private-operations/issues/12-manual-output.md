# M5-12　防止獨立研究改寫手動更新的版本目錄

**Status:** resolved

**Parent:** [OPS-01](../../../docs/DEVELOPMENT_BACKLOG.md#ops-01完整手動更新流程) · [M5-04](04-manual-update.md)

**Blocked by:** 無。基準 `57c281e`。在還原副本的手動目錄跑獨立研究，
命令成功後目錄稽核卻報 `unpublished_manual_run`。

## 驗收條件與邊界

- 由 `local.manual_update` 提升成功的版本，以及提升中斷留有手動標記的版本，
  都須阻止 `local.research` 直接寫入同一輸出目錄。首版也要保護。說明另選研究輸出位置。
- 在鎖內、登錄輸入與產出新版本之前停止。原成功指標、版本和待續標記保持不變，原工作仍可重送。
  手動更新可從已驗版本讀取語意快取。一般研究仍能在獨立目錄追加版本。
- 公開 CLI、目錄稽核及原工作續跑驗證合成案例。WSL 另在兩市真實私有還原副本
  核對拒寫、重送、舊截止、語意快取與整組還原。無法證明到件穩定性或正式修訂。
  不修復既有毀損目錄，不修改舊歷史、研究定義或公開資料。

## 驗收紀錄

2026-12-23 以 WSL2、Python 3.11.14、uv 0.9.26 驗收。合成一檔首版及中斷案例先各確認
`ValueError not raised`。調整 `local/bundle_audit.py`、`local/manual_candidate.py` 及 `local/research.py`，在取得輸出鎖後，開啟 ledger 前，
檢查手動標記、指標與前版報告。`local/tests/test_manual_update.py` 驗證拒寫後能續跑。
以下合成回歸 159 項、26 個子測試，退出 0。

```bash
uv run --locked python -m pytest -q local/tests/test_manual_update.py local/tests/test_research.py   local/tests/test_bundle_audit.py local/tests/test_portable_backup.py --tb=short
```

[兩市四個交易日](../../../docs/MANUAL_UPDATE.md#四個交易日與獨立研究目錄)的實際還原副本，
原先獨立研究成功後稽核失敗。修正後每市各拒絕一次，原目錄內容與稽核相同。
在另選目錄重播四個截止，數值事實、兩類提醒與行情定位都相符。另驗手動候選讀前版快取。
本機從保留原件的 WSL 工作區執行 `python3 "$EVIDENCE/ops-close23-fixed.py"`，退出 0。
44 次 CLI 含 42 次成功、兩次預期拒寫。EVIDENCE 指向私有交接的腳本目錄，
原件、備份及版本對照只留本機。未實測正式更正與長期到件。
