# M2 交易日曆 05　TPEx 官方日曆與例外查核

**Status:** resolved

**Blocked by:** 無。TPEx 的規章、年度安排與原件可獨立核對。

基準 `6971010aa2f2e5024ebb154887d0ddf2764d5690`。上櫃股票的日曆需對照櫃買中心年度公告、股票交易週期、業務規則第 41 及 42 條、銀行假日公報與適用例外。年度表單列的給付結算日依股票交易系統欄判讀。已確認的原件及其適用權利、取得與首次保存時間均定位於私有 manifest。[櫃買中心年度公告](https://www.tpex.org.tw/storage/eb_data/11411/11400754581.html) · [上櫃成交資料目錄 11370](https://data.gov.tw/dataset/11370)

通過條件是四日人工表的逐日開休市相符、樣本前後邊界保持未知、證據保存前的截止不提前採用。續驗對照早晚截止、兩股各開市日的原件與交易日分母。

## 2026-12-13 驗收

macOS arm64、Python 3.11.11。基準 `uv run --locked python -m local.check` 通過 531 個測試及 241 個子測試。依既有核准保留的證據包重讀九份原件及參考擷取紀錄，從 PDF 重新擷取公報文字。以原票四日人工表驗證實際 CLI，另測前後邊界、保存前截止及單一原件變動。三次正常執行退出 0；變動私有公報副本後 CLI 退出 2，既有輸出的 SHA256 維持相同。恢復原件後 `.venv/bin/python local/private/tpex-calendar-proof/verify.py local/private/tpex-calendar-proof/replay-01.json` 退出 0。命令位於同目錄 `commands.jsonl`。

續驗單獨核對政府目錄 11370 留存的原始全檔、來源收據與樣本日，使用 `local.calendar_coverage --market tpex` 重跑早晚截止，各兩次退出 0，逐次雜湊位於 `local/private/tpex-11370/commands.jsonl`。初次沿用含事件錨點的參數時，CLI 正確拒絕從單日查詢事件後序列；改用日期查詢後符合人工預期。此單日驗收只採該份政府目錄全檔。

可重播範圍限已保存版本。年度公告與部分網頁僅有核讀紀錄，核讀依據與實際持有的原件分列於 manifest。盤中異常、個股停牌、樣本外例外及更早截止的歷史版本仍須各自舉證。


另以原票的七日及八日區間重驗。七日與八日區間各自包含五開二休與六開二休的人工預期；八日早截止有一日尚未知。保留年度、公報及法規證據，只採政府目錄 11370 與核准的每日 11371 原件作成交佐證。三種情境各重跑兩次，按股票、交易日、來源與 SHA256 重新正規化每日原件，核回該日確有觀察。命令、雜湊及可重跑程序位於私有包 `local/private/tpex-span/`。這段抽檢未使用後來的個股月表作數值參考。

候選 `16cd136` 執行完整 `uv run --locked python -m local.check` 通過 531 個測試及 241 個子測試。重讀公報需要 macOS 的 Swift 及 PDFKit。移至另一個已核准的私有工作區時，需要一併提供原有的 `m1/review-fixes/acceptance/tpex/runs`、`followup-close/da2a87e-series/tpex/`、原件與來源收據 `followup-close/open-receipts/data02/manifest.json`、`open-calendar02/`。將命令紀錄中的解譯器、研究根目錄、日曆與輸出位置替換為該機相對應的私有位置。
