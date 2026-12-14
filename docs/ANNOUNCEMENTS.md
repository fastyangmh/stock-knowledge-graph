# 上市與上櫃每日重大訊息的私有匯入

## 來源和用途

| 資料 | 可以做的事 | 本次未涵蓋 |
| --- | --- | --- |
| [上市 18415](https://data.gov.tw/dataset/18415) | 保存九欄、收據和邏輯列號，以主旨、說明作本機索引、摘錄和私人語意分析 | 其他上市公告頁及附件 |
| [上櫃 18418](https://data.gov.tw/dataset/18418) | 同樣限該開放 CSV 所列九欄，保留櫃買來源 | 其他上櫃公告頁及附件 |
| 內文提及的文章、連結或影音 | CSV 的原始純文字仍可核回 | 不開啟、抓取、摘要或編碼外部資源 |
| 獨立人工對照 | 僅保留必要核對筆記、時間、欄位與頁碼 | 不匯入網頁或 PDF 內容 |

提供機關是金融監督管理委員會證券期貨局。兩市資料集各自採
[政府資料開放授權條款第 1 版](https://data.gov.tw/license)，保留顯名、目錄及授權連結。
主旨和說明不解析 HTML，網址和程式片段仍視為文字，來源網址只取已審核目錄。
入庫表示該來源曾發布該段訊息，沒有查證內文真偽或推測公司關係。兩份下載器均停用。
所有公告、摘錄、向量及輸出均限私有使用，公開圖只使用示範資料。

## 操作

依[單日收據格式](INSTITUTIONAL_TRADING.md#單日收據與操作)保存各自的 `manifest.json` 和同目錄
`18415.response` 或 `18418.response`。每份收據只列該原件，整數 `id`、`catalog` 與
`url` 分別對應資料集編號、政府目錄與 `local/official_datasets.json` 的原始資源網址。
新輸出放在收據目錄外。支援同內容重送，變更內容或選擇需新檔名。
以下範例假設已備妥上櫃原件及對應股票，四碼代號僅示範格式。

```bash
p=local/private/announcements
uv run --locked python -m local.announcement_import \
  --dataset 18418 --manifest "$p/otc/manifest.json" --output "$p/otc.json"
uv run --locked python -m local.research --input "$p/otc.json" --symbols 1000 \
  --history-db "$p/ledger.db" --output-root "$p/runs" --analysis none
uv run --locked python -m local.bundle_audit --root "$p/runs"
uv run --locked python -m local.portable_backup create --ledger "$p/ledger.db" \
  --runs "$p/runs" --input "$p/otc.json" --raw "$p/otc" --output "$p/backup"
```

先驗完整 UTF-8 CSV 再選取。引號內的換行屬同一筆，表頭編號 1。
省略 `--record` 會保留整檔。可用 `--record 2` 選首筆公告。
發言日期和時間以台北時區解讀，時間向左補零到六位數。出表日不能早於發言日或晚於取得日。
發言不可晚於取得，事實發生日可在未來。官網提供的主旨與說明可能跨行，須保留原換行。
每筆 `metadata.records` 記錄邏輯列號、發言身分、出表日、事實發生日及條款。

文件 ID 由市場、資料集、公司代號、民國發言日期和時間到秒組成。同檔完全相同的列只建一份文件，
保留全部列號。跨發布者同文各保留一份，重送不增生。不同發言時刻仍屬不同公告。
同一身分的內容衝突不能以較晚下載無聲改寫。公司主檔優先。取得時間與首次登錄時間各自保留，
`--known-at` 回讀當時已知的版本。一般公告不產生財務或籌碼事實。

## 審閱多股連結

預設只連發言公司。加上 `--record 2 --review "$p/link.json"` 可審閱一筆公告。
審閱檔為不超過 1 MiB 的私有 JSON。下例為合成資料，需換成原始 CSV 的實際 SHA256 和逐字引文。

```json
{"raw_sha256":"<原始雜湊>","record":2,"links":[
  {"ticker":"2000","name":"乙公司","evidence":"乙公司 普通股","company_record":3}
]}
```

名稱必須包含於主旨或說明的精確引文中。代號邊界依原文檢查，不能截斷更長的數字。
若引文沒有獨立的四位數代號，須以同檔
`company_record` 的發言公司欄證實代號及名稱。關係由人工判讀，不因相似度自動連結。
股票優先取同檔發言公司的第一個定位，僅在沒有發言列時使用引文位置。
一般重送不抹去已審閱連結。補登較早取得的相同公告，仍保留首次登錄及其收據。
同一公告的審閱股票範圍不一致，或與明示通知沿用的股票範圍衝突，均停止登錄。

## 來源明示修訂

將原公告和後續通知各選一筆，使用獨立的修訂 ledger。先登錄原公告，通知匯入時加
`--record 3 --parent "$p/original.json" --review "$p/correction.json"`。
`--parent` 指向前一版正規化輸入。以下為合成的審閱格式。

```json
{"raw_sha256":"<通知 CSV 雜湊>","record":3,"revision":{
  "action":"correct","target_document_id":"<原文件 ID>",
  "target_snapshot_sha256":"<前版 registered_snapshot.sha256>",
  "evidence":"<通知的逐字引文>"
}}
```

限來源明確指出適用哪份文件、動作及生效時刻等於發言時刻的通知。
必須人工確認引文足以支持動作，程式只驗身分、時間、引文位置、雜湊和狀態轉換。
支援 `correct`、`withdraw`、`republish`。通知發言必須較晚且同一發行人，
每個通知只能指向一份原稿，不能另作修訂目標。更正沿用原 ID 和股票範圍。撤回隱藏原文件，保留通知與歷史版本。重發只接受撤回後的新通知。
登錄通知時依[既有遷移程序](PRIVATE_RESEARCH.md#來源明示更正撤回與重新發布)使用
`--enable-source-revisions`。整檔模式會逐次保留獨立發言，已包含通知的全檔不能充當
該通知的原文件輸入。不要把自然語言關鍵字當成授權或自動撤回條件。

重新取得同一原始 CSV，若審閱、來源及通知內容相同，僅擷取時間有異，重送時會保留
第一次觀察與登錄。備份仍需帶齊每次的輸入、收據及原件。後續發言作為明示通知時，
其自身發言身分和原文摘要仍須與一般全檔一致。已生效的通知歸入原文件的修訂歷史，
不重複建立通知節點。保留修訂前的截止時間可查當時已觀察到的獨立發言。

## 保存、還原及限制

`mops-announcement-2` 把整份 CSV、原收據及有使用的審閱檔按原始位元組以 Base64 存進
正規化檔和 ledger。即使只選單列，仍含整份原件。當版使用的輸入存於
`announcements/<sha256>.json`，修訂及其父版沿用 `revisions/`、`revision_parents/`。
稽核從封存內容重播，核對主股與索引、可見文件、來源、明示股票連結與證據 ID。每版都佔額外空間，沿用既有檔數與容量上限。
只有這三種日報時，股票依封存的代號核實來源。混庫若有其他輸入，股票可取自公司主檔，
只由日報封存無法驗證所有改用其他來源的股票，需另用主檔原件和 ledger 核回。
另存可信雜湊和原件，單靠同一批可改寫的摘要無法判定整組證據的真偽。
整組備份須帶齊各次輸入、收據所在目錄及審閱檔，逐一指定 `--input` 和 `--raw`，
同類檔名不可重複。見[還原操作](OPERATIONS.md#私有研究整組備份與還原)。

## WSL2 驗收

2026-12-14 兩份 CSV 共七家，上市四筆、上櫃三筆。出表日 12 月 14 日，
發言日 12 月 13 日。原始位元組解碼後逐筆核對主旨、說明、公司、時間及欄位定位。
兩市同一庫各重送一次後，兩份快照共四版均有效。保留原始換行、發言時間前導零及股票關聯。
整組備份共 52 檔、49 引用，還原後重新稽核通過。兩份公司主檔核對七個簡稱相符，同上游。

經濟部商業發展署[115 年 11 月全國公司變更登記清冊](https://serv.gcis.nat.gov.tw/pub/cmpy/reportAction.do?fileName=11511ALC.pdf&method=report&reportClass=cmpy&subPath=11511)
第 55、220 頁，以公司主檔統編獨立核回兩筆上櫃更名公告的新名稱與核准日。
只保留核對筆記，未匯入或保存 PDF。無法由此核實原名稱、發言時刻及公告全文。
上市發行人頁在 WSL 取得失敗即停止。多股連結及修訂狀態轉換使用合成案例，
[樣本與實際通知缺口](../.scratch/m3-evidence-sources/issues/12-announcement-samples.md)另追。
