# 私有研究手動更新

[維運手冊](OPERATIONS.md) · [資料來源與權利](DATA_SOURCES.md) · [OPS-01](../.scratch/m5-private-operations/issues/04-manual-update.md)

`local.manual_update` 一次處理一個市場的一組自選股票。來源是已審核的公司、月營收及當日行情。保留各市場自己的行情庫、財務 ledger、研究版本和最後成功指標。沒有啟用排程、外寄通知或上傳資料。

## 計畫

在私有位置保存 JSON。下例為合成格式。使用絕對路徑，以 `sha256sum` 取得已核對原件的雜湊，填入 64 個小寫十六進位字元。另選專用輸出根目錄，與原件、現有研究、模型及備份分開。

```json
{
  "market": "twse",
  "symbols": ["1000"],
  "trade_date": "2020-01-02",
  "as_of": "2020-01-02",
  "calendar": "/private/calendar/index.json",
  "financial_dir": "/private/official",
  "financial_manifest_sha256": "<retrieval_manifest.json 的 SHA256>",
  "price_file": "/private/quotes/daily.csv",
  "price_sha256": "<行情原件 SHA256>",
  "expected_revenue_month": "2019-12",
  "min_free_bytes": 104857600,
  "analysis": "none"
}
```

- 上市使用預設 registry。上櫃使用 `"market": "tpex"`，另以 `registry` 指向只啟用已審核上櫃公司與月營收的私有登記檔。核對來源 ID、格式、資源網址、授權與署名。擷取與正規化使用工作內同一份已核准清單，內容更換後另開工作。自選股票要同時出現在公司、月營收與指定日行情。
- `as_of` 是公司及月營收的台北取得日。報告另記各檔出表日、營收期別及行情交易日 `trade_date`。選填 `expected_revenue_month` 可要求確切的 YYYY-MM，未指定時只揭露檔內期別。新取得的檔案可能仍是上月同一份月報。
- 使用[日曆](CALENDAR_COVERAGE.md)的 `market-calendar-1` 索引與相對原件。只有證據確認開市才繼續。確認休市會跳過後續階段，若已稽核研究、行情庫或明示的行情原件在同市場同日有報價，會報衝突。日曆不明或互相矛盾時停止。成功判讀的日曆及索引雜湊保存在工作目錄，變更後另開工作。
- `financial_dir` 指向帶有原始 `retrieval_manifest.json` 與兩份 CSV 的目錄。請把日曆、單位證據放在與輸出分開的目錄。若索引與輸出共用上層且索引無法讀取，附件路徑無法事先確認，程式在寫入前即停止。若有已核對的月營收單位，提供 `unit_evidence` 與 `unit_evidence_sha256`，保存其相對附件。不同正規化定義請使用獨立 ledger。行情本地重播以本次實際讀取時間登錄，標記 `local_file_unverified`。不推算原發布時點或變更行情單位。
- 需當次取得時，以 `"download_financial": true` 取代財務目錄及其雜湊，或以 `"download_prices": true` 取代行情檔與其雜湊。兩組可分別選擇。沿用既有下載器的有限 HTTP 重試。公司與月營收只在 `as_of` 當天補抓，已驗原件可跨日重播。另行指定的行情下載依 `trade_date` 核對交易日，允許日後手動重送缺件，觀察時間記本次取得時點。不自動追抓或繞過存取限制。
- `analysis` 預設為 `none`，另可選 `lexical` 或 `semantic`。語意模式須指定 40 位小寫 commit `revision`。離線驗收使用經核對的既有模型快取及 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`。新工作會從同一市場最後通過稽核的版本複製符合模型與文件定義的快取。重送同一工作時沿用已驗的候選。單獨的 `uv --offline` 只控制套件取得。
- `min_free_bytes` 預設 0，用於起始磁碟水位檢查。另遵守研究目錄預設 50 個版本、256 MiB 的讀取上限。目錄內的暫存項目會占用 150 個目錄項目的限額，提升前會預留中斷標記與候選的位置，超過時停止提升。請先做[盤點與整組備份](OPERATIONS.md)，不要自行刪除歷史。

## 執行

```bash
uv run --locked python -m local.manual_update \
  --root local/private/manual --plan local/private/plan.json \
  --job twse-20200102 --through research

uv run --locked python -m local.manual_update \
  --root local/private/manual --plan local/private/plan.json \
  --job twse-20200102

uv run --locked python -m local.bundle_audit --root local/private/manual/twse/runs
```

`--through` 依序可選 `preflight`、`calendar`、`acquire`、`normalize`、`prices`、`research`、`audit`。預設到稽核，每次從頭核對相依輸入。停在研究階段時，含兩類提醒的候選仍在工作目錄。研究登錄前核對實際輸入的 SHA256 與正規化時相同，稽核完成才更新 `<root>/<market>/runs/latest.json`。

工作開始時會重播所有已提升版本的財務與行情歷史。已有成功版本時，缺少任一資料庫都會停止。正規化先寫工作內的 `normalizing.json`，以寫入前的位元組計算 SHA256。重讀內容、來源、署名與單位證據核對成功後才保存 `input.json`。重送時逐位元組核對已保存的輸入，不覆寫舊檔。手動目錄只供這個入口更新，另行執行 `local.research` 時請使用獨立目錄。

提升之前，以整組還原使用的規則重播候選 `known_at` 截止時的 ledger、行情與事實。若中斷的其他工作稍後才補登更早的行情，造成候選缺少當時應有的歷史，請用新工作重新產生研究。

手動版本以最後一次通過重播後、進入提升流程的時間為正式 `completed_at`，保留原本的 `known_at`。工作內 `candidate/latest.json` 記錄初版雜湊，`publication.json` 記錄換版前後的報告雜湊。提升中斷時重送會重新設定尚未發布的完成時間，避免早先保存的事件被追溯加入新版本。提升時與事件研究及歷史預覽讀取目錄共用本機鎖，遇到競爭請稍後重試。

## 失敗與重送

請使用自己可控的私有目錄，勿在工作執行時以其他程式寫入。鎖只協調使用相同鎖的本機程式，雜湊用於比對各步驟保存的內容，不能證明原件真偽或抵禦刻意竄改。首次下載會核對下載器回傳的個別收據。個別收據已保存但索引尚未建立就中斷，可由該收據補回。若索引已存在卻是空的，工作會停止。

CLI 印出私有 `<root>/<market>/jobs/<job>/report.json` 的位置。各次紀錄保存在該工作下的 `attempts/`。退出 0 表示達到指定階段或已確認休市。退出 2 時核對 `stage`、`stages`、`kind`、`reason`、來源、實際日期及磁碟容量。無法解讀計畫、路徑不安全、鎖衝突或磁碟無法寫入時可能只有終端錯誤，不能將舊報告當作本次成功。

第一次保存計畫時一併記錄成功指標與計畫雜湊，重送使用相同計畫及 job ID。已驗的來源按收據重讀，原件變更或線上已驗清單與個別收據不符會停止。公司檔已通過、月營收缺件或選股值無效時，線上模式可只補抓月營收。行情 CSV 已保存但收據尚未寫完就中斷時，線上重試把舊檔保留為 `unpaired-price-*.csv`，另取一份並記錄觀察時間。寫入行情前另存工作內的觀察時間、原件雜湊及 HTTP 紀錄，重送會比對兩份紀錄。這項核對無法識別同時改寫兩份紀錄的情況。失敗仍可能留下原件、行情觀察、ledger 登錄或被拒候選。正式讀者使用已稽核的 `runs`，成功指標以 `latest.json` 及其報告雜湊為準。

工作在更新指標前先寫入 `ready`。此時若中斷，原工作可重送，其他工作不能代為完成。中斷標記與提升後的指標另含前一版識別值 `previous_run`，首版為 null。目錄讀者只會在標記與原成功指標一致時略過搬入的候選，舊標記會阻止稽核。若指標已更新、最後狀態寫入失敗，終端會提示以同一工作更新紀錄。已提升舊版可重新核對並補寫紀錄，`stages.audit.run` 是該次版本，`last_success` 記錄目前最新版。失敗時若未能核實成功目錄，這個欄位為 null，請先確認目錄稽核結果。若另一工作已先完成，落後的工作不能開始新增行情觀察，也不能覆寫該研究指標。遇到損壞的原件、歷史或中斷標記，請保留現場並從可信的整組備份驗證，勿手改指標。

## 多個工作的整組備份

停止寫入後，依[整組備份手冊](OPERATIONS.md)保存所有版本及其引用。各個工作的 `input.json` 有相同檔名，請將不同內容各自複製到新建的私有目錄，檔名用工作 ID 區分，例如 `first.json` 與 `next.json`。逐檔核回研究報告的 `input_sha256`，再分別傳入 `--input`。相同雜湊可共用一份。不同工作的原件及設定也須保留各自的目錄層級與相對附件，避免同名衝突。還原後以 `verify`、目錄稽核與事件重播檢查，再另行確認工作紀錄與計畫。研究備份本身不會把手動工作復原成可續跑狀態。
