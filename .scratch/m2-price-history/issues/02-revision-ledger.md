# M2 價格歷史 02　依截止時間重建明示撤回及來源更正

**Status:** resolved

**Blocked by:** 無。原生行情通知及異機還原由各自票追蹤。

基準 `e0dcbeca9fe815df6872c1aa0299011d93f7328e`。研究入口須能指向原邏輯紀錄、來源及版本，保存公告、生效、實收與登錄時間。重送同一通知、後到舊快照及普通來源缺列，均須保留先前截止的判讀。既有 ledger 採明示、有界、交易式遷移。資料類型與限制見[私有研究操作](../../../docs/PRIVATE_RESEARCH.md)。

## 驗收

- macOS arm64、Python 3.11.11。基準 `uv run --locked python -m local.check` 通過 558 個測試、262 個子測試。18 個來源修訂測試一開始皆失敗，涵蓋缺少啟用參數與通知未生效。`.venv/bin/python -m pytest -q local/tests/test_source_revisions.py` 通過 22 個測試及 2 個子測試。
- 候選 `uv run --locked python -m local.check`、`uv run --locked python -m local.check --frontend` 均成功，580 個 Python 測試、264 個子測試與 55 個前端測試通過。歷史及事件頁 Chromium 驗收通過。
- 私有 `m2-revisions/verify.py` 在獨立 SQLite 副本重播兩市場舊庫與原事件，再以合成通知重播更正、撤回、重新發布、晚到與截止。另以 `real-notices.py` 讀取已保存的官方公告原件，從正常研究入口逐版本稽核文件更正。
- 以 `nov25-verification/notices/check_revision_v2.py` 重播正式財務公告的原值、更正、重送、晚到一般檔與早截止。另以本機既有封存工具與公告讀者核對相容性，封存檢查接入候選稽核器以辨識新版父原件：缺少公告原件時建檔失敗；附原件後可還原，五版通過候選的稽核，三份輸入可重建。命令、執行目錄、收據與結果在本票私有 worktree 的 `local/private/revision-acceptance/`。

此票的真實案例覆蓋文件及財務更正。正式文件撤回、同鍵籌碼更正與原生行情通知仍待對應原件；各來源票須在原截止補驗。此次封存相容性於同一主機實測，Linux／NAS 實機另依維運票驗收。

審查後已驗證帶不同期別的舊籌碼可重播，同一通知再次觀察仍保留首次登錄；遷移容量檢查早於讀取舊快照全文。新修訂版本可獨立核對普通父原件中的同一來源、邏輯鍵與股票範圍。另以最終候選讀取五個既存研究版本，舊通知的父原件證據範圍會明確標示。
