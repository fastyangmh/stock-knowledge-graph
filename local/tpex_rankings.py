"""Validate the common date, ranking and security fields of private TPEx reports."""
import re

from .offline_receipt import csv_records
from .official_adapter import report_date


def ranked_rows(dataset, body, fields):
    columns = ['資料日期', '排行', '代號', '名稱', *fields]
    records = csv_records(body, dataset)
    if next(records, None) != columns:
        raise ValueError('unexpected ranking header')
    trade_day = None
    seen = set()
    for rank, row in enumerate(records, 1):
        if len(row) != len(columns):
            raise ValueError('unexpected ranking row width')
        day, order, code, name, *values = (v.strip() for v in row)
        if order != str(rank) or not re.fullmatch(r'[0-9]{7}', day) or day.startswith('000'):
            raise ValueError('invalid ranking or date')
        if not re.fullmatch(r'[0-9A-Za-z]{4,12}', code) or not name or code in seen:
            raise ValueError('invalid or duplicate security')
        date = report_date(day)
        if trade_day is not None and date != trade_day:
            raise ValueError('mixed ranking dates')
        trade_day = date
        seen.add(code)
        yield rank, date, values
    if not seen:
        raise ValueError('empty ranking')


def usage_summary(body):
    for count, day, (rate,) in ranked_rows(20212, body, ['使用率']):
        if not re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{1,2})?', rate):
            raise ValueError('invalid 20212 usage ratio')
    return dict(rows=count, trade_date=day.isoformat())


def gain_summary(body):
    differences = 0
    for count, day, values in ranked_rows(20213, body, ['前日餘額', '本日餘額', '使用張數']):
        if not all(re.fullmatch(r'[0-9]{1,16}', v) for v in values):
            raise ValueError('invalid 20213 quantity')
        previous, current, used = map(int, values)
        differences += current - previous != used
    return dict(rows=count, trade_date=day.isoformat(), change_differences=differences)
