"""Validate the undated TWSE 11680 CSV without assigning a trading date."""
import re

from .offline_receipt import csv_records
from .official_adapter import report_date


COLUMNS = ('股票代號 股票名稱 融資買進 融資賣出 融資現金償還 融資前日餘額 融資今日餘額 融資限額 '
           '融券買進 融券賣出 融券現券償還 融券前日餘額 融券今日餘額 融券限額 資券互抵 註記').split()


def check_balance(increase, decrease, repaid, previous, current):
    if None in (increase, decrease, repaid, previous, current):
        return False
    if previous + increase - decrease - repaid != current:
        raise ValueError('inconsistent 11680 balance')
    return True


def production_info(headers, received_day):
    disposition, = headers.get_all('Content-Disposition', [])
    match = re.fullmatch(r'attachment; filename="(MI_MARGN_ALL_([0-9]{8})[.]csv)"', disposition or '')
    if not match:
        raise ValueError('missing 11680 production date')
    produced = report_date(match[2])
    if produced > received_day:
        raise ValueError('future 11680 production date')
    return dict(filename=match[1], production_date=produced.isoformat())


def summary(body):
    reader = csv_records(body, 11680)
    if next(reader, None) != COLUMNS:
        raise ValueError('unexpected 11680 header')
    seen = set()
    blanks = zeros = 0
    checked = dict(financing=0, short=0)
    for row in reader:
        if len(row) != len(COLUMNS):
            raise ValueError('unexpected 11680 row width')
        code = row[0].strip()
        if not re.fullmatch(r'[0-9A-Za-z]{4,12}', code) or not row[1].strip() or code in seen:
            raise ValueError('invalid or duplicate security')
        seen.add(code)
        values = {}
        for column, raw in zip(COLUMNS[2:-1], row[2:-1], strict=True):
            raw = raw.strip()
            if raw and not re.fullmatch(r'[0-9]{1,16}', raw):
                raise ValueError('invalid 11680 quantity')
            values[column] = int(raw) if raw else None
            blanks += values[column] is None
            zeros += values[column] == 0
        checked['financing'] += check_balance(
            values['融資買進'], values['融資賣出'], values['融資現金償還'],
            values['融資前日餘額'], values['融資今日餘額'])
        checked['short'] += check_balance(
            values['融券賣出'], values['融券買進'], values['融券現券償還'],
            values['融券前日餘額'], values['融券今日餘額'])
    if not seen:
        raise ValueError('empty 11680 report')
    return dict(rows=len(seen), blank_cells=blanks, zero_cells=zeros, checked_balances=checked)
