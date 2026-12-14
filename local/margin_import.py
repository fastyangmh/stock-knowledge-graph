"""Import a dated, saved TPEx margin trading receipt into private daily research."""
import re
from decimal import Decimal

from .chip_import import DailyReport, capture_parser, import_capture

METRIC_BY_COLUMN = {
    '前資餘額': 'financing_previous_balance', '資買': 'financing_buy', '資賣': 'financing_sell',
    '現償': 'financing_repayment', '資餘額': 'financing_balance', '資屬證金': 'financing_finance_company_balance',
    '資使用率': 'financing_utilization', '資限額': 'financing_limit', '前券餘額': 'short_previous_balance',
    '券賣': 'short_sell', '券買': 'short_buy', '券償': 'short_repayment', '券餘額': 'short_balance',
    '券屬證金': 'short_finance_company_balance', '券使用率': 'short_utilization', '券限額': 'short_limit',
    '資券相抵': 'offset',
}
COLUMNS = ['資料日期', '代號', '名稱', *METRIC_BY_COLUMN, '備註']


def row_values(row, index):
    values = {}
    for column, raw in zip(METRIC_BY_COLUMN, row[3:-1]):
        raw = raw.strip()
        if column.endswith('使用率'):
            if not re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{1,2})?', raw):
                raise ValueError(f'11387 row {index} {column}: expected percentage')
            values[column] = float(raw)
        else:
            if not re.fullmatch(r'[0-9]{1,16}', raw) or int(raw) > 2**53 - 1:
                raise ValueError(f'11387 row {index} {column}: expected nonnegative exact integer')
            values[column] = int(raw)
    if values['前資餘額'] + values['資買'] - values['資賣'] - values['現償'] != values['資餘額']:
        raise ValueError(f'11387 row {index} 資餘額: financing balance does not reconcile')
    if values['前券餘額'] + values['券賣'] - values['券買'] - values['券償'] != values['券餘額']:
        raise ValueError(f'11387 row {index} 券餘額: short balance does not reconcile')
    for side in ('資', '券'):
        limit, balance, utilization = side+'限額', side+'餘額', side+'使用率'
        portion = side+'屬證金'
        if values[portion] > values[balance]:
            raise ValueError(f'11387 row {index} {portion}: exceeds balance')
        if not values[limit] and values[utilization]:
            raise ValueError(f'11387 row {index} {utilization}: unexpected rate with zero quota')
        # Published percentages have up to two decimals. Preserve the source's
        # number even when it truncates rather than rounds the last digit.
        if values[limit]:
            hundredths = int(Decimal(str(values[utilization])) * 100)
            if abs(hundredths * values[limit] - 10000 * values[balance]) >= values[limit]:
                raise ValueError(f'11387 row {index} {utilization}: inconsistent percentage')
    return {METRIC_BY_COLUMN[column]: value for column, value in values.items()}


def document(name, trade_date, row):
    return (f'{name} {trade_date} 上櫃融資融券餘額',
            f'{name} 的融資與融券交易取自櫃買中心彙總表。次一營業日來源備註為「{row[-1].strip() or "空白"}」。')


REPORT = DailyReport(11387, 'margin', 'tpex-margin-3', COLUMNS,
                     {key: col for col, key in METRIC_BY_COLUMN.items()},
                     {key: 'percent' if col.endswith('使用率') else 'source_reported' for col, key in METRIC_BY_COLUMN.items()},
                     row_values, document)


def main(argv=None):
    parser = capture_parser(__doc__)
    parser.add_argument('--market', required=True, choices=('TPEX', 'TWSE'))
    args = parser.parse_args(argv)
    if args.market == 'TWSE':
        raise ValueError('11680 CSV is undated')
    import_capture(REPORT, args)


if __name__ == '__main__':
    main()
