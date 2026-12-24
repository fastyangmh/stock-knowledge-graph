# 2026-12-24 上市資券日期核對

基準 `7d684cee14b9d492d752dc8ee07e04a1e087f53c`，本機受測程式提交為 `596db499a06465aaaab6b1f6bc735be43ad8fabd`。
WSL2 Linux、Python 3.11.14。操作條件及欄位見[資券匯入](MARGIN_TRADING.md#上市交易日查證與匯入)。
[本票](../.scratch/m3-evidence-sources/issues/11-margin-sources.md)的其他條件仍待驗。

合成回歸使用 `uv run --locked python -m pytest -q local/tests/test_listed_margin_research.py local/tests/test_margin_import.py`。
先重現新版空白沿用前值、未選股完整列餘額錯誤仍匯入、重播忽略總量限制、同批跨股日期矛盾、遺漏對照批次或未選股回應與提早登錄，混入不同查詢期間等問題。修正後 34 項測試及 56 個子測試通過，退出 0。

完整基準與前版 `53a83b3` 均執行 `uv run --locked python -m local.check --frontend`，
退出 0。前版 1,254 項 Python、1,182 個子測試及 60 項前端測試。此後補測批次期間在登錄及重播的一致性，並以有效的雙股批次核對
未選代號的原件缺失與狀態矛盾。各候選、遠端與合併提交的完整檢查以本機私有報告按 SHA 分列，
不將前版結果算入新版。若 GitHub 使用同樹提交，可按本次 PR 的程式樹重驗。

真實私有重播的 Bash 操作如下。保留三股專用 `margin` 批次，取其中所有成功的代號。
`history` 為該批歷史原件根目錄，區間 2026-12-16 至 2026-12-23。`raw` 底下
`22` 和 `23` 目錄各放當日完整 `11680` 目錄，包括 CSV 和收據。
`out` 指向兩者外的新私有目錄。不得以新下載檔取代舊批次。

```bash
set -eu
mapfile -t symbols < <(uv run --locked python -c '
import json,sys
rows=json.load(open(sys.argv[1]))
print(*(r["symbol"] for r in rows if r["status"]=="saved" and r["table"]=="margin"),sep="\n")
' "$history/report.json")
test "${#symbols[@]}" -eq 3
function replay_margin_sample() {
  local day="$1"
  shift
  uv run --locked python -m local.research --input "$out/$day.json" \
    --symbols "${symbols[@]}" --history-db "$out/ledger.db" --output-root "$out/runs" "$@"
}
for day in 22 23
do
  uv run --locked python -m local.margin_import --market TWSE --manifest "$raw/$day/11680/manifest.json" \
    --trade-date "2026-12-$day" --symbols "${symbols[@]}" --history-report "$history/report.json" \
    --output "$out/$day.json"
  replay_margin_sample "$day"
  if [ "$day" = 22 ]; then
    first=$(uv run --locked python -c '
import json,sys,pathlib
root=pathlib.Path(sys.argv[1])
run=json.loads((root/"latest.json").read_bytes())["run"]
print(json.loads((root/run/"report.json").read_bytes())["known_at"])
' "$out/runs")
  fi
done
replay_margin_sample 23
replay_margin_sample 23 --known-at "$first"
uv run --locked python -m local.bundle_audit --root "$out/runs"
uv run --locked python -m local.portable_backup create --ledger "$out/ledger.db" --runs "$out/runs" \
  --input "$out/22.json" --input "$out/23.json" --raw "$raw/22" --raw "$raw/23" --raw "$history" \
  --output "$out/backup"
uv run --locked python -m local.portable_backup restore --bundle "$out/backup" --destination "$out/restored"
uv run --locked python -m local.bundle_audit --root "$out/restored/runs"
```

兩批各 1,321 列，三個代號各取得六個交易日的對照。兩日匯入 33、31 筆，
重送未增加，第一版截止仍為 33 筆。命令退出 0，四版稽核與 WSL 本機還原通過。
另逐筆核回政府原件雜湊、列號、欄名、數字及 SQLite 數量。
只驗此三股兩日的資料對照。沒有聲稱兩者來自獨立上游或空白等於零。
