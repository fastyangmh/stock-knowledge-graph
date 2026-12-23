# 兩市公司關聯圖

[查詢與判讀](USER_MANUAL.md) · [手動發布](OPERATIONS.md) · [驗收票](../.scratch/m5-private-operations/issues/11-evidence-graph.md)

## 資料範圍

2026-12-22 核對金融監督管理委員會證券期貨局的政府開放資料目錄，適用[政府資料開放授權條款第 1 版](https://data.gov.tw/license)。網站依擷取年顯名並連回目錄。以下為這個匯出器的範圍，不改通用收集器權限。公開前另核對當次授權、日期、主旨、聯絡資訊及個資，文字篩選無法取代逐批審查。

| 欄位 | 資料集 |
|---|---|
| 公司簡稱、季度產業分類與代碼 | [18419](https://data.gov.tw/dataset/18419)、[25036](https://data.gov.tw/dataset/25036)、[20756](https://data.gov.tw/dataset/20756)、[20757](https://data.gov.tw/dataset/20757) |
| 公告主旨、發言時間及 CSV 邏輯列號（含表頭） | [18415](https://data.gov.tw/dataset/18415)、[18418](https://data.gov.tw/dataset/18418) |
| 月營收年增率 | [18420](https://data.gov.tw/dataset/18420)、[56510](https://data.gov.tw/dataset/56510) |
| 季報基本每股盈餘原表值 | [91998](https://data.gov.tw/dataset/91998)、[94853](https://data.gov.tw/dataset/94853)、[91995](https://data.gov.tw/dataset/91995)、[92000](https://data.gov.tw/dataset/92000)、[91996](https://data.gov.tw/dataset/91996)、[94852](https://data.gov.tw/dataset/94852)、[91999](https://data.gov.tw/dataset/91999)、[92001](https://data.gov.tw/dataset/92001) |
| 觀測日期、開收分布、同業報酬相關係數 | [11549](https://data.gov.tw/dataset/11549)、[11371](https://data.gov.tw/dataset/11371) |

公司簡稱優先取同市場公司主檔。空白、短橫線（`-` 或 `--`）及 `N/A`（不分大小寫）視為缺值。若簡稱缺漏，以同代號、同市場、與產業表同季的損益表「公司名稱」和最新一筆兩市日報的證券名稱核對。兩者完全相同、有值、不同於產業表全名且不含「有限公司」時才採用候選簡稱，其他情況保留代號並顯示「簡稱待確認」。名稱來源為上表各業損益表及日報。此項核對不保證兩者來自獨立上游。發布前仍須逐筆確認候選簡稱。

公司範圍取當期產業分類表。主旨只取本次每日重大訊息內可對應該市場公司的紀錄。排除部分人事、訴訟、聯絡資訊及過長主旨，保留原始資料在私有目錄。模型用固定的 [多語 MiniLM](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/tree/e8f8c211226b894fcb81acc59f3b34ba3efd5f42)，只編碼畫面主旨。分類詞見 `local/network_schema.py`。「取得供營業用機器設備」及「取得供營業用之機器設備」同屬設備取得。只提到訂購或處分機器設備時，不以此配對。共同主題排除同時提及資金貸與和背書保證的共用法規名稱。「新增資金貸與」和「新增資本支出」中的「新增」與後一詞分開判讀，避免誤列為增資。配對在同主題內比較且排除自身，取最高分的兩份文件。分數無法保證事件內容一致。

若公告主旨包含 HTML 數字字元參照、以分號結尾的 HTML 具名參照、Unicode 私用字或替代字元 U+FFFD，公開匯出器會在編碼前略過整則。發布驗證也會拒絕這些主旨。此舉會減少可比較的主旨，保留的證據仍沿用原始 CSV 列號。一般文字中的 & 可保留。

## 重播

在新的私有根目錄使用 [crawl_financial](FINANCIAL_CRAWLER.md) 取得上述公告、產業、八份綜合損益表和兩份最新日報。每個編號保留一份成功的 capture 目錄，兩市最新日報同批。用 [collect_official](../local/collect_official.py) 分市場取得公司與營收各一份，放到根目錄下的 twse 和 tpex。各自使用經確認的公司和營收兩筆來源設定，核回正式登錄表。當次擷取日、季度及營收月份須分別一致。

先依模型檢查命令備妥 `local/private/model-cache`。每一對 history 是含原件與 manifest 的兩個私有目錄，依日期遞增，擷取根目錄提供最後一天。以下示範五個觀測日。

```bash
uv run --locked python -m local.network_export --root "$root" --output "$root/preview" \
  --history "$a/11549" "$a/11371" --history "$b/11549" "$b/11371" \
  --history "$c/11549" "$c/11371" --history "$d/11549" "$d/11371"
```

私有預覽保留原示範圖供舊版讀取。新首頁對 `network.companies` 依所選公司組圖。原本的 `local.daily_analysis` 單獨執行時會移除個股網路以免混用舊資料，若要同時發布應使用上述匯出。更新前檢查最終索引，僅允許公開欄位，不發布私有目錄。先走 dev PR，再從 dev 合併到 main。回復可透過 PR 還原舊索引，再重驗網站。
