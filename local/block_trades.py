"""Daily totals and source record numbers for private block trade review."""
import re
from decimal import Decimal

from .official_adapter import report_date
from .offline_receipt import csv_records

TWSE_COLUMNS = '日期 交易別 類別 成交股數 成交股數占市場比重% 成交金額 成交金額占市場比重%'.split()
TPEX_COLUMNS = '成交日期 類別 成交筆數 成交股數 成交股數占全市場比重 成交金額 成交金額占全市場比重'.split()


def twse_summary(body):
    return _summary(csv_records(body, 11756), TWSE_COLUMNS,
                    {'逐筆交易/單一證券', '逐筆交易/股票組合', '配對交易/單一證券', '配對交易/股票組合'})


def tpex_summary(body):
    return _summary(csv_records(body, 17265), TPEX_COLUMNS,
                    {'逐筆交易-單一型', '逐筆交易-組合型', '配對交易-單一型', '配對交易-組合型'})


def _summary(rows, columns, categories):
    if next(rows, None) != columns:
        raise ValueError('unexpected block trade columns')
    category_end = columns.index('類別') + 1
    quantities = {'shares': 3, 'turnover_raw': 5}
    if '成交筆數' in columns:
        quantities['trades'] = 2
    days = {}
    for number, row in enumerate(rows, 2):
        if len(row) != len(columns) or not re.fullmatch('[0-9]{7}', row[0]) or row[0].startswith('000'):
            raise ValueError('invalid block trade row or ROC date')
        day = report_date(row[0]).isoformat()
        label = '/'.join(row[1:category_end])
        info = days.setdefault(day, dict(records={}))
        if len(days) > 366:
            raise ValueError('too many block trade dates')
        if label not in categories or label in info['records']:
            raise ValueError('unknown or duplicate block trade category')
        info['records'][label] = number
        for weight in (row[4], row[6]):
            if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', weight) or Decimal(weight) > 100:
                raise ValueError('invalid block trade weight')
        for name, index in quantities.items():
            if not re.fullmatch('[0-9]{1,20}', row[index]):
                raise ValueError('invalid block trade quantity')
            info[name] = info.get(name, 0) + int(row[index])
    if not days:
        raise ValueError('empty block trade data')
    for info in days.values():
        if info['records'].keys() != categories:
            raise ValueError('incomplete block trade day')
        for name in quantities:
            info[name] = str(info[name])
    return dict(rows=number - 1, trade_date=max(days), block_trades=days)
