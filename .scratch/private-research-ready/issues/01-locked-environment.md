# M1-01 當前環境／Python 3.11 鎖定環境重現

**Status:** resolved
**Blocked by:** 無
**Parent:** [P0-01](../../../docs/DEVELOPMENT_BACKLOG.md)

從基準 `8adf7f68fdbb4b221686bcf45c2c83b596902795` 在獨立工作區驗收。以 `local.check` 的報告及退出碼為入口，核對 Git 提交與 dirty 狀態、OS、架構、Python、uv、Node、runner、lock 雜湊及逐命令退出碼。合成 SQLite 與 JSON 使用暫存目錄。原始執行報告放在忽略的 `local/private/`。

## 驗收

- 在 macOS arm64 執行 `uv sync --locked --extra dev`，退出碼 0。dev extra 的 `pytest>=8,<10` 與 dependency group 的 `pytest>=9.2.0` 共同解析為鎖定的 `pytest 9.2.0`。
- 基準的 `uv run --locked python -m local.check` 通過 410 個測試及 154 個子測試。
- `python -m pytest -q local/tests/test_check.py` 在基準有三項預期失敗，報告缺少 Git 來源資訊，且位於 private 父目錄的專案遺失來源雜湊。移入實作後三項通過。
- 本票採用已核准的 macOS 驗收環境。Linux／NAS 移轉另行實測。

## 候選驗收與審查修正

乾淨實作候選 `e525be5546c90de5877cb907b23e56398eb00760` 的 `uv run --locked python -m local.check` 通過 413 個測試及 154 個子測試，退出碼 0。第一次執行 `--frontend` 時 PATH 缺 Node，驗收依預期退出 1。將本機 Node v25.5.0 的目錄加入 PATH 後，`uv run --locked python -m local.check --frontend` 在同一乾淨候選通過 413 個 Python 測試、154 個子測試及 53 個 Node 測試，退出碼 0。兩次均使用 `TMPDIR=/private/tmp`。

Python 3.11.11、uv 0.6.13，`uv.lock` SHA256 為 `13259ea6ed35f56419de780e995041682df6ca535f3eac198a1c9616c1c9a865`。相對於分支基準的 `git diff --exit-code -- data uv.lock` 退出碼 0。完整前端報告保存於工作區的 `local/private/m1-01-e525be5-frontend.json`。本票驗收離線環境與檢查入口，瀏覽器互動另按 M1-03、M1-04 驗收。
