"""Profile the TPEx 11857 report without converting amounts to institutional shares."""
import re

from .offline_receipt import csv_records
from .official_adapter import report_date

COLUMNS = ('資料日期 排行 代號 名稱 自行買賣買進金額 自行買賣賣出金額 自行買賣買賣超 '
           '避險買進金額 避險賣出金額 避險買賣超 買賣超').split()


def _amounts(row):
    for column, raw in zip(COLUMNS[4:], row[4:], strict=True):
        pattern = r'[+-]?[0-9]{1,16}' if column.endswith('買賣超') else r'[0-9]{1,16}'
        value = raw.strip()
        if not re.fullmatch(pattern, value):
            raise ValueError('invalid 11857 amount')
        yield int(value)


def summary(body):
    records = csv_records(body, 11857)
    if next(records, None) != COLUMNS:
        raise ValueError('unexpected 11857 header')
    dates = set()
    seen = set()
    differences = dict(proprietary=0, hedging=0, total=0, rows=0)
    for rank, row in enumerate(records, 1):
        if len(row) != len(COLUMNS):
            raise ValueError('unexpected 11857 row width')
        day, order, code, name = (v.strip() for v in row[:4])
        if order != str(rank) or not re.fullmatch(r'[0-9]{7}', day) or day.startswith('000'):
            raise ValueError('invalid 11857 ranking or date')
        if not re.fullmatch(r'[0-9A-Za-z]{4,12}', code) or not name or code in seen:
            raise ValueError('invalid or duplicate security')
        dates.add(report_date(day))
        seen.add(code)
        buy, sell, net, hedge_buy, hedge_sell, hedge_net, total = _amounts(row)
        proprietary_gap = buy - sell != net
        hedging_gap = hedge_buy - hedge_sell != hedge_net
        total_gap = net + hedge_net != total
        differences['proprietary'] += proprietary_gap
        differences['hedging'] += hedging_gap
        differences['total'] += total_gap
        differences['rows'] += proprietary_gap or hedging_gap or total_gap
    if len(dates) != 1:
        raise ValueError('expected a single 11857 date')
    trade_day, = dates
    return dict(rows=len(seen), trade_date=trade_day.isoformat(), net_differences=differences)
