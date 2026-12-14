# M3-01　季度綜合損益表私有匯入

**Status:** resolved

**Blocked by:** 本票已取得四組所需原件及同期間發行人報表。

從 `15f72d9fe3c1c6a2558734abb86f3da4b7d82367` 開始。依 [P1-03](../../../docs/DEVELOPMENT_BACKLOG.md#p1-03季度財報)
與 P1-02。參考封存分支的季度契約，按現行 dev 驗證。資產負債表、現金流量表及其他產業另追。

- 本票交付私有離線 CSV、取得紀錄與發行人核對紀錄的匯入，限已核實的上市／上櫃一般業與上市金融、保險業。未支援的組合拒絕讀取。
- 以 CLI、SQLite、未裁剪事實、研究稽核及還原為工程驗收邊界。驗證負值、缺值、欄位漂移、異業、期間、尺度、修訂、同時衝突、舊版重讀與失敗保全。
- 逐來源核對目錄、授權與資源。另記 WSL 實際取檔、欄位、時間、獨立報表逐欄核對與待補件。工具能核對數值及證據關聯，不能代替人工核實原報表範圍、單位與權利。

## 2026-12-14 WSL2 驗收

[來源及權利](../../../docs/DATA_SOURCES.md#季度綜合損益表) 與[操作方式](../../../docs/QUARTERLY_STATEMENTS.md)。
四組透過 HTTPS 取回 HTTP 200 CSV，出表日均為民國 115 年 12 月 14 日，年度／季別為 115／3。
每組選一家公司，依發行人原始報表的前九月累計欄，核回新台幣仟元及每股新台幣元，零容差。

| 資料集 | 列數 × 欄數 | 原報表定位 | 相符／核對 |
| --- | --- | --- | --- |
| 91998 | 1053 × 33 | [合併第 6 頁](https://www.mediatek.com/hubfs/MediaTek-Assets/Pdfs/Financial%20Reports/2026/Q3%20Consolidated%20Report.pdf) | 4／4 |
| 94853 | 893 × 33 | [合併第 5 頁](https://www.sas-globalwafers.com/wp-content/uploads/2026/05/GlobalWafers_2026Q3-consolidated-financial-statement_CN.pdf) | 4／4 |
| 91995 | 10 × 25 | [個別第 5 頁](https://www.bok.com.tw/zh/-107?_com_khb_announcearea_AnnounceListN_INSTANCE_dsew_fileID=1301958&p_p_cacheability=cacheLevelPage&p_p_id=com_khb_announcearea_AnnounceListN_INSTANCE_dsew&p_p_lifecycle=2&p_p_mode=view&p_p_resource_id=download&p_p_state=normal) | 3／3 |
| 92000 | 5 × 26 | [個別第 6 頁](https://www.firstins.com.tw/download/dGna09/file/%E7%AC%AC%E4%B8%80%E4%BF%9D115Q3%E8%B2%A1%E5%A0%B1.pdf) | 3／3 |

其他候選的 HTTP 403、TLS 錯誤及閱覽器要求密碼均停止，不納入成功數。只保存私有核對值、定位與雜湊。
四組使用同一個新 ledger，顯示上限 0，逐版研究與稽核。整組封存、驗證及還原後再比對目錄，
15 次 CLI 均退出 0，共 4 版、14 筆事實。未驗其他公司、其他期間、其他欄位及與月營收混庫。

先見缺匯入模組與審閱參數。重現全缺、同時衝突、未來核對、較早版本重播、取得欄位型別、
版本替換及非獨立審閱網址問題。專用 Python 3.11 執行 `python -m pytest -q`，
選取 `local/tests/` 下的 `test_quarterly_import.py`、`test_official_sources.py`、
`test_source_revisions.py`、`test_research_history.py`、`test_financial_units.py`，
共 72 項及 38 個子測試通過，退出 0。

雙軸審查後重現同時互斥的核對可經較早截止登錄，以及明示缺值版本更正時稽核無法辨識父列。
登錄及重播現在重算核對結果與時間，檢查來源欄位、單位與期別。登錄和父原件稽核共同辨識缺值。
同五份測試 76 項、45 個子測試通過，WSL 私有四組重播仍為 14／14，15 次命令均退出 0。

複審補驗不同時區字串表示同一核對時間、定義別名、手工更正攜入舊審閱及空公司列日期。
同五份測試 77 項、48 個子測試通過，私有四組 14 欄仍全部相符，15 次命令均退出 0。

手工補正不得將舊 CSV 欄位定位帶入新值。先重現錯誤指向舊雜湊、資料列及出表日，修正後核對新事實
指向更正通知。同五份測試 77 項、51 個子測試通過。四組私有驗收仍為 14／14，15 次命令退出 0。

另以已正規化輸入重現 6 個列號或日期異常。現在核對公司資料列位置、明示缺值、文件與期末及出表日期。
同五份測試 78 項、57 個子測試通過，私有 14 欄相符且 15 次命令退出 0。未對手改後的整份檔案作真偽鑑定。
