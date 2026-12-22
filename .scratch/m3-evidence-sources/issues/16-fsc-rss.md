# M3-16 金管會新聞稿 RSS 清單

**Parent:** [P1-05](../../../docs/DEVELOPMENT_BACKLOG.md#p1-05重大訊息新聞與產業證據)

**Status:** resolved

**Blocked by:** 無。已核對當日原件。

基準 d5270217e695861b6c0bf21340ec71414ddbb8ad。依 M3-14、封存 775e4f0 的第 07 票和政府目錄 6040。
沿用私有單份收據，只取官方 RSS 2.0 的清單欄位。原始 XML 私存，不追蹤連結，
不將 description 文字或 HTML 投影進文章、個股、提醒、模型或公開資料。

## 驗收與測試邊界

- CLI／原件。核對來源、格式、收據、欄位、標題、連結、唯一 GUID、發布時間、
  序位及 description 有無。拒絕異常 XML、危險宣告、未審查網址、欄位漂移、未來時間及重複鍵。
  失敗保全舊檔。不得改動 CSV 來源的收據限定或啟用下載器。
- 研究／SQLite／版本稽核／整組還原。兩來源獨立、早截止、重送與同時衝突。
  仍須有個股觀察，個股和單位佐證不得引用已知 RSS 或新聞出處。舊 11546 可回讀。
- WSL2 私有實際全檔逐筆重建與兩來源合庫演練。記錄來源使用範圍及獨立核對缺口。
  跨期修訂及其他獨立原件另依 M3-17 追蹤。無前端與發布變更。

## 驗收證據

2026-12-14 WSL2 Python 3.11.14。[操作、授權和實測](../../../docs/NEWS_INDEX.md#金管會新聞稿-rss)。
來源 593 個 GUID，兩來源共 1,407 筆。27 次 CLI 退出 0，9 個版本逐檔還原。
同源識別碼對照與待查網址差異見 [M3-17](17-news-samples.md)。

八檔焦點測試 142 項及 237 個子測試通過，退出 0。完整驗收及候選提交見 PR。

```bash
uv run --locked python -m pytest -q --tb=short local/tests/test_fsc_news.py local/tests/test_news_index.py local/tests/test_portable_backup.py local/tests/test_institutional_import.py local/tests/test_margin_import.py local/tests/test_industry_import.py local/tests/test_announcement_import.py local/tests/test_official_sources.py
uv run --locked python -m local.check
```
