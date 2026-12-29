# M5-14 跨日公告語意排名

**Status:** resolved

**Parent:** P2-05、OPS-01、M5-11、M5-13 · **Blocked by:** 無。

- 私有更新允許明確指定至多九組較早的雙市場公告擷取目錄，每個臺北日限一組。逐批核對成功紀錄、收據及原件。失敗保留前次成功指標。
- 相同公告保留最早證據，同一市場、代號與發言時間內容衝突時中止。按日期排序，限現有同市場公司及符合既有公開過濾的主旨，沿用模型和分數門檻。
- 歷史模式顯示擷取日、發言時間及列號，標示歷史侷限。即使不足三名也優先開啟有語意證據的公司。舊版單日資料仍能讀取。
- 合成測試、實際多日離線重播與瀏覽器驗證。無自動發布、排程及研究定義變更。

## Comments

WSL 以 CLI、公開格式及前端函式驗證，先確認舊版拒絕新參數與預選失敗。修正後
`uv run --locked python -m pytest -q local/tests/test_network_refresh.py local/tests/test_public_network.py`
38 項與 `node --test js/tests/graph-utils.test.js` 31 項退出碼均為 0。
另用七個擷取日重播固定模型，逐列回查主旨、時間、來源與排名，Chromium 1366、390 寬度通過。
僅驗證這批樣本及重現性，未判定公告現行效力、語意準確率或交易價值。

初版 `02ec4f3` 已於 WSL 執行 `uv run --locked python -m local.check --frontend`，
含 1,275 項 Python、1,182 子測試及 60 項前端。私有重播命令如下，指定相同的六組歷史目錄。

```bash
uv run --locked python -m local.network_refresh --root "$out" --seed "$seed" \
  --replay "$sources" --trade-date "$trade" \
  --announcement-history "$a" --announcement-history "$b" --announcement-history "$c" \
  --announcement-history "$d" --announcement-history "$e" --announcement-history "$f"
uv run --locked python -m local.preview --data-dir "$out/$run/preview" --port 8770
```

完整檢查、重播及 Chromium 驗收均退出 0。依前端驗收文件檢查搜尋、排序、公司切換、
證據展開、日期及重載。審查後增加來源撤銷、摘要不符、不同擷取日、九組上限及衝突定位檢查，
合成回歸 38 及 32 項通過。最終版以合併 PR 所指的檔案樹及私有報告對照。

複審後另驗歷史目錄不合法的失敗階段，確認不會誤記為財報來源，且在下載前即停止。
