# M2 交易日曆 06　兩系統的真實私有整合驗收

**Status:** resolved

**Blocked by:** [逐日覆蓋](01-daily-coverage.md)、[缺口原因](02-gap-evidence.md)、[交易日與報價序號](03-session-ordinal.md)、[上市官方樣本](04-twse-evidence.md)與[上櫃官方樣本](05-tpex-evidence.md)均已合併。

基準 `f322c62624f1858e02d0e7d916bf9664e74fe1d0`。以同一候選及指定股票，從已保存原件、日曆、研究報告到事件入口，逐日核對市場判讀、原行情、各股缺口與首次保存的事件。早晚截止須保留各自能證明的觀察；較長期間不能補值或推定行情的金額單位。

## 2026-12-13 驗收

macOS arm64、Python 3.11.11。基準 `uv run --locked python -m local.check` 通過 531 個測試及 241 個子測試。保留原票事前人工預期的原始 SHA256；候選兩市場的基準、擴充前與擴充後共 16 次事件及日曆 CLI 均退出 0。六份日曆及四份事件報告，已逐一核對原始 CSV、研究版本、來源、日期、股票、首次保存時間、原件與報告雜湊、各狀態分母及事件錨點。

原票的單日事件區間曾將第 5、20 日一併列為日曆未知。交易日曆 03 已修正區間判定。本次先重現該兩項舊預期的差異，再依單日區間至多一個交易日，分別核對第 1 日為未知、第 5 與 20 日超出區間。原封存預期未更動，候選的獨立檢查與差異說明保留在私有工作樹。

依續驗範圍重跑兩市場七至八日的早晚截止，核對各股每日觀察及實際第 5 個交易日與報價序號，證據不足的日子保留缺口。原件、研究目錄與來源收據定位見 04、05；私有驗證包的 `calendar-acceptance/replay.py <原始私有根目錄>` 與 `verify-current.py <原始私有根目錄>` 可在此候選使用專案解譯器重跑，命令與退出碼在 `execution.json`。七日區間的原截止從新日曆保存前跨至保存後。兩市場各自的早、晚截止均重播兩次，逐日核對市場、個股、事件交易日序號與報價序號，收據見 `seven-day-cross-market/commands.jsonl`。八日另有 `replay-twse-closing/commands.jsonl`、`tpex-span/commands.jsonl` 記錄延伸期間。此驗收的結論限有原件的版本與日期。M1-09 的行情尺度與獨立七欄參考，以及移機復原依原票驗收。

候選執行 `uv run --locked python -m local.check` 及 `uv run --locked python -m local.check --frontend` 均成功，Python 531 個測試與 241 個子測試、前端 55 個測試通過。
