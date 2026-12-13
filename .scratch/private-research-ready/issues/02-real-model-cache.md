# M1-02 真實模型與增量快取四情境

**Status:** claimed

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
