"""Locate positive trading activity for manual review of market calendar evidence."""
import re

from .official_adapter import report_date
from .offline_receipt import csv_records

TWSE = '日期 成交股數 成交金額 成交筆數 發行量加權股價指數 漲跌點數'.split()
TPEX = ('資料日期 代號 名稱 收盤 漲跌 開盤 最高 最低 均價 成交股數 成交金額 成交筆數 '
        '最後買價 最後賣價 發行股數 次日參考價 次日漲停價 次日跌停價').split()


def twse_summary(body):
    return _summary(csv_records(body, 11672), TWSE)


def tpex_summary(body):
    return _summary(csv_records(body, 11370), TPEX)


def _summary(rows, columns):
    if next(rows, None) != columns:
        raise ValueError('unexpected activity columns')
    start = columns.index('成交股數')
    activity = {}
    seen = set()
    for number, row in enumerate(rows, 2):
        if len(row) != len(columns) or not re.fullmatch('[0-9]{7}', row[0]) or row[0].startswith('000'):
            raise ValueError('invalid activity row or ROC date')
        day = report_date(row[0]).isoformat()
        key = day
        if columns == TPEX:
            key = row[1].strip()
            if not re.fullmatch('[0-9A-Za-z]{4,12}', key) or not row[2].strip():
                raise ValueError('invalid activity security')
            if activity and day not in activity:
                raise ValueError('multiple dates in TPEx activity')
        if key in seen:
            raise ValueError('duplicate activity record')
        seen.add(key)
        quantities = row[start:start+3]
        if not all(re.fullmatch('[0-9]+', value) for value in quantities):
            raise ValueError('invalid activity quantity')
        info = activity.setdefault(day, dict(positive_rows=0, first_record=None))
        if all(value.strip('0') for value in quantities):
            info['positive_rows'] += 1
            if info['first_record'] is None:
                info['first_record'] = number
    if not activity:
        raise ValueError('empty activity table')
    return dict(rows=len(seen), trade_date=max(activity), activity=activity)
