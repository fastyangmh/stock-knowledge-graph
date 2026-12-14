# M3-13 晚到公告的跨秒回歸

**Parent:** [P1-05](../../../docs/DEVELOPMENT_BACKLOG.md#p1-05重大訊息新聞與產業證據)

**Status:** resolved

**Blocked by:** 無

基準 4f4ef07ac5000103e8aaa764ea60f2293f07ebb4。#30 合併後 WSL 完整回歸發現
`test_backfilled_capture_preserves_the_first_registered_parent` 兩次研究跨秒時圖譜不同。
依 M3-06 與 P2-04 核對晚補舊檔不變動首次登錄、來源與修訂目標。

## 驗收與測試邊界

使用合成原件經公告 CLI、研究、版本稽核，重現跨秒並定位差異。保留兩個版本各自的
導出時間，核對股文、邊、首次登錄及後續原父版修訂。重跑原測試、公告單檔及完整檢查。
不推論實際通知品質、其他平台或瀏覽器結果。

## 驗收記錄

2026-12-14 WSL2 Python 3.11.14。兩次研究刻意間隔 1.05 秒，原測試 2/2 失敗。
縮到一列後只見 `generated_at` 和 `edges[].as_of` 因每次輸出而變。僅調整
`local/tests/test_announcement_import.py` 的斷言，逐一比對全部節點與邊上除產生時間
以外的欄位，保留後續更正指向首次快照的檢查。產品時間與資料格式維持原狀。

同一跨秒實驗修正後 2/2 通過。公告單檔 31 項及 26 個子測試，
[原件重送及備份還原](../../../docs/ANNOUNCEMENTS.md) 16 次私有 CLI 均退出 0。
以下為可重跑的合成跨秒實驗及回歸。驗收提交及完整輸出摘要另存於對應 PR。

```bash
uv run --locked python - <<'PY'
import time,unittest
from local.tests.test_announcement_import import AnnouncementTests
class Spaced(AnnouncementTests):
    maxDiff=None
    calls=0
    def research(self,*args,**kwargs):
        self.calls+=1
        if self.calls==2:
            time.sleep(1.05)
        return super().research(*args,**kwargs)
result=unittest.TextTestRunner().run(unittest.TestSuite([Spaced("test_backfilled_capture_preserves_the_first_registered_parent") for _ in range(2)]))
raise SystemExit(not result.wasSuccessful())
PY
uv run --locked python -m pytest -q local/tests/test_announcement_import.py
uv run --locked python -m local.check --frontend
```
