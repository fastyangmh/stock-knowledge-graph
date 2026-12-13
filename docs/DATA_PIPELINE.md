# 資料處理管線｜Data Pipeline

[文件中心](README.md) · [資料模型](DATA_MODEL.md) · [官方資料來源](DATA_SOURCES.md)

本文件保留向後相容的 TW50-only 流程；**示範資料與正式資料分開**。不依賴名單的現行入口請先看 [私有研究流程](PRIVATE_RESEARCH.md)，可直接指定代碼，無須等待指數名單。官方端點尚未完成線上全量驗證。

## 1. 資料流

```mermaid
flowchart TD
  S["核准的資料集與使用條件"] --> C["collect_official：下載／校驗／SHA256"]
  C --> R["local/private/official：不可變快照與 manifest"]
  U["有權使用的 TW50 日期有效名單"] --> N["official_import：欄位正規化及 50 檔覆蓋檢查"]
  R --> N
  N --> J["local/private/normalized.json"]
  J --> D[("SQLite")]
  D --> E["Semantic：向量快取／相似度／證據"]
  E --> G["Lifecycle：選出有限展示子圖"]
  G --> P["私有 preview JSON／完整驗證"]
  P --> H["人工核對公開權利、日期、單位、署名"]
  H -->|"另行受控發布"| W["公開 data/ → GitHub Pages"]
```

## 2. 第一次驗證：完全離線的虛構示範

在 Repository 根目錄：

```bash
uv sync --locked --extra dev
uv run --locked python -m local.check
```

或手動檢查各階段（只寫入臨時檔）：

```bash
uv run --locked python -m local.pipeline all \
  --db /tmp/stock-graph-demo.db \
  --input local/sample_data.json \
  --output /tmp/stock-graph-demo-json \
  --lifecycle
uv run --locked python -m local.pipeline validate --output /tmp/stock-graph-demo-json
```

這裡的 `similarity` 是字元 bigram baseline；真實語意模型需指定 `--semantic`，且首次使用可能下載模型。

## 3. 官方資料（只做人工私有預覽）

前提：已逐資料集確認使用與公開限制，且已有具適用權利、帶生效日期的台灣50名單。不能直接以 ETF 持股或目前網頁當作歷史成分股。

```bash
# 1. 下載已啟用、逐筆審核的官方 CSV → 私有不可變快照
uv run --locked python -m local.collect_official

# 2. 以當日名單篩選「同一天擷取」的快照，要求涵蓋 50 檔
uv run --locked python -m local.official_import \
  --universe local/private/tw50.csv \
  --as-of YYYY-MM-DD

# 3. 在隔離 DB 進行本地語意分析、裁剪並輸出私有預覽
uv run --locked python -m local.pipeline all --semantic \
  --input local/private/normalized.json \
  --db local/private/official-preview.db \
  --universe local/private/tw50.csv --as-of YYYY-MM-DD \
  --lookback-days 90 --threshold 0.65 --lifecycle \
  --output local/private/preview

# 4. 再次驗證輸出；不會推送正式網站
uv run --locked python -m local.pipeline validate --output local/private/preview
```

**把 `YYYY-MM-DD` 換成擷取當天台北日期。** 上述指令是正式資料條件滿足後才能使用的流程範本；現在不能假設官方來源可下載、名單已授權或月營收每日都有新數據。來源頁面與端點見 [資料來源清單](DATA_SOURCES.md)。

## 4. 轉換規則

- 每份來源要有 provider、資料集與授權連結、擷取時間；下載以 SHA256 內容雜湊命名，成功才更新 retrieval manifest。
- 公司和月營收 CSV adapter 會核對官方欄位、民國日期、資料年月、千分位、空值、重複紀錄和 50 檔覆蓋。
- `available_at` 使用資料**實際觀察到可得**的時間；不把月份期末日當成公告時間。當日快照不應被當作歷史當時已可見的資料。
- 金額在單位未核對前以 `source_reported` 保存；零與缺值意義不同。價格已由獨立 `market_prices` 及 `research` 模組整合；籌碼／季報／重大訊息的正式 adapter 仍未完成。
- 一篇文件可以對應多檔股票；文件更新以 ID／內容雜湊配合 SQLite 快取。資料不是每天全量重複造節點。

## 5. 向量與關聯的重算條件

- 模型名稱、revision、輸入版本、文件 hash 一致時，重用 Embedding。
- 全部有效向量命中時不載入模型；文件、股票映射、Top-K 和門檻等也沒變時，可重用既有關聯（`graph_reused=true`）。
- 文件變動需要更新向量；股票對應或演算法參數變動可能需要重建關聯。
- 目前使用有界候選的**精確** Top-K，記憶體約 O(NK)，運算仍可能 O(N²×向量維度)。`--max-pairs` 預設 2,000,000，必要時以 `--lookback-days` 縮小範圍；不是 ANN。
- 圖譜生命週期（`--lifecycle`）限制展示節點與連線；SQLite 的原始歷史資料仍保留。

## 6. 完整資料品質閘門

在開放資料集、授權證明、股票涵蓋、公告／擷取時間、日期合法性、單位、原始快照與 JSON 端點完整性均確認前，僅允許私有預覽。若資料集失敗或不完整，**停止，不用昨天資料或示範資料偽裝今天的成功更新**。

正式發布作業詳見 [部署與維運](OPERATIONS.md)，權利與來源限制詳見 [安全與資料授權](SECURITY_AND_LICENSING.md)。

## 不依賴指數名單的現行入口

上方 `--universe` 流程仍保留；現在也可 `local.official_import --symbols <代碼...> --as-of <實際快照日期>`。公司／月營收資料不再強制提供50檔名單。新版 adapter 為每筆財務指標保留 `source_id`，在 metadata 保存來源快照 SHA256／擷取時間；接續 `local.research` 產生私有版本。完整契約、行情驗證與重跑方式見 [PRIVATE_RESEARCH](PRIVATE_RESEARCH.md)。舊 `local.pipeline` 不會自動啟用新的 observation ledger，不要把兩個入口的歷史保證混為一談。

### 公司與月營收的整批收集

使用 `local.collect_official --symbols <股票代碼> ... --output-dir <私有目錄>` 核對各來源全檔、日期分布與指定股票覆蓋。公司出表日、營收資料年月與實際取得日分別保存。只有所有來源完成驗證後才更新 `retrieval_manifest.json`。失敗原因保存在同目錄的 `retrieval-failure-*.json`；可歸屬單一來源時另記 URL、狀態與捕獲內容。部分回應只記已取得片段的雜湊。

從成功批次依序執行 `local.official_import`、`local.research --analysis none`、`local.bundle_audit`。來源實際取得日用於匯入的 `--as-of`。完整收據與正規化產物保存於私有目錄。

### 行情全檔與失敗收據

執行 `local.market_prices --market twse --symbols <股票代碼> ... --expected-date <交易日> --db <私有資料庫> --output <私有快照目錄>`。預期日期用於核對來源的全檔交易日。各次成功觀察另存以內容雜湊定名的收據，最新報告的 `receipt_path` 可定位該次版本。先前格式的最新報告仍然可讀。成功報告含全檔輪廓、所選股票的驗證結果及 HTTPS 回應資訊。使用 `--input` 重讀已保存檔案時會記錄為本機取得。錯誤收據另存於快照目錄。

`local.research` 以 `--prices-db`、`--price-snapshots` 與 `--trade-date` 核對原件並附上行情；最後對新研究版本執行 `local.bundle_audit`。

上櫃單市場驗收使用經核准的私有 registry，以 `local.collect_official --registry` 及 `local.official_import --registry` 取得對應公司的財務輸入；兩處傳入同一份 registry 和股票代碼。再用 `local.market_prices --market tpex` 取得固定日行情。執行 `local.research --price-market tpex`，並指定同一份 `--prices-db`、`--price-snapshots` 與原件日期 `--trade-date`，最後對該研究庫執行 `local.bundle_audit`。所選股票與市場須與財務輸入一致。[M1-07 驗收](../.scratch/private-research-ready/issues/07-tpex-market-source.md)

## 月營收單位轉換

`local.official_import --unit-evidence` 依來源、股票、月份及原件 SHA256 套用已核對的 TWD 仟元單位，保留原始數值與期間。範圍外的資料保留原單位。參考文件與獨立 ledger 的使用方式見[財務抽檢](FINANCIAL_REVIEW.md)。
