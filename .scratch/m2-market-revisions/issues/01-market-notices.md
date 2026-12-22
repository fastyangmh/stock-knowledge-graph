# M2 行情修訂 01　在行情庫重播可追溯的來源通知

**Status:** resolved

**Blocked by:** 無。正式交易所通知與所指原檔另依 [02](02-exchange-evidence.md) 補驗。

**Parent:** [P2-04](../../../docs/DEVELOPMENT_BACKLOG.md#p2-04修訂與撤回)

基準 6c2a5cd9aed98ef42c92a07bd10bc892bf63a0ee。依 P2-04、[價格歷史 02](../../m2-price-history/issues/02-revision-ledger.md)
和封存分支 775e4f0 的 m2-market-revisions 規格。沿用行情來源、單位、交易範圍與未還原價格。
將經人工確認的單股、單日、單來源整筆更正、撤回及重發綁定具體版本及原件。
一般日檔缺列、重抓舊檔不視為撤回或重發。不推算行情首次本地登錄或公告時間。

## 驗收與測試邊界

- 私有行情 CLI、read_prices 與 SQLite 實庫。驗證舊庫、兩市、通知鏈、來源範圍、早晚截止、
  公告／生效／觀察／首次登錄、待生效、同時衝突、重送、晚到與缺件。失敗後保全舊成功。
  雜湊和來源網址無法證明通知真偽，原件內容與行為須人工審閱。
- 研究入口、提醒、版本稽核及事件讀者。驗證未裁剪事實、採用或缺值原因、通知時間、
  舊版本及首次保存不回寫。單版稽核不替代原檔核對。
- 整組備份與還原。從行情庫與必需原件重播，含沒有研究版本引用的通知。驗證缺件停止。
- WSL 私有兩市場實際日檔各兩股重播、早版與事件、稽核與還原。合成測試獨立驗證通知和多日情境。
  本機無先前兩日私有原件，不以重抓最新檔替代舊日或獨立單位驗證。

## 驗收結果

2026-12-14 WSL2 x86_64、Python 3.11.14。見[操作與回復](../../../docs/MARKET_PRICES.md#行情來源明示更正撤回與重發)
及[事實版本](../../../docs/RESEARCH_FACTS.md#行情通知與截止重播)。先重現晚到舊檔覆蓋、CLI 缺少通知與截止參數、
事實缺通知識別碼、撤回導致提醒少讀歷史、未引用的損壞原件仍能封存。新增更正／撤回／重發與衝突案例。
重算雜湊後仍須核對明示修訂、價量判讀及原件。舊版無通知的純展示圖與完整事實均保留。

```bash
uv run --locked python -m pytest -q --tb=short local/tests/test_{*market*,*event*,*alert*,*research*,*backup*,*news*,bundle_audit,calendar_coverage}.py
uv run --locked python -m local.check --frontend
```

20 檔焦點測試 467 項及 378 個子測試通過，退出 0。完整檢查及候選對照見 PR。

WSL 私有原件分市處理。取政府目錄所列 [11549](https://data.gov.tw/dataset/11549) 與
[11371](https://data.gov.tw/dataset/11371) 各一次，依[開放授權](https://data.gov.tw/license)保留來源署名。
13:49 UTC 均 HTTP 200，兩份全檔交易日均為 2026-12-14。上市 1,400 列 11 欄，上櫃 1,023 列 16 欄。
各選兩股，搭配各市場已保存的產業分類。從 6c2a5cd 匯出舊程式建立各市第一版。
新讀者核對舊版、重送及早截止，每股七欄逐項核回日檔，保持 `source_reported` 與 `local_file_unverified`。
兩市共 34 次 CLI 成功，各市 3 版研究、8 份首版檔案未變，各 35 檔、37 引用整組還原相符。
每市 1 份事件報告，單日未觸發事件。首次基準保存、真正的多日提醒窗口及通知鏈以合成情境驗證。

WSL Playwright 1.66.0、Chromium headless 160.0.8195.19 執行
`scripts/event_facts_browser_smoke.py` 的 9 項合成資料檢查，退出 0。
涵蓋完整、混合、舊版及純舊版、390 px 行動版與 HTTP 私有檔案隔離。頁面錯誤 0。
瀏覽器工具獨立載入，未更改專案依賴。

## 通知驗證失敗摘要補驗

基準 `3cae03c`。依 P2-04 及[通知驗證契約](../../../docs/MARKET_PRICES.md#行情來源明示更正撤回與重發)，
補驗更正通知內單位審閱的交易範圍不是字串，以及通知 JSON 巢狀層次超出讀取能力的情況。
驗證被拒時保留一份 `notice_validation` 私有失敗摘要，不收錄通知文字、證據或替代檔。
拒收後舊版查詢結果與最近成功指標仍可用。未變更有效通知的處理、研究定義或原件權利。

用行情 CLI、既有歷史讀者與私有報告驗證失敗保全與修正後重送。測試用合成通知，
不替代 [02](02-exchange-evidence.md) 的正式通知驗收。檔案系統與鎖定失敗另查終端。

2026-12-17 WSL2 Python 3.11.14。先重現交易範圍為陣列及物件時出現 `TypeError`，
巢狀 JSON 讀取時出現 `RecursionError`，三者皆漏寫失敗摘要。先驗交易範圍型別，
僅將解碼器的遞迴深度錯誤轉成驗證錯誤。四個行情測試檔共 129 項測試、118 個子測試通過。
另用合成資料執行 12 次 CLI，3 次預期拒收各產生一份摘要，9 次成功。
修正後同一份通知登錄兩次僅存一份，前後截止各讀到對應版本，原成功指標未變。

在 WSL 專案根目錄執行，兩個命令均退出 0。

```bash
uv run --locked python -m pytest -q --tb=short local/tests/test_market*.py
uv run --locked python -m local.check
```

獨立 CLI 驗收在空白私有目錄執行，沿用[通知參數](../../../docs/MARKET_PRICES.md#行情來源明示更正撤回與重發)。
合成輸入取自 `local/tests/test_market_notices.py` 的 `CSV`、`FIXED` 及
`test_market_unit_review.py` 的 `definition(FIXED)`，全程沿用同一組 `--db`、`--output`。
這台 WSL 的私有驗收腳本為 `wsl-goal/notice-verify-1217.py`，從工作樹根目錄用
`uv run --locked python - < "$SCRIPT"` 執行，將 `SCRIPT` 指向該檔的完整路徑，腳本退出 0。

1. 以 `uv run --locked python -m local.market_prices --market twse --symbols 1000 --expected-date 2020-01-02`
   加入 `--input` 登錄原檔，以 `--known-at` 查原觀察，保留此截止及兩個雜湊。兩次均退出 0。
2. 用此截止作為更正通知的三個時間，以 `--notice`、`--notice-evidence`、`--input` 登錄。
   依序測試替代審閱的交易範圍為空陣列、空物件，以及通知 JSON 含兩千層巢狀陣列。
   每次登錄退出 1，接著各用原截止查詢一次，退出 0。核對三份摘要、原觀察及成功指標。
3. 移除不適用的單位審閱，以原定義登錄有效合成更正兩次，分別查最新與原截止。
   四次均退出 0，只有最新截止採用替代檔。
