"""Normalize a saved TPEx 11856 official CSV into private daily institutional observations."""
import re

from .chip_import import DailyReport, capture_parser, import_capture

GROUPS = {
    'foreign_ex_dealers': '外資及陸資不含外資自營商', 'foreign_dealers': '外資自營商',
    'foreign_total': '外資及陸資', 'investment_trust': '投信',
    'dealer_proprietary': '自營商自行買賣', 'dealer_hedging': '自營商避險', 'dealer_total': '自營商',
}
SIDES = {'buy': '買進股數', 'sell': '賣出股數', 'net': '買賣超股數'}
METRICS = {group+'_'+side: label+suffix for group, label in GROUPS.items() for side, suffix in SIDES.items()}
METRICS['institutions_net'] = '三大法人買賣超股數合計'
COLUMNS = ['資料日期', '代號', '名稱', *METRICS.values()]


def _shares(raw, column, row_number):
    value = raw.strip()
    signed = '買賣超' in column
    if not re.fullmatch(r'[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)', value):
        raise ValueError(f'11856 row {row_number} {column}: expected integer share count')
    digits = value.replace(',', '')
    if len(digits.lstrip('+-')) > 16:
        raise ValueError(f'11856 row {row_number} {column}: oversized share count')
    parsed = int(digits)
    if (not signed and parsed < 0) or abs(parsed) > 2**53 - 1:
        raise ValueError(f'11856 row {row_number} {column}: invalid or inexact share count')
    return parsed


def _check_subtotals(values, row_number):
    for group in GROUPS:
        net = group+'_net'
        if values[group+'_buy'] - values[group+'_sell'] != values[net]:
            raise ValueError(f'11856 row {row_number} {METRICS[net]}: buy minus sell mismatch')
    subtotals = (('foreign_total', 'foreign_ex_dealers', 'foreign_dealers'),
                 ('dealer_total', 'dealer_proprietary', 'dealer_hedging'))
    for total, first, second in subtotals:
        for side in SIDES:
            key = total+'_'+side
            if values[first+'_'+side] + values[second+'_'+side] != values[key]:
                raise ValueError(f'11856 row {row_number} {METRICS[key]}: subtotal mismatch')

    # Foreign dealers are already included in the dealer category.
    for side in ('buy', 'sell'):
        if values['foreign_dealers_'+side] > values['dealer_total_'+side]:
            raise ValueError(f'11856 row {row_number} 外資自營商{SIDES[side]}: exceeds dealer total')
    total = values['foreign_ex_dealers_net'] + values['investment_trust_net'] + values['dealer_total_net']
    if total != values['institutions_net']:
        raise ValueError(f'11856 row {row_number} 三大法人買賣超股數合計: total mismatch')


def row_values(row, index):
    values = {key: _shares(raw, column, index) for (key, column), raw in zip(METRICS.items(), row[3:])}
    _check_subtotals(values, index)
    return values


def document(name, trade_date, row):
    return (f'{name} {trade_date} 三大法人買賣明細',
            f'{name} 的法人買賣明細取自櫃買中心，以原始欄名區分法人類別、買進、賣出及買賣超。')


REPORT = DailyReport(11856, 'institutional', 'tpex-institutional-2', COLUMNS, METRICS,
                     dict.fromkeys(METRICS, 'shares'), row_values, document)


def main(argv=None):
    import_capture(REPORT, capture_parser(__doc__).parse_args(argv))


if __name__ == '__main__':
    main()
