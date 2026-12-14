"""Identities of source observations in existing quarterly normalized snapshots."""
import calendar
from collections import defaultdict
from datetime import date
import re
from zoneinfo import ZoneInfo

from .quarterly_sources import MOPS
from .financial_definitions import financial_definition
from .official_adapter import number
from .quarterly_review import cell_key, reviewed_fields
from .dates import iso_date, timestamp


def period_end(roc_year, quarter):
    if not re.fullmatch(r'[0-9]{3}', roc_year) or quarter not in ('1', '2', '3', '4'):
        raise ValueError('expected ROC year and quarter 1..4')
    year, month = int(roc_year) + 1911, int(quarter) * 3
    return date(year, month, calendar.monthrange(year, month)[1])


CASHFLOW_VERSION = 'issuer-cashflow-notes-v1'
CASHFLOW_PREFIX = 'issuer_cashflow_notes_'


def cashflow_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        return False
    metadata = snapshot.get('metadata')
    return (isinstance(metadata, dict) and metadata.get('adapter_version') == CASHFLOW_VERSION
            or any(isinstance(source, dict) and str(source.get('source_id')).startswith(CASHFLOW_PREFIX)
                   for source in snapshot.get('sources', [])))


def cashflow_input(payload):
    return cashflow_snapshot(payload) or any(
        row.get('normalization_version') == CASHFLOW_VERSION
        for group in ('financial_metrics', 'chip_metrics') for row in payload.get(group, []))


def quarterly_receipt(payload):
    """Return the identity and checksum of the evidence observed at one time."""
    if 'source_revision' in payload:
        return None
    metadata = payload['metadata']
    if cashflow_input(payload):
        from .cashflow_notes import note_receipt
        return note_receipt(payload)
    if metadata.get('adapter_version') == 'mops-quarterly-v1':
        receipt, observed = validate_acquisition(payload, payload['financial_metrics'], complete=True)
        validate_cells(payload, receipt, observed)
        return (receipt['dataset_id'], observed), receipt['sha256']
    if any(source['source_id'] in MOPS for source in payload.get('sources', [])):
        raise ValueError('quarterly source requires its adapter version')
    return None


def validate_acquisition(snapshot, rows, *, complete):
    metadata = snapshot['metadata']
    receipt, = metadata['source_snapshots']
    source, = snapshot['sources']
    sid = source['source_id']
    observed = timestamp(metadata['observed_at'])
    if (metadata.get('adapter_version') != 'mops-quarterly-v1' or sid not in MOPS
            or receipt['dataset_id'] != sid or timestamp(receipt['retrieved_at']) != observed
            or receipt.get('resource_url') != source['resource_url']
            or not re.fullmatch('[a-f0-9]{64}', receipt['sha256'])):
        raise ValueError('quarterly receipt differs from acquisition')
    MOPS[sid].validate_identity(source)
    # A subset can omit every reviewed cell while retaining the snapshot receipt.
    reviewed = metadata.get('reviewed_at')
    has_reviews = any('issuer_review' in row for row in rows)
    if (bool(reviewed) != ('review_sha256' in metadata)
            or (complete or has_reviews) and has_reviews != bool(reviewed)):
        raise ValueError('quarterly review metadata mismatch')
    if reviewed and (timestamp(reviewed) < observed or not re.fullmatch('[a-f0-9]{64}', metadata['review_sha256'])):
        raise ValueError('invalid quarterly review time or checksum')
    return receipt, observed


def missing_markers(metadata):
    markers = metadata.get('missing_values', [])
    if not isinstance(markers, list):
        raise ValueError('expected quarterly missing value list')
    for cell in markers:
        if (not isinstance(cell, dict) or not isinstance(cell.get('raw_value'), str)
                or cell['raw_value'].strip() not in ('', '-', '--', 'N/A')):
            raise ValueError('expected explicit missing quarterly source marker')
    return markers


def missing_cells(payload):
    """Read explicit source markers, including those written by the first v1 adapters."""
    metadata = payload['metadata']
    adapter = metadata.get('adapter_version')
    if 'source_revision' in payload:
        return
    if adapter == CASHFLOW_VERSION:
        document, = payload['documents']
        for cell in missing_markers(metadata):
            yield dict(source_id=document['source_id'], stock_id=document['stock_ids'][0],
                       period_end=document['period_end'], period_type='quarter',
                       metric=cell['metric'], available_at=metadata['observed_at'])
        return
    if adapter != 'mops-quarterly-v1':
        return
    source, = payload['sources']
    sid = source['source_id']
    for cell in missing_markers(metadata):
        metric, _ = MOPS[sid].fields[cell['source_field']]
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
        return {cell_key(r): r
                for r in data['financial_metrics'] if 'issuer_review' in r}

    previous, incoming = cells(prior), cells(payload)
    if any(previous[key] != incoming[key] for key in previous.keys() & incoming.keys()):
        raise ValueError('conflicting same-time revision of quarterly review')


def validate_locations(payload, cells, stocks, observed):
    source, = payload['sources']
    documents = payload['documents']
    end = cells[0]['period_end']
    if (len(documents) != len(stocks) or
            any(len(d['stock_ids']) != 1 or d['period_end'] != end or d['source_id'] != source['source_id']
                for d in documents) or {d['stock_ids'][0] for d in documents} != stocks):
        raise ValueError('inconsistent quarterly document coverage')
    validate_positions(cells, documents + payload['financial_metrics'], observed)


def validate_positions(cells, dated_rows, observed):
    end = cells[0]['period_end']
    day = iso_date(end)
    if (day.month % 3 or day.day != calendar.monthrange(day.year, day.month)[1]
            or day > observed.astimezone(ZoneInfo('Asia/Taipei')).date()):
        raise ValueError('invalid quarterly period end')
    locations = {}
    for row in cells:
        index = row.get('source_record')
        if (row['period_end'] != end or type(index) is not int or index < 1
                or locations.setdefault(row['stock_id'], index) != index):
            raise ValueError('inconsistent quarterly source row')
    if len(set(locations.values())) != len(locations) or len({cell_key(r) for r in cells}) != len(cells):
        raise ValueError('duplicate quarterly source row or cell')
    if not dated_rows:
        return
    reports = {r.get('source_report_date') for r in dated_rows}
    if len(reports) != 1 or not iso_date(end) <= iso_date(reports.pop()) <= observed.astimezone(ZoneInfo('Asia/Taipei')).date():
        raise ValueError('inconsistent quarterly filing date')


def validate_cells(payload, receipt, observed):
    metadata = payload['metadata']
    source, = payload['sources']
    spec = MOPS[source['source_id']]
    stocks = {r['stock_id'] for r in payload['stocks']}
    cells = [*payload['financial_metrics'], *missing_markers(metadata)]
    identifiers = {(r['stock_id'], r['source_field']) for r in cells}
    if (len(identifiers) != len(cells) or identifiers != {(sid, field) for sid in stocks for field in spec.fields}
            or len({r['period_end'] for r in cells}) != 1):
        raise ValueError('incomplete or conflicting quarterly source cells')
    validate_locations(payload, cells, stocks, observed)
    reviewed = metadata.get('reviewed_at')
    for metric in payload['financial_metrics']:
        validate_cell(metric, source, receipt, observed, reviewed)


def observation_rank(observed, available, row):
    reviewed = row.get('normalization_version') == 'mops-quarterly-v1' and 'issuer_review' in row
    return observed, available, reviewed


def audit_quarterly_facts(facts, snapshots, active_revisions):
    """Compare only visible cells. Selections and corrections may hide others."""
    grouped = defaultdict(list)
    for fact in facts:
        if fact['source_id'] in MOPS:
            if fact['kind'] != 'financial_metric':
                raise ValueError('invalid quarterly fact kind')
            grouped[fact['input_snapshot_sha256']].append(fact)
    receipts, latest, parents = {}, {}, {}
    for snapshot in snapshots:
        metadata = snapshot['metadata']
        rows = grouped.get(snapshot['sha256'], [])
        if 'revision_payload' in snapshot:
            if not rows:
                continue
            # audit_revisions checks the replacement in the other direction.
            notice = snapshot['revision_payload']['source_revision']
            if (snapshot['sha256'] not in active_revisions or len(rows) != 1
                    or notice['group'] != 'financial_metrics' or notice['action'] == 'withdraw'
                    or any(rows[0].get(k) != v for k, v in notice['key'].items())):
                raise ValueError('quarterly fact linked to a different revision')
        elif (rows or metadata.get('adapter_version') == 'mops-quarterly-v1'
              or any(source['source_id'] in MOPS for source in snapshot['sources'])):
            receipt, observed, markers = audit_visible_cells(rows, snapshot)
            sid = receipt['dataset_id']
            if receipts.setdefault((sid, observed), receipt['sha256']) != receipt['sha256']:
                raise ValueError('conflicting same-time revision of quarterly raw snapshot')
            # Every acquired row covers all mapped fields, including explicit missing cells.
            # An archived revision parent supplies even the cells hidden in this view.
            observations = snapshot.get('parent_payload', {}).get('financial_metrics', rows)
            if 'parent_payload' in snapshot:
                for cell in observations:
                    key = sid, cell_key(cell)
                    rank = observation_rank(observed, timestamp(cell['available_at']), cell)
                    if key not in parents or rank > parents[key][0]:
                        parents[key] = rank, financial_definition(cell)
            for cell in observations + markers:
                key = sid, cell['stock_id'], cell['period_end']
                if key not in latest or latest[key][0] < observed:
                    latest[key] = observed, set()
            for marker in markers:
                moment, missing = latest[sid, marker['stock_id'], marker['period_end']]
                if moment == observed:
                    missing.add(marker['source_field'])
    for fact in facts:
        if fact['source_id'] in MOPS and fact['input_snapshot_sha256'] not in active_revisions:
            observed, missing = latest[fact['source_id'], fact['stock_id'], fact['period_end']]
            if observed != timestamp(fact['observed_at']) or fact['source_field'] in missing:
                raise ValueError('quarterly fact superseded by a later observation or missing cell')
            parent = parents.get((fact['source_id'], cell_key(fact)))
            if parent:
                rank, original = parent
                available = timestamp(fact['source_available_at'])
                actual = observation_rank(observed, available, fact)
                row = dict(fact, available_at=fact['source_available_at'])
                if actual < rank or (actual == rank and any(row.get(k) != v for k, v in original.items())):
                    raise ValueError('quarterly fact conflicts with known parent observation')


def audit_visible_cells(rows, snapshot):
    metadata = snapshot['metadata']
    source, = snapshot['sources']
    receipt, observed = validate_acquisition(snapshot, rows, complete=False)
    if metadata.get('reviewed_at') and timestamp(metadata['reviewed_at']) > timestamp(snapshot['recorded_at']):
        raise ValueError('quarterly review postdates snapshot registration')
    markers = missing_markers(metadata)
    if rows or markers:
        validate_positions([*rows, *markers], rows, observed)
    for marker in markers:
        if marker['source_field'] not in MOPS[source['source_id']].fields:
            raise ValueError('invalid missing quarterly source field')
    parent = snapshot.get('parent_payload')
    if parent:
        quarterly_receipt(parent)
        cells = {cell_key(row): financial_definition(row) for row in parent['financial_metrics']}
    for fact in rows:
        row = dict(fact, available_at=fact['source_available_at'])
        validate_cell(row, source, receipt, observed, metadata.get('reviewed_at'))
        if parent:
            original = cells.get(cell_key(row))
            if original is None or any(row.get(k) != v for k, v in original.items()):
                raise ValueError('quarterly fact differs from archived parent cell')
    return receipt, observed, markers


def validate_cell(metric, source, receipt, observed, reviewed):
    spec = MOPS[source['source_id']]
    row = financial_definition(metric)
    if row.get('normalization_version') != 'mops-quarterly-v1':
        raise ValueError('quarterly normalization version differs from source adapter')
    if (not isinstance(row.get('raw_value'), str)
            or row['period_type'] != 'quarter' or row['period_end_basis'] != 'calendar_quarter_end'
            or row['period_end'] != period_end(row['source_year'], row['source_quarter']).isoformat()
            or row['raw_sha256'] != receipt['sha256'] or row['source_id'] != source['source_id']
            or spec.fields.get(row['source_field']) != (row['metric'], row['measure'])
            or number(row['raw_value']) != row['value']):
        raise ValueError('quarterly source cell mismatch')
    expected = spec.unreviewed_fields(observed)
    if 'issuer_review' in row:
        item = row['issuer_review']
        if cell_key(item) != cell_key(row):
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
    spec = MOPS[row['source_id']]
    end = iso_date(row['period_end'])
    period = dict(source_year=f'{end.year - 1911:03d}', source_quarter=str((end.month - 1) // 3 + 1),
                  period_end_basis='calendar_quarter_end')
    if any(row.get(key, value) != value for key, value in period.items()):
        raise ValueError('quarterly correction differs from its target period')
    if 'measure' in row and (row['metric'], row['measure']) not in spec.fields.values():
        raise ValueError('quarterly correction measure differs from source metric')
    if row.get('report_basis') != spec.unreviewed_report_basis:
        raise ValueError('quarterly correction must preserve the source period basis')
    if ('issuer_review' in row or row.get('unit') != 'source_reported' or
            any(row.get(field) is not None for field in ('currency', 'statement_scope'))):
        raise ValueError('quarterly correction cannot inherit issuer review or confirmed definitions')
    if 'raw_value' in row and (not isinstance(row['raw_value'], str) or number(row['raw_value']) != row['value']):
        raise ValueError('quarterly correction differs from its declared source value')
