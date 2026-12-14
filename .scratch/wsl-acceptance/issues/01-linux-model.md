# P0-01　WSL 鎖定環境與真實模型重現

**Status:** resolved

**Blocked by:** 無。基準 `c6099b2e86bf4470675d4ae27d844c8b901fa28f`。

依 [P0-01](../../../docs/DEVELOPMENT_BACKLOG.md#p0-01目標環境依賴與真實模型) 及 [M1-02](../../private-research-ready/issues/02-real-model-cache.md) 在 Linux 重驗。

- `local.check --frontend` 驗證鎖定環境、測試編碼器、SQLite、匯出及 Node。未含瀏覽器及真實模型。
- `local.model_check` 驗證固定模型、四次研究的載入／編碼／配對、舊版完整性和逐版 audit。使用合成多語文本，不涵蓋真實金融樣本、語意品質或 NAS。

## 2026-12-14 驗收

乾淨基準的 WSL2 Linux x86_64，Python 3.11.14、uv 0.9.26、Node v26.5.1。
專用 Python 環境執行 `uv sync --locked --extra dev` 退出 0。
`pytest 9.2.0` 同時符合 extra 的 `>=8,<10` 及 group 的 `>=9.2.0`。
`uv.lock` 未改，SHA256 為 `13259ea6ed35f56419de780e995041682df6ca535f3eac198a1c9616c1c9a865`。

以下從專案根目錄執行，`TMPDIR=/tmp`，請為每次重跑選用新的報告與輸出位置。

```bash
uv run --locked python -m local.check --frontend --report local/private/wsl-check.json
uv run --locked python -m local.model_check --model-cache local/private/model-cache --output local/private/wsl-online
uv run --locked python -m pytest -q local/tests/test_model_check.py
uv run --locked python -m local.model_check --offline --model-cache local/private/model-cache --output local/private/wsl-offline
```

四個命令均退出 0。完整基準通過 581 個 Python 測試、264 個子測試、55 個 Node 測試。
其中模型測試檔另跑 3 項通過，使用測試編碼器及合成快取檔。

實際 CPU 模型為 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`，
revision `e8f8c211226b894fcb81acc59f3b34ba3efd5f42`，11 檔通過固定指紋驗證。
線上取得及離線重播各自使用空白研究目錄。兩輪逐情境退出碼均為 0，audit 均為 `valid`。

| 情境 | 載入次數 | 編碼篇數 | 計算配對數 | 股票配對數 |
| --- | ---: | ---: | ---: | ---: |
| 首次 | 1 | 3 | 3 | 3 |
| 全快取 | 0 | 0 | 0 | 3 |
| 修改單篇 | 1 | 1 | 3 | 3 |
| 更換股票映射 | 0 | 0 | 3 | 1 |

只有修改單篇時改變該篇向量。更換映射後匯出關係已更新，舊版本雜湊不變。
原始報告的 `linux_target_acceptance` 在此版本固定為 `false`。
本票依兩份報告的 Linux 環境、乾淨 Git 基準、`passed`、逐項退出碼及 audit 判定 WSL 結果。
兩份私有 `report.json` 的 SHA256 如下。

- 線上 `ea235db6f4e723acb0551b54df04d09fa9d91aa488daa0cd78f84e19a07ab9f8`
- 離線 `18bcf5cfac10682dba66096822641191a75ef1271f78d63e7aa7ed9f8a6872aa`
