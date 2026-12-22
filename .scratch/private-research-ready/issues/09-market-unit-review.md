# M1-09　行情單位與交易範圍抽檢

**Status:** needs-info

**Blocked by:** 兩市場原交易日同範圍獨立七欄原值，以及早版逐欄產製定義。行情工具的前置票 06、07 已合併。

基準 `f37d2a8fa21e574567c036061725da841929cdb3`。工程驗收涵蓋七欄差異報告、證據式版本定義、舊版重播、提醒與事件的比較範圍。實際尺度須另以兩市場各兩檔同股同日的獨立原件核對。

## 工程驗收

macOS arm64、Python 3.11.11。基準 `uv run --locked python -m local.check` 通過 531 個測試、241 個子測試。採用原票的合成入口，先觀察缺少審閱參數與不同定義仍被比較的失敗。另先重現相同行情檔換一種編碼會被當作獨立參考，以及兩個交易範圍的提醒被合為同一事件。

- `.venv/bin/python -m pytest -q local/tests/test_market_unit_review.py` 通過 12 個測試及 16 個子測試。兩市各兩個合成股號另經正式匯入與抽檢 CLI，七欄全相符、單欄有差、無參考三種情境分別退出 0、2、2。
- `uv run --locked python -m local.check` 與 `uv run --locked python -m local.check --frontend` 均成功，543 個 Python 測試、257 個子測試及 55 個前端測試通過。Chromium 已跑 `scripts/event_browser_smoke.py --live-http` 及 `scripts/event_facts_browser_smoke.py`。
- 交易日曆 06 的私有日曆及事件 16 次重播通過，沿用原票的首次事件及原件核對。兩市場真實行情按封存的原交易日、原截止與參考清單各重播兩次，均得到待補參考的退出碼 2，報告雜湊與封存一致。

審查後已增測逐欄來源定位與各自交易範圍、缺少個股行情時的報告、同一網址不同呈現方式、無幣別代碼，以及審閱原件晚於觀察的情況。原截止僅採用觀察當時已取得的單位證據。

## 待補資料及重驗

兩市場均需早版逐欄交易範圍、價格幣別與成交金額尺度，以及同日兩股七欄的獨立原件、取得依據與逐欄定位。上市另需成交金額取整與計筆依據，上櫃另需能辨識是否沿用相同收市小計的上游紀錄。取得後依 [行情文件](../../../docs/MARKET_PRICES.md) 建立參考清單，沿用私有原票保存的 `formal-dec05-01/commands.json` 執行 `local.market_review`。逐欄驗完後再驗依賴票 M1-10。
