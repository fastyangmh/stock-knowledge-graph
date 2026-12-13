# M1-02 真實模型與增量快取四情境

**Status:** resolved

**Blocked by:** [M1-01 鎖定環境](01-locked-environment.md)

**Parent:** [P0-01](../../../docs/DEVELOPMENT_BACKLOG.md)

分支基準 `30e65ceb00ff77162d22579d8454e46ad9e11190`。固定模型、revision 和 11 個設定與權重檔的內容識別。首次執行、全快取、單篇文本修改與股票映射修改須分別產生可稽核的研究版本；記錄實際載入次數、向量與關聯重用，逐版核對舊產物。驗收文本及數值為合成資料，真實模型在 CPU 執行。

## 重跑

先執行 `uv sync --locked --extra dev`。在 macOS 使用 `TMPDIR=/private/tmp` 執行下列命令。模型快取、輸入及報告留在本機。

```sh
uv run --locked python -m local.model_check --offline --model-cache local/private/model-cache --output local/private/model-run
uv run --locked python -m local.check
```

每次指定新的輸出目錄。首次取得模型時省略 `--offline`。Linux／NAS 移轉另驗。

## 2026-12-13 驗收

基準的 `uv run --locked python -m local.check` 通過 413 個測試及 154 個子測試。移入測試時因缺少 `local.model_check` 失敗；建立入口後四情境的合成測試通過。另驗證指紋不符及快照含清單外檔案時拒絕載入。三個針對性測試通過。缺少模型快取的離線 CLI 退出 1，保存失敗原因。

乾淨候選 `ea3661c` 在 macOS arm64、Python 3.11.11 以原票已校驗的本機模型快取重跑上述 `--offline` 指令，退出 0。四情境的實際載入次數為 1、0、1、0，編碼文件數為 3、0、1、0，計算配對數為 3、0、3、3。四份研究版本皆通過 audit。報告位於工作區 `local/private/acceptance-ea3661c/report.json`。相同候選的 `uv run --locked python -m local.check` 通過 416 個測試與 154 個子測試，退出 0。本次真實執行使用離線快取，重新連線下載與 Linux／NAS 留待另驗。
