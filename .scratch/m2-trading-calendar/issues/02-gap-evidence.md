# M2 交易日曆 02　個股與擷取缺口證據

**Status:** resolved

以 [01 逐日覆蓋](01-daily-coverage.md) 為基礎，基準 `f4dac6657badb0a66858d26baa2c978faff04c0c`。每股、每個開市日的缺列、缺收盤、停牌與無成交須依證據判讀。已知的應到時間、擷取失敗及缺件清單各自列出。截止前尚不可得的證據不得改變舊日報告。

## 2026-12-13 驗收

macOS arm64、Python 3.11.11。基準 `uv run --locked python -m local.check` 通過 508 個測試及 223 個子測試。先以真實 CLI 重現不支援 `--gap-evidence`，再實作到通過。另重現已知截止後原先漏列應到時點。審查加入同日已有同儕報價仍誤將整批失敗歸為單股缺列原因，以及正成交金額與無成交公告矛盾的案例，兩者先失敗再通過。

候選 `315f05f` 執行 `python -m pytest -q local/tests/test_gap_evidence.py local/tests/test_calendar_coverage.py` 通過 24 個測試及 28 個子測試，以合成封存、實際 SQLite、原件雜湊及 CLI 驗證。完整 `uv run --locked python -m local.check` 通過 520 個測試及 235 個子測試，退出 0。真實官方日曆與個股案例依後續票另驗。
