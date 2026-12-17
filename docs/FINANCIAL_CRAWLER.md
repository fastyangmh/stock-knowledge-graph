# 手動擷取金融資料

在 WSL 專案根目錄執行。先指定要取得的政府資料集，工具只連線至
[來源登錄表](../local/official_datasets.json) 中經個別核對的 CSV。
不需要 NAS、API 金鑰或台灣 50 名單。

```bash
uv run --locked python -m local.crawl_financial --datasets 11764 11373
```

| 用途 | 可指定的資料集編號 |
| --- | --- |
| 上市、上櫃本益比、殖利率、股價淨值比 | 11764、11373 |
| 上櫃三大法人、融資融券 | 11856、11387 |
| 上櫃融資使用率、增加排行，限私有查核 | [20212、20213](MARGIN_TRADING.md#上櫃融資排行與餘額對照) |
| 上櫃自營商買賣超彙總表，限私有查核 | [11857](INSTITUTIONAL_TRADING.md#上櫃自營商彙總表與法人明細對照) |
| 上市融資融券，僅保存原件及產製日期 | [11680](MARGIN_TRADING.md#上市資券原件與產製日期) |
| 季度綜合損益表 | 91998、94853、91995、92000、91996、94852、91999、92001 |
| 季度資產負債表 | 94831、91967、94829、94833、94830、91966、94832、94834 |

- 可混合指定多個編號。重複使用 `--datasets` 時依序合併各組，在下載前拒絕重複編號。
  有交易日的日檔以首份通過的交易日為準，或用 `--trade-date YYYY-MM-DD`
  檢查預期交易日。端點提供當前檔案，參數不能回查歷史。季度檔各自核對出表日與季別。
- `11680` 沒有交易日欄位。這份檔案不參與日檔對日，混合指定時也不沿用其他來源日期。
  若同時指定 `--trade-date`，整批在發出請求前即拒絕。請分開取件。
- 每次建立新的 `local/private/financial-captures/capture-*`，可用 `--root` 指定其他私有目錄。
  終端顯示 `report.json` 路徑，內含各編號的狀態、成功列數、日期及署名。
  每個成功目錄有原始 CSV `<編號>.response` 和 `manifest.json`，保留來源、
  請求及收件時間、HTTP 狀態、內容類型、位元組數和 SHA-256。收件時間代表首次在這批觀測到的時間。
- 請求逐一發送，間隔至少一秒。拒絕轉址、部分回應、超過 16 MiB、錯誤 MIME、
  空檔與格式不符的 CSV。HTTP 403 或 429 後跳過同主機，不自動重試。
  若有失敗或跳過，批次退出 2。檢查報告的 `reason` 或 `http_status`，保留已驗的獨立原件。
  缺少批次報告時視為中斷。不要拼接不同日期或回填不存在的舊收件時間。
- 估值、上市融資融券、上櫃融資排行與上櫃自營商彙總表僅供私有查閱。11857 的金額不代替 11856 的股數，請檢查報告中的 `net_differences`。
  其餘資料可依[季報](QUARTERLY_STATEMENTS.md)、[法人](INSTITUTIONAL_TRADING.md)、
  [資券](MARGIN_TRADING.md)指定代碼重播。每次使用新的輸出路徑。

以下將季報收據交給既有匯入器。把變數換成實際批次目錄及該檔內的四位代號。

```bash
uv run --locked python -m local.crawl_financial --datasets 91998
uv run --locked python -m local.quarterly_import --dataset 91998 \
  --manifest "$batch/91998/manifest.json" --symbols "$symbol" \
  --output "local/private/$(basename "$batch")-91998.json"
```

## 部署與還原

```text
官方 CSV → WSL 私有原件、收據 → 指定代號匯入 → 本機 SQLite 與研究版本 → 稽核、預覽
               │                         │
               └──── 原件與設定、輸入 ────┴→ 一致性封存 → 驗證 → 選用的異機儲存
                                                                 ↓
                                      新主機空白目錄 ← 再次驗證封存
                                             ↓
                                     還原、重播與比對
```

工作庫與研究版本留在本機 ext4。依[整組備份流程](OPERATIONS.md)暫停寫入，
使用 `local.portable_backup create`，以 `--raw "$batch"` 一併收錄原件與收據。
另列實際使用的正規化輸入、設定等。單獨複製 SQLite 會漏掉外部原件。
NAS 可存放已驗證的封存副本，讓工作主機損壞時仍可取回。不要同步使用中的資料庫。
封存本身沒有加密，應限制存取並保留另一份離線副本。異機還原須實測檔案權限、
雜湊、SQLite 完整性、研究版本與引用，並記錄還原耗時。WSL 同機演練仍無法證明 NAS 可復原。
