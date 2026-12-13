# M2 交易日曆 05　TPEx 官方日曆與例外查核

**Status:** resolved

**Blocked by:** 無。TPEx 的規章、年度安排與原件可獨立核對。

基準 `6971010aa2f2e5024ebb154887d0ddf2764d5690`。上櫃股票的日曆需對照櫃買中心年度公告、股票交易週期、業務規則第 41 及 42 條、銀行假日公報與適用例外。年度表單列的給付結算日依股票交易系統欄判讀。已確認的原件及其適用權利、取得與首次保存時間均定位於私有 manifest。[櫃買中心年度公告](https://www.tpex.org.tw/storage/eb_data/11411/11400754581.html) · [上櫃成交資料目錄 11370](https://data.gov.tw/dataset/11370)

## 2026-12-13 驗收

macOS arm64、Python 3.11.11。基準 `uv run --locked python -m local.check` 通過 531 個測試及 241 個子測試。依既有核准保留的證據包重讀九份原件及參考擷取紀錄，從 PDF 重新擷取公報文字。以原票四日人工表驗證實際 CLI，另測前後邊界、保存前截止及單一原件變動。三次正常執行退出 0；變動私有公報副本後 CLI 退出 2，既有輸出的 SHA256 維持相同。恢復原件後 `.venv/bin/python local/private/tpex-calendar-proof/verify.py local/private/tpex-calendar-proof/replay-01.json` 退出 0。命令位於同目錄 `commands.jsonl`。

續驗單獨核對政府目錄 11370 留存的原始全檔、來源收據與樣本日，使用 `local.calendar_coverage --market tpex` 重跑早晚截止，各兩次退出 0，逐次雜湊位於 `local/private/tpex-11370/commands.jsonl`。初次沿用含事件錨點的參數時，CLI 正確拒絕從單日查詢事件後序列；改用日期查詢後符合人工預期。此單日驗收只採該份政府目錄全檔。

可重播範圍限已保存版本。年度公告與部分網頁僅有核讀紀錄，核讀依據與實際持有的原件分列於 manifest。盤中異常、個股停牌、樣本外例外及更早截止的歷史版本仍須各自舉證。
