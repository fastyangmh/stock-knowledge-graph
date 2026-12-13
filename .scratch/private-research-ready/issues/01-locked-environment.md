# M1-01 當前環境／Python 3.11 鎖定環境重現

**Status:** resolved
**Blocked by:** 無
**Parent:** [P0-01](../../../docs/DEVELOPMENT_BACKLOG.md)

從基準 `8adf7f68fdbb4b221686bcf45c2c83b596902795` 在獨立工作區驗收。以 `local.check` 的報告及退出碼為入口，核對 Git 提交與 dirty 狀態、OS、架構、Python、uv、Node、runner、lock 雜湊及逐命令退出碼。合成 SQLite 與 JSON 使用暫存目錄。原始執行報告放在忽略的 `local/private/`。

## 驗收

- 在 macOS arm64 執行 `uv sync --locked --extra dev`，退出碼 0。專案 dev extra 和 dependency group 均使用 pytest，安裝後可執行。
- 基準的 `uv run --locked python -m local.check` 通過 410 個測試及 154 個子測試。
- `python -m pytest -q local/tests/test_check.py` 在基準有三項預期失敗，報告缺少 Git 來源資訊，且位於 private 父目錄的專案遺失來源雜湊。移入實作後三項通過。
- 本票採用已核准的 macOS 驗收環境。Linux／NAS 移轉另行實測。
