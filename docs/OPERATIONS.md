# 部署與維運｜Operations Runbook

[文件中心](README.md) · [使用手冊](USER_MANUAL.md) · [資料管線](DATA_PIPELINE.md)

> **目前部署決策：** GitHub Pages = `Deploy from a branch`／`main`／根目錄；Linux/NAS **手動執行，不安裝排程**。GitHub Actions 測試不會阻止另一個直接 push 到 `main` 的行為。

目前另有 [不依賴指數名單的私有研究入口](PRIVATE_RESEARCH.md)。下方正式雙來源發布條件仍適用，但不再阻塞自選股票的私有處理。

## 1. 每次開始前

確認專案更新、依賴與本地測試：

```bash
git pull --ff-only
uv sync --locked --extra dev
uv run --locked python -m local.check
git status --short
```

- 本地測試報告：`local/private/check-report.json`（勿提交）。
- 若 `git status` 有不相關檔案，先自行檢查，不要讓發布工具代替你處理 Git 衝突。
- 保持真實金融來源快照、SQLite、模型快取、權利證明與 API 憑證在私有位置。

## 2. 盤後手動流程

自選股私有研究使用[分階段手動更新](MANUAL_UPDATE.md)。先準備已核實日曆及公司、月營收與行情原件，或明示使用已審核的來源。可停在研究階段檢視候選，稽核後才更新成功指標。下列步驟仍適用於另行核准的雙來源公開流程。

**尚未具備的先決條件：** 可適用於本專案的台灣50日期有效名單、實際官方端點線上驗證、資料單位／署名核對。這些條件未滿足時，僅能跑虛構示範或授權範圍內的私人測試。

正式條件滿足後：

1. 確認台灣交易日；檢查資料集當日是否真的出表。**18:30 是可調整的人工門檻，不是資料到齊保證**。
2. 逐來源下載並驗證私有快照：`uv run --locked python -m local.collect_official`。
3. 將當日快照與當日有權名單交由 `local.official_import` 正規化。
4. 使用 `local.pipeline all --semantic --lifecycle ... --output local/private/preview` 生成**私有** JSON，並執行 `local.pipeline validate --output local/private/preview`。
5. 人工檢查股票覆蓋、來源與授權、公告／可得時間、單位、相似度與連線證據、圖檔大小。
6. 只有在**另行確認可公開**後，才準備公開 `data/` 的完整有效輸出，再走下節手動發布。

完整參數示例見 [資料處理管線](DATA_PIPELINE.md)。`local.run_after_close` 是**私有預覽入口**，其 `--publish` 明確拒絕。沒有 cron／systemd timer；請勿自行視為已啟用每日更新。

### 雙市場盤後分析預覽

人工核實交易日與盤後出表後，準備同批私有擷取目錄。各子目錄 `11549/`、`11371/`
須有同編號的 `.response` CSV 及單筆收據陣列 `manifest.json`，格式見
[收據檢查](../local/offline_receipt.py)。僅使用經核對的官方資源。使用新的 WSL Linux
私有輸出目錄，以下日期為格式範例。

```bash
uv run --locked python -m local.daily_analysis --captures local/private/captures \
  --trade-date 2026-01-05 --output local/private/daily-preview
uv run --locked python -m local.preview --data-dir local/private/daily-preview --port 8765
```

開啟 `http://127.0.0.1:8765/`。產生摘要的 CLI 離線執行，不推送。瀏覽器預覽仍會
從 unpkg 載入固定版 Cytoscape，詳見[前端說明](FRONTEND_AND_PREVIEW.md)。
CLI 核對兩份收據的官方網址、
成功回應、時間先後、位元組數與雜湊，要求整份日檔日期一致且代號不重複。
[上市](https://data.gov.tw/dataset/11549)與[上櫃](https://data.gov.tw/dataset/11371)
各取四位數代號，計算同日未還原收盤價相對開盤價的方向分布。開收任一缺價列入缺價數，
每市至少一筆可比。上市七欄全空只計缺價，上櫃四個價格全為四條短線且三項總數為零
沿用既有缺價規則。兩端拒絕晚於臺北當天的日期。各比率以可比筆數為分母，四捨五入可能有尾差。此統計無市值權重，
不能推論日報酬或指數漲跌。

預覽沿用公開圖檔。索引的 `daily_analysis` 僅含 `trade_date` 及 `twse`、`tpex` 各自的
`higher`、`equal`、`lower`、`missing`。圖譜產生時間獨立保留。發布前仍須人工核對
實際交易日、來源完整度、是否已有新版、兩市數量、[顯名要求](https://data.gov.tw/license)
及本節下方的發布條件。收據無法證明上游完整性或最終版次。僅可審查索引新增的摘要，
不將收據、個別報價或私有研究圖放入公開目錄。若舊版未含摘要，可用其索引回復。

## 3. 人工發布（需額外確認）

在符合資料使用權利與完整驗證的前提下，才以受控匯出方式更新公開 `data/`（不是把未審查的私有文件直接複製上傳）。先檢視：

```bash
git diff -- data/
uv run --locked python -m local.validate_release
uv run --locked python -m local.publish --dry-run
```

人工檢查 dry-run 列出的 **僅有 `data/manifest.json` 和各股票 `graph.json`**，確認沒有 API key、私有文件、錯誤來源或不可散布資料後，才執行：

```bash
uv run --locked python -m local.publish
```

此工具要求在 `main`，先 `git fetch origin main` 並確認本地分支與遠端一致，拒絕既有 staged 變更、無關檔案和不完整 JSON；不 force push。它**不負責取得授權或替研究員判斷資料品質**。

## 4. 發布後檢查

- 確認網站 https://fastyangmh.github.io/stock-knowledge-graph/ 可載入，股票下拉選單與關聯篩選正確。
- 檢查頁面顯示的 JSON 版本與圖譜節點／邊數量，並開啟不同股票確認沒有 404。
- 檢查公開頁面是否充分揭露資料來源、署名、資料時間及限制（目前來源署名 UI 尚須正式驗收）。
- 留存發布 Commit、快照 SHA256、人工核准與錯誤紀錄，方便稽核。

## 5. 失敗、回復與備份

- **來源下載失敗：** 保留上一批成功的 manifest 與快照；不要以失敗或舊資料假裝當日成功。
- **SQLite／計算失敗：** 保存錯誤與私有測試檔；先釐清原因，不要自動更新公開資料。
- **JSON 驗證失敗：** 停止發布；重新產生或修復，勿手動繞過 `validate_release`。
- **Git Push 失敗：** 本地資料 Commit 可能已存在。先檢查 `git log`、`git status`、分支狀態；勿 force push。
- **已發布資料錯誤：** 以被核准的舊 JSON 版本或經審查的 Git revert 進行人工回復；回復後再驗證網站，不直接刪 SQLite。
- **備份：** 正式使用前定義 SQLite 一致性備份、私有原始快照的離線／異地備份、空間與留存週期，並測試還原。程式的檔案 rename／鎖定不等於 NAS 斷電原子性或完整災難復原。

## 6. 安全邊界

本專案沒有後端部署、沒有常駐任務服務，GitHub Pages 只讀取公開 JSON。**請勿把 `local/private/`、`*.db`、Token、未授權的新聞全文與模型私有檔案加入 Git**。Repository 為 public，任何被提交的內容可能被他人看到。

相關：[既有維運註記](../local/UPDATE_AND_PUBLISH.md) · [安全／授權](SECURITY_AND_LICENSING.md) · [常見問題](TROUBLESHOOTING.md)。

## 研究版本與備份入口

現行不等待名單的流程見 [PRIVATE_RESEARCH](PRIVATE_RESEARCH.md)。`local.research` 只建立私有不可變 bundle，不改公開 `data/`；最新成功版本由普通 `latest.json` 指向。`local.backup create/verify/restore` 提供手動 SQLite 備份與防覆寫還原，原始 CSV 必須另外保存。這些入口不會啟用排程、購買資料或執行 Git Push。

## 本機版本容量與完整性巡檢

`local.bundle_audit`預設只檢查50個版本／合計256MiB，超額明確停止；可人工調整預算，不會自動刪除舊版本。毀損bundle及暫存殘留列入報告。`local.research_archive`只以loopback提供已驗證圖譜和摘要，保留同機使用者可存取的警告。沒有新增排程或遠端服務。操作與exit code見[研究歷史](RESEARCH_HISTORY.md)。

## 私有容量、增長與封存規劃

以維護者選定的私有目錄為範圍，每次將報告存於範圍外的新檔案。以下盤點保存在 `local/private/collection` 的研究資料。

```bash
uv run --locked python -m local.storage_inventory \
  --root local/private/collection --class raw=downloaded \
  --budget total=10737418240 --budget raw=2147483648 \
  --output local/private/inventories/001.json

uv run --locked python -m local.storage_inventory \
  --root local/private/collection --class raw=downloaded \
  --budget total=10737418240 --budget raw=2147483648 \
  --previous local/private/inventories/001.json \
  --output local/private/inventories/002.json
```

- `files` 列出相對路徑。一般檔案的 `size_bytes` 是邏輯長度，`counted_bytes` 可逐檔加總。Hard link 依排序走訪的第一個名稱歸類、只計一次，其他名稱標記 `same_file_as`。Symlink 與特殊檔僅列型別，計入 0 bytes。目錄項目、壓縮、稀疏檔、寫入時複製 等實體占用需由檔案系統工具另查。
- `--class` 可重複，採最深的相對路徑優先，適用整個子樹。預設先依備份、研究版本、原始快照和模型的已知目錄名稱歸類，再辨識 DB 副檔名與 WAL／SHM／journal，其餘列 `unknown`。直接選取已知分類目錄下的 32 位十六進位版本目錄時，沿用上層分類。可用類別為 `database`、`raw`、`bundle`、`backup`、`model`、`unknown`。`--budget` 接受上述類別或 `total`，以 bytes 為單位。`budget_exceeded` 列出限額、觀測值、差額與計量路徑。
- `growth` 比較同根目錄、同目錄身分及分類規則的兩次觀測，列出新增、移除、大小差與計量差。權限錯誤保存在 `scan_errors`，可觀測的部分仍會輸出，exit 2。兩次觀測中任一次不完整時，總增長為 null，讀不到的子樹標 `unobserved`。完整掃描即使超出配額仍 exit 0。
- `archive_plan.bundle_copies` 選出已辨識研究版本的整個目錄，列出從 latest、事件等文件可解析的引用者。`bundle_requirements` 保存報告宣告的來源、資料集與語意模型 revision。`references` 按包含引用的檔案列 SHA256、已知契約路徑及解析狀態，`content_paths` 連回同範圍內實際讀到相符 bytes 的檔案。相同內容可能保存在多處。只有路徑、無法在範圍內匹配、存在於 ledger 內、超出讀取預算的引用可維持 `unresolved`。研究版本的修訂通知及父原件須核對版本內指定路徑。行情收據依快照根目錄核對 `snapshot_path`，最新指標的 `receipt_path` 另核對收據檔名雜湊。官方擷取清單的 CSV 須位於清單所列相對路徑。SQLite 單庫備份須能對應同目錄的 `database.sqlite`。只有頂層研究指標要求相鄰版本，事件輸入可跨目錄。無效 run-ID 不會連結至其他目錄。JSON 解析失敗、重複鍵或未讀內容列於 `uninspected`。計畫依可讀 JSON 的欄位與已知路徑提出候選，不能據此判定檔案結構完整、收據有效或必定能還原。計畫一律保留原件，整組封存、還原與 audit 另依 [P0-03](DEVELOPMENT_BACKLOG.md#p0-03復原與備份) 驗收。
- 私有報告含路徑與來源雜湊。預設最多讀取 256 MiB 內容，可用 `--content-budget BYTES` 調整，0 適用僅盤點容量。單份 JSON 解析上限 8 MiB，包含無副檔名的 JSON 物件與陣列。最多走訪 100,000 個項目、深度 128、100,000 筆不同引用及 100,000 個版本連結，報告上限 64 MiB。超出硬限額 exit 2，報告以完整寫入後的獨佔建檔交付。需要一致的跨檔時間點時，應選擇停止寫入的資料或檔案系統快照。

## 私有研究整組備份與還原

先暫停寫入，在受信任的私有目錄盤點。確認空間足以容納來源、獨立備份和還原副本。
只想備份一個 SQLite 時，沿用 `local.backup create --db ... --output-root ...`、
`verify --bundle ...` 及 `restore --bundle ... --db ...`。整組流程使用下列入口。
把範例路徑換成實際位置，逐一列出每版使用過的正規化輸入，使用不同檔名。
目標須是全新且與來源分離的目錄。

```bash
p=local/private
uv run --locked python -m local.portable_backup create \
  --ledger "$p/history.db" --runs "$p/runs" --input "$p/input.json" \
  --raw "$p/official" --config "$p/settings.json" --event "$p/events.json" \
  --prices-db "$p/market.db" --price-snapshots "$p/prices" --output "$p/backups/set-01"
uv run --locked python -m local.portable_backup verify --bundle "$p/backups/set-01"
uv run --locked python -m local.portable_backup restore \
  --bundle "$p/backups/set-01" --destination "$p/restore-01"
uv run --locked python -m local.bundle_audit --root "$p/restore-01/runs"
```

- `--input`、`--raw`、`--config`、`--event` 可重複。原件可以是檔案或完整目錄，其餘傳檔案。維持每份收據和原件的相對位置。行情 DB 與快照目錄成對提供。未用的選項可省略。設定只封存指定檔案，人工核對是否齊全，排除憑證及模型權重。另保留模型快取與執行環境版本。
- 新登錄的研究輸入若提供 `metadata.source_snapshots`，須為陣列。每份收據須為物件，含 64 位小寫十六進位 `sha256`，選填的 `bytes` 須為非負整數。各來源仍適用原有的必要收據規則。登錄只檢查格式，整組備份才會實際核回 `--raw` 原件。若既存 ledger 缺少雜湊，保留原庫，找回原件並用原轉換器在新庫重新登錄，保留實際登錄時間。
- 早期純圖譜研究沿用已保存的時間與雜湊查核，不補造未裁剪事實。以 `--event` 指定[支援的事件報告](EVENT_STUDY.md)，包括具 `fact_scope`、`inputs`、`excluded_inputs` 且尚無 `cohort_policy` 的舊版 1.0／2.0。重播須與原契約及原清單完全相符。缺少研究或排除清單的更早報告以 `--raw` 保存，另用現行事件入口及原截止時間輸出新檔重播，保留兩份結果。
- 每筆行情觀察必須有相符的不可變收據，舊格式可用仍保存的最新報告佐證其中所列觀察。舊報告若已被覆蓋而無佐證，應先找回原件。修訂重送沿用首次登錄時間，但必須個別提供每版實際輸入。
- 成功退出 0，驗證失敗退出 1，參數用法錯誤退出 2。封存目錄含 `manifest.json` 和 `payload/`。還原只展開 payload，含 `ledger.db`、`runs/`、`inputs/` 與選用的 `raw/`、`config/`、`events/`、`prices.db` 和 `prices/`。核對逐檔雜湊、SQLite 完整性、研究圖譜、ledger 截止重播及指定事件的輸入和結果。事件可早於後續研究版本。只重播所列報告，不能發現未提供的外部檔案或證明內容真偽。封存不含數位簽章或加密。
- `create` 的 `--max-runs`、`--max-mib` 預設為 50、256，上限 500、4096，控制研究目錄稽核範圍。驗證與還原沿用清單內的預算。沿用 ledger 重播上限及單份 JSON 32 MiB 限制。失敗先查容量、連結、重名、暫存殘留、缺件及並行寫入。停止寫入後另選新位置重試，保留原件。
- 實際部署應將整個封存目錄複製到受控獨立媒體，在該處重跑 verify，還原到空白位置，核對 latest、圖譜、事件與設定後才考慮人工切換。WSL2 ext4 測過已提交 WAL、寫入中斷與同名競爭。發布目錄需要檔案系統支援不覆寫的原子更名。NAS、跨機、斷電持久性和災難復原時間仍待實測。

### 同機跨磁碟複製與還原

1. 在主機核對來源和備份卷對應的實體磁碟。不同路徑、分割區或 WSL 裝置編號不足以判定。
2. 在支援獨佔更名的檔案系統建立整組封存。這次 WSL2 的 9p DrvFS 掛載拒絕
   `renameat2(RENAME_NOREPLACE)`，回報 `EINVAL`。改用 ext4 建立封存及還原目錄，
   保留防覆寫檢查。先在第一顆磁碟的新位置放入完整副本，重跑 `verify`。
3. 將包含 `manifest.json` 和 `payload/` 的整個目錄複製到第二顆磁碟的全新位置。
   核對兩份檔案清單與逐檔 SHA-256。用第二份路徑執行上述 `verify` 及 `restore`，
   確認成功後再執行 `local.bundle_audit`，比對 `latest.json`、原件與設定。
4. 每版用 `uv run --locked python -m local.pipeline validate --output <還原目錄>/runs/<版本>/data`
   驗圖。封存驗證依各報告的原契約重播。另用現行 `uv run --locked python -m local.event_study`
   對來源與還原的 `--root` 指定相同的 `--as-of` 與研究設定，分別輸出至新檔再比對。

[M5-08 演練](../.scratch/m5-private-operations/issues/08-independent-media.md) 僅涵蓋同機兩顆 NVMe。
測試使用合成資料，正式資料的異機保存與切換仍須另驗權限、保存範圍及環境。

## 量測私有精確搜尋容量

[M5-03](../.scratch/m5-private-operations/issues/03-scale.md) 使用三檔合成股票、三語合成短文、
固定 seed，以及 `local.model_check` 已核實的完整離線模型目錄（含 `model-provenance.json`、
`snapshot/`）。在 Linux 專用環境由專案根目錄執行。預先備妥 Playwright 及 Chromium，
以 `CHROMIUM` 指定可執行檔。僅瀏覽器步驟需要原始 Cytoscape CDN。
選用新的私有目錄，模型快取與輸出須分開。

```bash
root=$(mktemp -d local/private/scale-XXXXXXXX)
for mode in first repeat
do
  uv run --locked --offline python -m local.capacity_benchmark \
    --model-cache local/private/model-cache --output "$root/$mode" \
    --sizes 32 128 512 --seed 20261119 --max-pairs 130816 || exit 1
done
uv run --locked --offline --with playwright==1.66.0 python scripts/capacity_browser.py \
  --chromium "$CHROMIUM" --benchmark "$root/first" --output "$root/first/browser.json"
```

每次量測會先檢查所有規模的單次配對上限與研究輸入大小，再驗證權重，建立新的輸出目錄。
每個規模各有獨立 ledger 與研究目錄。先從空向量快取啟動，下一個程序重用已存向量和圖譜。
兩者都使用本機權重檔。作業系統檔案快取可能已熱。計時範圍如下。

| 記錄 | 內容 |
| --- | --- |
| `summary.json` | seed、規模、命令、硬體、軟體與 Git 版本、lock、模型證明與輸入雜湊、各階段及全排序結果 |
| `<規模>/cold.json`、`hot.json` | 研究版本與報告雜湊、工作量、當次模型載入及編碼經過秒數、精確配對程序 CPU 秒數 |
| `process_seconds`、`research_seconds` | 父程序從啟動子程序至結束的時間，以及子程序內研究入口時間。父程序的權重核驗與獨立比對另計 |
| `peak_rss_bytes`、`user_cpu_seconds`、`system_cpu_seconds` | 研究完成時該子程序的最大常駐記憶體與累計 CPU。RSS 以 Linux KiB 換算 bytes |
| `bundle_json_bytes`、`display_json_bytes` | 研究版本所有 JSON 和其中展示目錄的 JSON，未含 SQLite |
| `browser.json` | 每規模取熱跑版本，由私有 loopback 首開及同一瀏覽環境再開兩次。從導覽計至 1000 圖譜狀態與畫布就緒。另列圖檔及 CDN 資源計時、HTTP、原生 fetch 及版本證據 |

驗收時逐版核對報告與資料庫雜湊。從 SQLite 讀取已存的 float32 文件向量，獨立以 NumPy
float64 正規化、計餘弦、套用門檻 0.65，逐文件全排序取前 10，平手依文件 ID，最後取無向聯集。
檢查少邊、多邊、recall 及六位小數分數誤差（最多 0.00000051）。無預期邊時 recall 留空。
這項比對只驗文件配對，與語意相關性、股票彙整分數和投資效果分開。瀏覽器會先核對成對的冷熱結果、
合成輸入與研究版本。只載入展示子圖。原始 CDN 版本或雜湊不符、無法連線時須另行重驗，
不得關閉憑證驗證或替換傳輸。

成功退出 0。失敗時保留已建立的檔案，另選新目錄重跑。使用一般 Python 模式，瀏覽器工具會拒絕停用斷言的最佳化模式。
基準輸出和瀏覽器報告須放在研究版本目錄外。若上層有 `model-provenance.json`、`latest.json` 或同時有 `report.json` 和 `graph.db`，工具會停止。
在相似 WSL 環境與同類短文，先採已量到的 512 份、130,816 對作為起點。
一般研究可明示 `--max-pairs 130816`。現有 2,000,000 對預設僅為計數護欄。
候選只需 O(NK) 儲存，精確配對仍計算 N(N−1)/2 對。規模、文件長度、模型、硬體或可用作業時間
及記憶體改變時先重測。精確模式無法達標再另評候選分群或 ANN 的召回、誤差、索引版本、
增刪修訂、快取失效與相容性。本次沒有新增索引或變更一般研究預設。
