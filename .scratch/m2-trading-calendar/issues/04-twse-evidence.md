# M2 交易日曆 04　TWSE 官方日曆與例外查核

**Status:** resolved

**Blocked by:** 無。年度表、週期與封存成交日可獨立核對。

基準 `2014bb88c84fab3f64ac558842650fb742947838`。本票驗收已保存的上市市場官方日曆證據。年度表須配合週期規則及實際成交日核對。日期未列於年度表時，須查當期週末、假日、例外公告與交易紀錄。僅辦理結算的日期不計入股票交易日。原定範圍之外保持未知。

來源為臺灣證券交易所上市市場，目錄定位、適用的使用條件、取得與本地保存時間，以及各版原件的 SHA256 均附於私有證據包。新公告如有變更須另存原版與取代關係，再按截止時間重播。[年度開休市 11761](https://data.gov.tw/dataset/11761) · [市場成交日 11672](https://data.gov.tw/dataset/11672)

## 2026-12-13 驗收

macOS arm64、Python 3.11.11。基準 `uv run --locked python -m local.check` 通過 531 個測試及 241 個子測試。使用原票的六份原件、授權及規則封存，於隔離私有目錄執行既有 `replay.py`。先變動成交檔副本，重播因 SHA256 不符而失敗；恢復原始 bytes 後退出 0。四日樣本由逐日人工預期、年度列、補行交易規則及成交列相互核對，包含開市與休市。此樣本無須套用另一期的例外。

另依原票後續採用的 11672 原件，使用 `local.calendar_coverage --market twse` 重跑早、晚兩個截止，各執行兩次。四次退出 0，同截止兩次輸出 SHA256 相同，市場與個股分母及逐日判讀均符合已保存的對照。截止後才保存的證據維持當時的未知狀態。命令與輸出只存在工作樹 `local/private/twse-calendar-proof/` 與 `local/private/replay-9595f3f/`。本票不以市場開市推定單一股票成交；兩市整體事件序列由 06 驗收。


候選 `9595f3f` 再執行 `uv run --locked python -m local.check`，531 個測試及 241 個子測試通過。四次真實重播的參數、退出碼及輸出 SHA256 位於 `local/private/replay-9595f3f/commands.jsonl`。第一批四日人工預期與原件定位分別見 `local/private/twse-calendar-proof/expected.json` 與 `manifest.json`。可從工作樹根目錄執行 `.venv/bin/python local/private/twse-calendar-proof/replay.py` 重讀六份原件。

樣本只判定整個交易日。盤中提早收市、個股局部停牌、災害公告的完整歷史及未保存的更正版本仍無完整證據。原件的精確發布時刻未知，時間截止依實際取得與首次保存時刻判定。
