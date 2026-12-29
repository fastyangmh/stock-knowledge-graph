# M1-15　私有擷取上市零股與盤後定價行情單

**Status:** resolved

**Blocked by:** 無。沿用 [M3-23](../../m3-evidence-sources/issues/23-financial-crawler.md) 手動 CLI，
供 [P1-02](../../../docs/DEVELOPMENT_BACKLOG.md#p1-02單位公告與人工抽檢) 核對成交差額。
[M1-09](09-market-unit-review.md) 的兩市獨立七欄與正式定義仍需另驗。

## 驗收條件與邊界

- 登錄 [11676](https://data.gov.tw/dataset/11676) 和 [11678](https://data.gov.tw/dataset/11678)。
  僅手動私有擷取與固定收據驗證。維持自動取得、再發布關閉，不匯入研究或改動行情。
- 只接受單一對應 TWT53U_ALL 或 BFT41U_ALL 的 CSV 檔名，日期有效且不晚於台北收件日。
  只記錄產製日，不參與交易日核對。批次含其中任一項且指定交易日須在連線前拒絕。
- 核對各自表頭、列寬、非空、代號不重複且為 4 至 12 位英數、名稱非空。
  成交股數或數量、筆數與金額須同列齊備或三欄皆空，原值限 1 至 20 位非負整數。
  三欄任一非零須有成交價，三欄明列零可無價。
  價格與揭示量同樣限 1 至 20 位非負整數，價格可另帶 1 至 20 位小數。保留空白與零的差異。
  分檔報告有完整三欄的列數與各欄原值合計，不推定數量倍率。拒收時不寫該來源收據與原件。
- 用合成回應驗 CLI 與失敗隔離，WSL 實取後以收據驗證、離線重播與獨立計算核對報告。
  另以兩版 11549 逐股試算成交差額，只記去識別化結果，無法證明交易日、盤別或獨立佐證。

## Comments

2026-12-23 在 WSL 先重現 CLI 不接受兩個編號，再重現缺值與錯誤資料被寫入。
補齊欄位檢查後爬蟲 74 項測試通過。兩份實際原件分別有 1,392 與 14,735 列，
其中 990 與 502 列有填報。逐欄重算、固定收據校驗、正反兩種順序離線重播均符合實取報告。
[當日兩版行情的差額](../../../docs/MARKET_PRICES.md#上市零股與盤後定價交易)尚未完全核回。

本機初版 c1b88ad 的回歸補測重現三欄明列零且無價時被拒收。修正後仍拒絕缺部分成交欄位、
成交非零無價、錯誤產製日期與重複代號，保留同批有效原件。影響範圍為 `local/` 下
`crawl_financial.py`、`listed_margin.py`、`listed_sessions.py`、`official_datasets.json`
與 `tests/test_crawl_financial.py`。依本票所在版本重跑，WSL2、Python 3.11.14、uv 0.9.26。

```bash
uv run --locked python -m unittest local.tests.test_crawl_financial
uv run --locked python -m local.crawl_financial --datasets 11676 11678
```

合成測試修正後含數值上限 76 項、實際擷取各退出 0。實際擷取會讀取當期資料。另在有本次私有封存的
WSL 專案根目錄，以原目錄結構還原兩份行情單與兩版日報，將 `comparison` 指向該批 comparison.json 後執行離線核對，退出 0。
驗收腳本、對照檔、收據及完整回歸報告僅在本機，版本與雜湊見本機 goal-progress.md。

```bash
PYTHONPATH=. uv run --locked python local/private/wsl-goal/session102.py "$comparison"
```
