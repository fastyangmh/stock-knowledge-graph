"""Profile the TPEx 11857 report without converting amounts to institutional shares."""
import re

from .tpex_rankings import ranked_rows

FIELDS = ('自行買賣買進金額 自行買賣賣出金額 自行買賣買賣超 '
          '避險買進金額 避險賣出金額 避險買賣超 買賣超').split()


def _amounts(row):
    for column, value in zip(FIELDS, row, strict=True):
        pattern = r'[+-]?[0-9]{1,16}' if column.endswith('買賣超') else r'[0-9]{1,16}'
        if not re.fullmatch(pattern, value):
            raise ValueError('invalid 11857 amount')
        yield int(value)


def summary(body):
    differences = dict(proprietary=0, hedging=0, total=0, rows=0)
    for count, trade_day, row in ranked_rows(11857, body, FIELDS):
        buy, sell, net, hedge_buy, hedge_sell, hedge_net, total = _amounts(row)
        proprietary_gap = buy - sell != net
        hedging_gap = hedge_buy - hedge_sell != hedge_net
        total_gap = net + hedge_net != total
        differences['proprietary'] += proprietary_gap
        differences['hedging'] += hedging_gap
        differences['total'] += total_gap
        differences['rows'] += proprietary_gap or hedging_gap or total_gap
    return dict(rows=count, trade_date=trade_day.isoformat(), net_differences=differences)
