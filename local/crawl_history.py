"""Manual, private FinMind history snapshots. No login, publication or ledger writes."""
import argparse
import hashlib
import re
import tempfile
import time
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from zoneinfo import ZoneInfo

from .collect_official import NoRedirect, atomic_bytes
from .dates import iso_date
from .http_evidence import capture_response
from .research_history import canonical, strict_json_value
from .safety import guarded_private_path

API = 'https://api.finmindtrade.com/api/v4/data'
MAX_BYTES = 8 * 1024 * 1024
DATASETS = {
    'price': 'TaiwanStockPrice',
    'revenue': 'TaiwanStockMonthRevenue',
    'institutional': 'TaiwanStockInstitutionalInvestorsBuySell',
    'margin': 'TaiwanStockMarginPurchaseShortSale',
    'income': 'TaiwanStockFinancialStatements',
    'balance': 'TaiwanStockBalanceSheet',
    'cashflow': 'TaiwanStockCashFlowsStatement',
}
MARGIN_FIELDS = (
    'MarginPurchaseBuy', 'MarginPurchaseCashRepayment', 'MarginPurchaseLimit', 'MarginPurchaseSell',
    'MarginPurchaseTodayBalance', 'MarginPurchaseYesterdayBalance', 'OffsetLoanAndShort',
    'ShortSaleBuy', 'ShortSaleCashRepayment', 'ShortSaleLimit', 'ShortSaleSell',
    'ShortSaleTodayBalance', 'ShortSaleYesterdayBalance',
)


class Restricted(Exception):
    """Stop the entire batch on authentication or quota errors."""


def check_access(status):
    if isinstance(status, str) and re.fullmatch('[0-9]{3}', status.strip()):
        status = int(status)
    if status in (401, 402, 403, 407, 429, 451, 511):
        raise Restricted()


def nonnegative(row, keys):
    if any(type(row.get(k)) is not int or row[k] < 0 for k in keys):
        raise ValueError('invalid quantity')


def label(row, key):
    text = row.get(key)
    if not isinstance(text, str) or not text.strip():
        raise ValueError('invalid label')
    return text.strip()


def validate_row(dataset, row, day):
    if dataset == 'revenue':
        previous = day.replace(day=1) - timedelta(days=1)
        label(row, 'country')
        if (any(type(row.get(k)) is not int for k in ('revenue', 'revenue_month', 'revenue_year'))
                or (row['revenue_year'], row['revenue_month']) != (previous.year, previous.month)):
            raise ValueError('invalid revenue row')
        if row.get('create_time') != '':
            iso_date(row.get('create_time'))
        return previous.strftime('%Y-%m')
    if dataset in ('income', 'balance', 'cashflow'):
        if ((day.month, day.day) not in ((3, 31), (6, 30), (9, 30), (12, 31))
                or type(row.get('value')) not in (int, float)):
            raise ValueError('invalid quarterly entry')
        label(row, 'origin_name')
        return label(row, 'type')
    if dataset == 'institutional':
        nonnegative(row, ('buy', 'sell'))
        return label(row, 'name')
    if dataset == 'margin':
        nonnegative(row, MARGIN_FIELDS)
        if not isinstance(row.get('Note'), str):
            raise ValueError('invalid margin note')
        return None
    prices = ('open', 'max', 'min', 'close')
    nonnegative(row, ('Trading_Volume', 'Trading_money', 'Trading_turnover'))
    if (any(type(row.get(k)) not in (int, float) for k in (*prices, 'spread'))
            or not 0 < row['min'] <= row['open'] <= row['max']
            or not row['min'] <= row['close'] <= row['max']):
        raise ValueError('invalid price row')


def summarize(body, dataset, symbol, start, end):
    payload = strict_json_value(body, max_bytes=MAX_BYTES)
    status = payload.get('status') if isinstance(payload, dict) else None
    check_access(status)
    if type(status) is not int or status != 200 or payload.get('msg') != 'success':
        raise ValueError('API failure')
    rows = payload.get('data')
    if not isinstance(rows, list) or not rows:
        raise ValueError('empty history')
    seen = set()
    dates = set()
    months = set()
    for row in rows:
        if not isinstance(row, dict) or row.get('stock_id') != symbol:
            raise ValueError('unexpected security')
        day = iso_date(row.get('date'))
        if not start <= day <= end:
            raise ValueError('unexpected date')
        # Some daily rows are distinguished by investor name, account or revenue month.
        row_subkey = validate_row(dataset, row, day)
        if (day, row_subkey) in seen:
            raise ValueError('duplicate row')
        seen.add((day, row_subkey))
        dates.add(day)
        if dataset == 'revenue':
            if row_subkey in months:
                raise ValueError('duplicate revenue month')
            months.add(row_subkey)
    summary = dict(rows=len(rows), first_date=min(dates).isoformat(), last_date=max(dates).isoformat())
    if months:
        summary['revenue_months'] = sorted(months)
        summary['missing_create_time'] = sum(row['create_time'] == '' for row in rows)
    return summary


def plan(args):
    for symbol in args.symbols:
        for dataset in args.datasets:
            url = API + '?' + urlencode(dict(dataset=DATASETS[dataset], data_id=symbol,
                                             start_date=args.start, end_date=args.end))
            yield dict(provider='FinMind', dataset=DATASETS[dataset], symbol=symbol, url=url,
                       license_url='https://finmind.github.io/Disclaimer/', status='pending', table=dataset,
                       start=args.start.isoformat(), end=args.end.isoformat())


def capture(folder, item):
    dataset, symbol, url = item['table'], item['symbol'], item['url']
    request = Request(url, headers={'User-Agent': 'StockKnowledgeGraph/0.3 (private research)',
                                    'Accept': 'application/json'})
    started = datetime.now(timezone.utc)
    try:
        with build_opener(NoRedirect()).open(request, timeout=20) as response:
            check_access(response.status)
            body = capture_response(response, url, MAX_BYTES)
    except HTTPError as error:
        with error:
            check_access(error.code)
        return dict(status='failed', reason='http_error', http_status=error.code)
    except (OSError, HTTPException):
        return dict(status='failed', reason='network_error')
    received = datetime.now(timezone.utc)
    meta = body.metadata
    if (meta['http_status'] != 200 or meta['response_url'] != url
            or (meta['content_type'] or '').partition(';')[0].lower().strip() != 'application/json'):
        raise ValueError('unexpected response')
    summary = summarize(body, dataset, symbol, iso_date(item['start']), iso_date(item['end']))
    path = folder / f'{symbol}-{dataset}.response'
    atomic_bytes(path, body)
    return dict(status='saved', path=path.name, started_at=started.isoformat(),
                received_at=received.isoformat(), bytes=len(body), sha256=hashlib.sha256(body).hexdigest(),
                http_status=meta['http_status'], mime=meta['content_type'], **summary)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('local/private/history-captures'))
    parser.add_argument('--symbols', nargs='+', action='extend', required=True)
    parser.add_argument('--datasets', nargs='+', action='extend', choices=DATASETS, required=True)
    parser.add_argument('--start', type=iso_date, required=True)
    parser.add_argument('--end', type=iso_date, required=True)
    args = parser.parse_args(argv)
    if (any(not re.fullmatch('[0-9]{4}', code) for code in args.symbols)
            or len(set(args.symbols)) != len(args.symbols) or len(set(args.datasets)) != len(args.datasets)
            or len(args.symbols) * len(args.datasets) > 60):
        parser.error('provide unique four-digit codes and unique datasets, at most 60 requests per batch')
    if not args.start <= args.end <= datetime.now(ZoneInfo('Asia/Taipei')).date():
        parser.error('require start <= end <= today in Taipei')
    try:
        root = guarded_private_path(args.root)
    except (OSError, RuntimeError, ValueError):
        parser.error('require a private destination')
    try:
        return run_batch(root, args)
    except OSError:
        parser.error('failed to create or save the private batch')


def run_batch(root, args):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder = Path(tempfile.mkdtemp(dir=root, prefix='capture-'))
    results = list(plan(args))
    report = folder / 'report.json'
    atomic_bytes(report, canonical(results))
    for index, item in enumerate(results):
        if index:
            time.sleep(13)
        try:
            item.update(capture(folder, item))
        except Restricted:
            item.update(status='failed', reason='access_restricted')
        except (ValueError, RecursionError, OverflowError):
            item.update(status='failed', reason='invalid_response')
        # Ambiguous or incomplete responses may conceal an access restriction.
        if item['status'] == 'failed':
            for remaining in results[index + 1:]:
                remaining.update(status='skipped', reason='previous_failure')
        atomic_bytes(report, canonical(results))
        if item['status'] == 'failed':
            break
    print(report)
    return 0 if all(row['status'] == 'saved' for row in results) else 2


if __name__ == '__main__':
    raise SystemExit(main())
