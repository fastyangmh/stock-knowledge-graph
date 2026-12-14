"""Identities of source observations in existing quarterly normalized snapshots."""
import calendar
from datetime import date
import re
from zoneinfo import ZoneInfo

from . import quarterly_income
from .financial_definitions import financial_definition
from .official_adapter import number
from .quarterly_review import reviewed_fields
from .dates import iso_date, timestamp

MOPS = {f'mops_{dataset}': spec for dataset, spec in quarterly_income.SOURCES.items()}


def period_end(roc_year, quarter):
    if not re.fullmatch(r'[0-9]{3}', roc_year) or quarter not in ('1', '2', '3', '4'):
        raise ValueError('expected ROC year and quarter 1..4')
    year, month = int(roc_year) + 1911, int(quarter) * 3
    return date(year, month, calendar.monthrange(year, month)[1])


def quarterly_receipt(payload):
    """Return the identity and checksum of the evidence observed at one time."""
    if 'source_revision' in payload:
        return None
    metadata = payload['metadata']
    if metadata.get('adapter_version') == 'mops-quarterly-v1':
        if any(row.get('normalization_version') != metadata['adapter_version']
               for row in payload.get('financial_metrics', [])):
            raise ValueError('quarterly normalization version differs from source adapter')
        receipt, = metadata['source_snapshots']
        observed = timestamp(metadata['observed_at'])
        if (receipt['dataset_id'] not in MOPS or timestamp(receipt['retrieved_at']) != observed or
                [s['source_id'] for s in payload['sources']] != [receipt['dataset_id']]):
            raise ValueError('quarterly receipt time or source differs from observation')
        if not re.fullmatch('[a-f0-9]{64}', receipt['sha256']):
            raise ValueError('invalid quarterly source checksum')
        validate_cells(payload, receipt, observed)
        return (receipt['dataset_id'], observed), receipt['sha256']
    if any(source['source_id'] in MOPS for source in payload.get('sources', [])):
        raise ValueError('quarterly source requires its adapter version')
    return None


def missing_cells(payload):
    """Read explicit source markers, including those written by the first v1 adapters."""
    metadata = payload['metadata']
    adapter = metadata.get('adapter_version')
    if 'source_revision' in payload or adapter != 'mops-quarterly-v1':
        return
    source, = payload['sources']
    sid = source['source_id']
    for cell in metadata.get('missing_values', []):
        if cell['raw_value'].strip() not in ('', '-', '--', 'N/A'):
            raise ValueError('expected explicit missing quarterly source marker')
        metric, _ = MOPS[sid][-1][cell['source_field']]
        stock_id, end = cell['stock_id'], cell['period_end']
        yield dict(source_id=sid, stock_id=stock_id, period_end=end, period_type='quarter',
                   metric=metric, available_at=metadata['observed_at'])


def check_same_observation(payload, prior):
    """A cutoff may hide the new review during replay, so reject conflicts on admission."""
    reviewed = payload['metadata'].get('reviewed_at')
    previous_time = prior['metadata'].get('reviewed_at')
    if not reviewed or not previous_time or timestamp(reviewed) != timestamp(previous_time):
        return

    def cells(data):
        return {(r['stock_id'], r['period_end'], r['source_field']): r
                for r in data['financial_metrics'] if 'issuer_review' in r}

    previous, incoming = cells(prior), cells(payload)
    if any(previous[key] != incoming[key] for key in previous.keys() & incoming.keys()):
        raise ValueError('conflicting same-time revision of quarterly review')


def validate_locations(payload, cells, stocks, observed):
    source, = payload['sources']
    documents = payload['documents']
    end = cells[0]['period_end']
    locations = {}
    for row in cells:
        index = row.get('source_record')
        if type(index) is not int or index < 1 or locations.setdefault(row['stock_id'], index) != index:
            raise ValueError('inconsistent quarterly source row')
    if len(set(locations.values())) != len(stocks):
        raise ValueError('duplicate quarterly source row')
    if (len(documents) != len(stocks) or
            any(len(d['stock_ids']) != 1 or d['period_end'] != end or d['source_id'] != source['source_id']
                for d in documents) or {d['stock_ids'][0] for d in documents} != stocks):
        raise ValueError('inconsistent quarterly document coverage')
    report_dates = {r.get('source_report_date') for r in documents + payload['financial_metrics']}
    if len(report_dates) != 1 or not iso_date(end) <= iso_date(report_dates.pop()) <= observed.astimezone(ZoneInfo('Asia/Taipei')).date():
        raise ValueError('inconsistent quarterly filing date')


def validate_cells(payload, receipt, observed):
    metadata = payload['metadata']
    source, = payload['sources']
    fields = MOPS[source['source_id']][-1]
    stocks = {r['stock_id'] for r in payload['stocks']}
    cells = [*payload['financial_metrics'], *metadata.get('missing_values', [])]
    identifiers = {(r['stock_id'], r['source_field']) for r in cells}
    if (len(identifiers) != len(cells) or identifiers != {(sid, field) for sid in stocks for field in fields}
            or len({r['period_end'] for r in cells}) != 1):
        raise ValueError('incomplete or conflicting quarterly source cells')
    validate_locations(payload, cells, stocks, observed)
    reviewed = metadata.get('reviewed_at')
    has_reviews = any('issuer_review' in r for r in payload['financial_metrics'])
    if has_reviews != bool(reviewed) or has_reviews != ('review_sha256' in metadata):
        raise ValueError('quarterly review metadata mismatch')
    if reviewed and (timestamp(reviewed) < observed or not re.fullmatch('[a-f0-9]{64}', metadata['review_sha256'])):
        raise ValueError('invalid quarterly review time or checksum')
    for metric in payload['financial_metrics']:
        row = financial_definition(metric)
        if (row['period_type'] != 'quarter' or row['period_end_basis'] != 'calendar_quarter_end'
                or row['period_end'] != period_end(row['source_year'], row['source_quarter']).isoformat()
                or row['raw_sha256'] != receipt['sha256'] or row['source_id'] != source['source_id']
                or fields.get(row['source_field']) != (row['metric'], row['measure'])
                or number(row['raw_value']) != row['value']):
            raise ValueError('quarterly source cell mismatch')
        expected = dict(unit='source_reported', currency=None, statement_scope=None, report_basis=None,
                        available_at=observed.isoformat())
        if 'issuer_review' in row:
            item = row['issuer_review']
            if any(item[key] != row[key] for key in ('stock_id', 'period_end', 'source_field')):
                raise ValueError('quarterly review identifies another cell')
            expected.update(reviewed_fields(source, row, item, timestamp(reviewed)))
        if any(row.get(key) != value for key, value in expected.items()):
            raise ValueError('quarterly review differs from source cell or declared definitions')


def validate_quarterly_replacement(metric):
    # A manual replacement does not carry a full reviewed CSV acquisition.
    if metric['source_id'] not in MOPS:
        return
    if {'raw_sha256', 'source_record', 'source_report_date', 'source_field'} & metric.keys():
        raise ValueError('quarterly replacement must cite the notice instead of a prior CSV location')
    row = financial_definition(metric)
    if ('issuer_review' in row or row.get('unit') != 'source_reported' or
            any(row.get(field) is not None for field in ('currency', 'statement_scope', 'report_basis'))):
        raise ValueError('quarterly correction cannot inherit issuer review or confirmed definitions')
    if 'raw_value' in row and number(row['raw_value']) != row['value']:
        raise ValueError('quarterly correction differs from its declared source value')
