"""Check TPEx short sales in private captures, retaining the original scales."""
import re

from .chip_import import security_rows

TRADES = '資料日期 代號 名稱 融券賣出成交張數 融券賣出成交金額 借券賣出成交張數 借券賣出成交金額'.split()
BALANCES = ('資料日期 股票代號 股票名稱 融券前日餘額 融券賣出 融券買進 融券現券 融券當日餘額 融券限額 '
            '借券賣出前日餘額 借券賣出當日賣出 借券賣出當日還券 借券賣出當日調整數額 '
            '借券賣出當日餘額 次一營業日可借券賣出限額 備註').split()


def quantities(dataset, columns, body):
    for _, row, day, _, _ in security_rows(dataset, columns, body):
        if not re.fullmatch(r'[0-9]{7}', row[0].strip()) or day.year <= 1911:
            raise ValueError('expected a seven-digit ROC date')
        values = []
        for field, raw in zip(columns[3:], row[3:], strict=True):
            if field == '備註':
                continue
            pattern = r'[+-]?[0-9]{1,16}' if field == '借券賣出當日調整數額' else r'[0-9]{1,16}'
            if not re.fullmatch(pattern, raw.strip()):
                raise ValueError('invalid short sale quantity or amount')
            values.append(int(raw))
        yield day, values


def balance_summary(body):
    for count, (day, values) in enumerate(quantities(11632, BALANCES, body), 1):
        previous, sold, bought, repaid, current, _ = values[:6]
        if previous + sold - bought - repaid != current:
            raise ValueError('inconsistent margin short balance')
        opening, borrowed_sales, returned, adjustment, closing, _ = values[6:]
        if opening + borrowed_sales - returned + adjustment != closing:
            raise ValueError('inconsistent borrowed short balance')
    return dict(rows=count, trade_date=day.isoformat())


def trade_summary(body):
    for count, (day, _) in enumerate(quantities(17249, TRADES, body), 1):
        pass
    return dict(rows=count, trade_date=day.isoformat())
