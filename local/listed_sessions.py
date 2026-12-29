"""Check TWSE session reports without attributing a trading date or unit multiplier."""
import re

from .offline_receipt import csv_records


COLUMNS = {
    11676: '證券代號 證券名稱 成交股數 成交筆數 成交金額 成交價 最後揭示買價 最後揭示買量 最後揭示賣價 最後揭示賣量'.split(),
    11678: '證券代號 證券名稱 成交數量 成交筆數 成交金額 成交價 最後揭示買量 最後揭示賣量'.split(),
}


def summary(dataset, body):
    columns = COLUMNS[dataset]
    reader = csv_records(body, dataset)
    if next(reader, None) != columns:
        raise ValueError('unexpected session header')
    quantity = '成交股數' if dataset == 11676 else '成交數量'
    totals = {quantity: 0, '成交筆數': 0, '成交金額': 0}
    seen = set()
    reported = 0
    for row in reader:
        if len(row) != len(columns):
            raise ValueError('unexpected session row width')
        code = row[0].strip()
        if not re.fullmatch(r'[0-9A-Za-z]{4,12}', code) or not row[1].strip() or code in seen:
            raise ValueError('invalid or duplicate security')
        seen.add(code)
        values = {}
        for column, raw in zip(columns[2:], row[2:], strict=True):
            value = raw.strip()
            pattern = r'[0-9]{1,20}(?:[.][0-9]{1,20})?' if column.endswith('價') else r'[0-9]{1,20}'
            if value and not re.fullmatch(pattern, value):
                raise ValueError('invalid session value')
            values[column] = value
        cells = [values[column] for column in totals]
        if not any(cells):
            continue
        if not all(cells):
            raise ValueError('incomplete session trade')
        trade = [int(value) for value in cells]
        if any(trade) and not values['成交價']:
            raise ValueError('missing trade price')
        reported += 1
        for column, value in zip(totals, trade, strict=True):
            totals[column] += value
    if not seen:
        raise ValueError('empty session report')
    return dict(rows=len(seen), reported_rows=reported, totals={k: str(v) for k, v in totals.items()})
