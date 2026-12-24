"""Match each selected 11680 row to dated private margin history, entirely offline."""
import base64
import hashlib
import re
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from .dates import analysis_cutoff, iso_date, timestamp
from .offline_receipt import MAX_RECEIPT, read_private

REFERENCE_COLUMNS = {
    '融資買進': 'MarginPurchaseBuy', '融資賣出': 'MarginPurchaseSell',
    '融資現金償還': 'MarginPurchaseCashRepayment', '融資前日餘額': 'MarginPurchaseYesterdayBalance',
    '融資今日餘額': 'MarginPurchaseTodayBalance', '融資限額': 'MarginPurchaseLimit',
    '融券買進': 'ShortSaleBuy', '融券賣出': 'ShortSaleSell',
    '融券現券償還': 'ShortSaleCashRepayment', '融券前日餘額': 'ShortSaleYesterdayBalance',
    '融券今日餘額': 'ShortSaleTodayBalance', '融券限額': 'ShortSaleLimit', '資券互抵': 'OffsetLoanAndShort',
}


def reference_name(symbol):
    return f'{symbol}-margin.response'


def request_identity(receipt, symbol, table):
    from .crawl_history import plan
    start, end = iso_date(receipt.get('start')), iso_date(receipt.get('end'))
    if start > end:
        raise ValueError('invalid history request period')
    expected, = plan(SimpleNamespace(symbols=[symbol], datasets=[table], start=start, end=end))
    del expected['status']
    if any(receipt.get(k) != v for k, v in expected.items()):
        raise ValueError('invalid history request identity')
    return expected


def check_failure(item, request, stopped):
    status, reason = item.get('status'), item.get('reason')
    fields = request.keys() | {'status', 'reason'}
    if stopped:
        valid = status == 'skipped' and reason == 'previous_failure'
    elif reason == 'http_error':
        code = item.get('http_status')
        fields.add('http_status')
        valid = (status == 'failed' and type(code) is int and 300 <= code <= 599
                 and code not in (401, 402, 403, 407, 429, 451, 511))
    else:
        valid = status == 'failed' and reason in ('network_error', 'invalid_response', 'access_restricted')
    if not valid or item.keys() != fields:
        raise ValueError('incomplete or inconsistent historical failure')


def check_success(item, request, name):
    from .crawl_history import MAX_BYTES
    fields = request.keys() | {'status', 'started_at', 'received_at', 'http_status', 'mime', 'path',
                               'bytes', 'sha256', 'rows', 'first_date', 'last_date'}
    if item['table'] == 'revenue':
        fields.update(('revenue_months', 'missing_create_time'))
    if (item.keys() != fields or type(item['http_status']) is not int or item['http_status'] != 200
            or not isinstance(item['mime'], str) or item['mime'].partition(';')[0].lower().strip() != 'application/json'
            or timestamp(item['started_at']) > analysis_cutoff(item['received_at'])
            or item['path'] != name or type(item['bytes']) is not int or not 0 < item['bytes'] <= MAX_BYTES
            or not isinstance(item['sha256'], str) or not re.fullmatch('[a-f0-9]{64}', item['sha256'])
            or type(item['rows']) is not int or item['rows'] < 1
            or not iso_date(item['start']) <= iso_date(item['first_date']) <= iso_date(item['last_date'])
            <= iso_date(item['end']) <= timestamp(item['received_at']).astimezone(ZoneInfo('Asia/Taipei')).date()):
        raise ValueError('invalid historical response reference')


def check_batch_period(entries):
    if not 1 <= len(entries) <= 60 or not all(isinstance(item, dict) for item in entries):
        raise ValueError('invalid history batch')
    if any((r.get('start'), r.get('end')) != (entries[0].get('start'), entries[0].get('end')) for r in entries):
        raise ValueError('inconsistent history request dates')


def history_report(body):
    """Accept only a finished crawler plan. Never follow a receipt-supplied path."""
    from .crawl_history import DATASETS
    from .research_history import strict_json_value
    entries = strict_json_value(body, max_bytes=MAX_RECEIPT)
    if not isinstance(entries, list):
        raise ValueError('invalid history report')
    check_batch_period(entries)
    receipts = {}
    stopped = False
    symbols, tables = {}, {}
    for item in entries:
        symbol, table = item.get('symbol'), item.get('table')
        if (not isinstance(symbol, str) or not re.fullmatch('[0-9]{4}', symbol)
                or not isinstance(table, str) or table not in DATASETS):
            raise ValueError('invalid historical selection')
        request = request_identity(item, symbol, table)
        symbols[symbol] = tables[table] = None
        if stopped or item.get('status') != 'saved':
            check_failure(item, request, stopped)
            stopped = True
            continue
        name = f'{symbol}-{table}.response'
        check_success(item, request, name)
        receipts[name] = item
    if [(r['symbol'], r['table']) for r in entries] != [(s, t) for s in symbols for t in tables]:
        raise ValueError('invalid history batch order')
    return receipts


def read_references(path, selected):
    from .crawl_history import MAX_BYTES
    if path.name != 'report.json':
        raise ValueError('expected original report.json')
    report = read_private(path, MAX_RECEIPT)
    receipts = history_report(report)
    history_batch_sha256 = hashlib.sha256(report).hexdigest()
    references = {}
    remaining = MAX_BYTES
    for name, receipt in receipts.items():
        if receipt['table'] != 'margin' or 'TW:'+receipt['symbol'] not in selected:
            raw = read_private(path.parent/name, MAX_BYTES)
            checked_data(raw, receipt, receipt['symbol'], receipt['table'])
    for sid in sorted(selected):
        symbol = sid[3:]
        name = reference_name(symbol)
        if name not in receipts:
            raise ValueError('expected one margin history receipt per selected stock')
        raw = read_private(path.parent/name, remaining)
        remaining -= len(raw)
        references[symbol] = dict(receipt=receipts[name], body=base64.b64encode(raw).decode('ascii'),
                                  history_batch_sha256=history_batch_sha256)
    return references


def validate_scope(references, selected):
    from .crawl_history import MAX_BYTES
    if not isinstance(references, dict) or set(references) != {sid[3:] for sid in selected}:
        raise ValueError('11680 requires a dated reference per selected stock')
    check_batch_period([r['receipt'] for r in references.values()])
    digests = {r['history_batch_sha256'] for r in references.values()}
    if len(digests) != 1 or not all(isinstance(x, str) and re.fullmatch('[0-9a-f]{64}', x) for x in digests):
        raise ValueError('invalid original history report hash')
    # Each declared size is also compared with the decoded length in dated_rows.
    remaining = MAX_BYTES
    for reference in references.values():
        size = reference['receipt']['bytes']
        if type(size) is not int or not 0 < size <= remaining:
            raise ValueError('invalid aggregate margin history size')
        remaining -= size


def checked_data(raw, receipt, symbol, table):
    from .crawl_history import Restricted, summarize
    from .research_history import canonical
    start, end = iso_date(receipt['start']), iso_date(receipt['end'])
    request = request_identity(receipt, symbol, table)
    check_success(receipt, request, f'{symbol}-{table}.response')
    try:
        counts = summarize(raw, table, symbol, start, end)
    except Restricted as exc:
        raise ValueError('unavailable history data') from exc
    expected = dict(**request, status='saved', path=f'{symbol}-{table}.response', started_at=receipt['started_at'],
                    received_at=receipt['received_at'], bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(),
                    http_status=200, mime=receipt['mime'], **counts)
    if canonical(receipt) != canonical(expected):
        raise ValueError('history receipt mismatch')


def dated_rows(symbol, reference):
    from .crawl_history import MAX_BYTES
    from .research_history import strict_json_value
    if set(reference) != {'receipt', 'body', 'history_batch_sha256'}:
        raise ValueError('invalid margin history reference')
    raw = base64.b64decode(reference['body'], validate=True)
    receipt = reference['receipt']
    checked_data(raw, receipt, symbol, 'margin')
    return strict_json_value(raw, max_bytes=MAX_BYTES)['data'], timestamp(receipt['received_at'])


def verify_reference(symbol, note, numbers, target, reference):
    records, received = dated_rows(symbol, reference)

    def matches(row):
        # Reference zero may corroborate an empty cell but cannot supply its value.
        return all(row[key] == (numbers[col] if numbers[col] is not None else 0)
                   for col, key in REFERENCE_COLUMNS.items())

    matches_by_day = [row for row in records if matches(row)]
    if (not any(numbers.values()) or len(matches_by_day) != 1 or matches_by_day[0]['date'] != target.isoformat()
            or matches_by_day[0]['Note'].strip() != note.strip()):
        raise ValueError('ambiguous or inconsistent 11680 trading date')
    return received
