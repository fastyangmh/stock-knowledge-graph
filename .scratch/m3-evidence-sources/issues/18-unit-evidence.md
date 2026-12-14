# M3-18 單位佐證寫入前的新聞來源檢查

**Parent:** [P1-02](../../../docs/DEVELOPMENT_BACKLOG.md#p1-02單位公告與人工抽檢)

**Status:** resolved

**Blocked by:** 無。依 [M3-14](14-news-index.md) 已合併的已知來源比對。

基準 8504479d9bf7bb15a640e2fb2b173942764bd471。承接 PR #33 的單位證據審查。只處理月營收單位換算、行情單位審閱寫入及
有載入行情的私有研究。不得改變名單、倍率、行情交易範圍、指標或統計定義。

## 驗收與測試邊界

- 以 `local.official_import` 及 `local.market_prices.ingest` 驗證。綁定單位的佐證若明指
  已知新聞來源，必須在寫檔與入庫前拒絕，既有合法產物不變。兩入口本身無研究庫可查，
  不負責判定未知網址與單獨雜湊的真實身分、佐證可信度或獨立性。
- 以 `local.research.run`、研究目錄及 SQLite 驗證。使用同庫已登錄的新聞原件或快照
  雜湊作行情單位佐證時，即使報告截止早於新聞首次登錄也要拒絕。不產生新版本或
  更新指標，不殘留本次新登錄。正常早截止研究不顯示未來新聞，重送保留首次登錄。
- 保留舊檔，既有單版與整組驗證仍檢查來源。合成反例驗錯誤路徑，私有 11546 原件
  驗截止回歸。無前端、正式行情尺度或獨立抽檢新結論。M1-09 保留待補。

## 工程驗收

WSL2 Python 3.11.14。先重現月營收寫出換算檔、行情寫入和早截止兩種雜湊繞過。
修正後七檔 195 項和 240 個子測試通過，退出 0。以合成 CSV 經本版行情 CLI 合法寫入、
錯誤佐證重送及基準版錯誤佐證寫入，分別退出 0、1、0。既有庫、最新成功報告和收據
位元組均不變。舊行情庫可讀，引用錯誤佐證的研究停止，最新版本指標不變。
私有新聞回歸與完整驗收見本票 PR。

```bash
uv run --locked python -m pytest -q --tb=short local/tests/test_news_index.py local/tests/test_financial_units.py local/tests/test_market_unit_review.py local/tests/test_research_history.py local/tests/test_research_facts.py local/tests/test_portable_backup.py local/tests/test_market_prices.py
uv run --locked python -m local.check
```
