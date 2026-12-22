"""Import a hash-bound, private transcription of reviewed issuer cash-flow statements."""
import hashlib
import re
from typing import NamedTuple

from .dates import analysis_cutoff, timestamp
from .official_adapter import number
from .research_history import canonical, strict_json
from .financial_definitions import financial_definition
from .quarterly_observations import CASHFLOW_PREFIX, CASHFLOW_VERSION, cashflow_snapshot

NOTE_LIMIT = 32 * 1024

METRICS = ('operating_cash_flow', 'investing_cash_flow', 'financing_cash_flow',
           'opening_cash_equivalents', 'closing_cash_equivalents', 'net_change_cash_equivalents')


BALANCE_DATE_FIELDS = {'opening_cash_equivalents': 'period_start', 'closing_cash_equivalents': 'period_end'}


class Filing(NamedTuple):
    issuer: str
    market: str
    primary_url: str
    reference_url: str
    approval_date: str
    cross_check: str


# Use the primary for scope. The 2026 English summary omits that label.
# Add a filing only after checking its period, scope, units, editions and usage terms.
Q3_2025 = ('https://www.sas-globalwafers.com/wp-content/uploads/2025/11/'
           'GlobalWafers_2025Q3-consolidated-financial-statement_')
Q3_2026 = 'https://www.sas-globalwafers.com/wp-content/uploads/2026/05/GlobalWafers_2026Q3-'
RIGHTS_URL = 'https://www.sas-globalwafers.com/en/investor/financial-information_en/'
FILINGS = {
    ('6488', '2026-09-30'): Filing('環球晶圓股份有限公司', 'TPEx', Q3_2026+'consolidated-financial-statement_CN.pdf',
                                   Q3_2026+'concise-financial-statement_EN.pdf',
                                   '2026-11-03', 'same_issuer_concise'),
    ('6488', '2025-09-30'): Filing('環球晶圓股份有限公司', 'TPEx', Q3_2025+'CN.pdf', Q3_2025+'EN.pdf',
                                   '2025-11-04', 'same_issuer_translation'),
}


def note_source_id(symbol, end):
    return f'{CASHFLOW_PREFIX}{symbol}_{end}'


def report_basis(metric):
    return 'point_in_time' if metric in BALANCE_DATE_FIELDS else 'cumulative'


def note_period(end):
    return dict(period_start=end[:4] + '-01-01', period_end=end, unit='TWD_thousands',
                statement_scope='consolidated')


def matches_note_period(row):
    """Check the supported filing and reporting definition, without verifying provenance."""
    end = row['period_end']
    symbol = row['stock_id'].removeprefix('TW:')
    return ((symbol, end) in FILINGS and row['source_id'] == note_source_id(symbol, end)
            and row['period_type'] == 'quarter'
            and all(row[key] == value for key, value in note_period(end).items()))


def amount(raw):
    if not isinstance(raw, str) or not 0 < len(raw) <= 32:
        raise ValueError('expected reported amount or missing marker')
    text = raw.strip()
    if re.fullmatch(r'\([0-9][0-9,]*\)', text):
        text = '-' + text[1:-1]
    if text not in ('--', '-', 'N/A') and not re.fullmatch(r'[+-]?[0-9][0-9,]*', text):
        raise ValueError('unexpected cash-flow integer or missing marker')
    value = number(text)
    if value is not None and (type(value) is not int or abs(value) >= 2 ** 53):
        raise ValueError('expected exact integer thousands of TWD')
    return value


def validate_editions(editions, period, filing, observed):
    if not isinstance(editions, list) or len(editions) != 2:
        raise ValueError('expected primary and translation notes')
    context = dict(period, report_basis='cumulative')
    concise = filing.cross_check == 'same_issuer_concise'
    reference_context = dict(context, statement_scope='not_stated') if concise else context
    for edition, url, expected in zip(editions, (filing.primary_url, filing.reference_url),
                                      (context, reference_context), strict=True):
        if (not isinstance(edition, dict) or set(edition) != {'url', 'context', 'cells', 'view_sha256', 'retrieved_at'}
                or edition['url'] != url or edition['context'] != expected
                or not isinstance(edition['view_sha256'], str)
                or not re.fullmatch('[a-f0-9]{64}', edition['view_sha256'])
                or not isinstance(edition['cells'], dict) or set(edition['cells']) != set(METRICS)):
            raise ValueError('unexpected edition or cash-flow fields')
        try:
            received = analysis_cutoff(edition['retrieved_at'])
        except ValueError as exc:
            raise ValueError('invalid cash-flow acquisition time') from exc
        if not timestamp(filing.approval_date + 'T00:00:00+08:00') <= received <= observed:
            raise ValueError('cash-flow acquisition outside filing and review dates')
        for metric, cell in edition['cells'].items():
            if (not isinstance(cell, dict) or set(cell) != {'locator', 'raw_value'}
                    or not isinstance(cell['locator'], str) or not cell['locator'].strip()
                    or len(cell['locator']) > 256):
                raise ValueError(f'{metric}: expected a cell value and report locator')

    if editions[0]['view_sha256'] == editions[1]['view_sha256']:
        raise ValueError('expected distinct cash-flow editions')


def normalize(body, checksum):
    if len(body) > NOTE_LIMIT or hashlib.sha256(body).hexdigest() != checksum:
        raise ValueError('cash-flow note checksum mismatch')
    try:
        notes = strict_json(body)
    except RecursionError as exc:
        raise ValueError('cash-flow note exceeds JSON nesting limit') from exc
    header = {'schema_version', 'symbol', 'period_end', 'observed_at', 'editions'}
    if set(notes) != header or notes['schema_version'] != CASHFLOW_VERSION:
        raise ValueError('unexpected cash-flow note schema')
    symbol, end = notes['symbol'], notes['period_end']
    if not isinstance(symbol, str) or not isinstance(end, str):
        raise ValueError('invalid issuer or reporting period')
    filing = FILINGS.get((symbol, end))
    if filing is None:
        raise ValueError('unreviewed issuer or reporting period')
    observed = analysis_cutoff(notes['observed_at'])
    time = observed.isoformat()
    stock = 'TW:' + symbol
    sid = note_source_id(symbol, end)
    source = dict(provider=filing.issuer, source_id=sid, market=filing.market, sector='general', statement='cashflow',
                  url=filing.primary_url, reference_url=filing.reference_url, license_url=RIGHTS_URL,
                  license_type='issuer_reserved_rights_private_viewing_notes',
                  attribution=filing.issuer, evidence_type='manual_transcription',
                  cross_check=filing.cross_check,
                  official_bytes_archived=False)
    rows = []
    missing = []
    editions = notes['editions']
    period = note_period(end)
    validate_editions(editions, period, filing, observed)
    for metric in METRICS:
        primary, check = [edition['cells'][metric] for edition in editions]
        value = amount(primary['raw_value'])
        if value != amount(check['raw_value']):
            raise ValueError(f'{metric}: cash-flow transcriptions disagree')
        evidence = dict(metric=metric, raw_value=primary['raw_value'], locator=primary['locator'],
                        reference_value=check['raw_value'], reference_locator=check['locator'])
        if value is None:
            missing.append(evidence)
            continue
        instant = period[BALANCE_DATE_FIELDS[metric]] if metric in BALANCE_DATE_FIELDS else None
        rows.append(dict(**evidence, value=value, note_sha256=checksum, source_id=sid, stock_id=stock,
                         currency='TWD', normalization_version=CASHFLOW_VERSION, **period,
                         period_type='quarter', report_basis=report_basis(metric),
                         instant_date=instant, available_at=time))

    by_metric = {r['metric']: r['value'] for r in rows}
    if all(key in by_metric for key in (*BALANCE_DATE_FIELDS, 'net_change_cash_equivalents')):
        if (by_metric['opening_cash_equivalents'] + by_metric['net_change_cash_equivalents']
                != by_metric['closing_cash_equivalents']):
            raise ValueError('cash-flow balances do not reconcile')

    title = f'{filing.issuer} {end} 合併現金流量表核對筆記'
    document = dict(document_id=sid, external_id=sid, source_id=sid, source_url=filing.primary_url,
                    license_url=RIGHTS_URL, attribution=filing.issuer, title=title, content=title,
                    doc_type='financial', stock_ids=[stock], period_end=end, published_at=time,
                    available_at=time, availability_basis='observed_at_manual_review',
                    board_approval_date=filing.approval_date)
    return dict(stocks=[dict(stock_id=stock, ticker=symbol, market='TW', name=filing.issuer)],
                documents=[document], sources=[source], chip_metrics=[], financial_metrics=rows,
                metadata=dict(adapter_version=CASHFLOW_VERSION, observed_at=time, missing_values=missing,
                              note_sha256=checksum, evidence_type='manual_transcription',
                              note_text=body.decode('utf-8'),
                              research_selection=dict(mode='explicit_symbols_not_index_membership', stock_ids=[stock])))


def from_evidence(metadata):
    text = metadata.get('note_text')
    if not isinstance(text, str) or len(text) > NOTE_LIMIT:
        raise ValueError('missing or oversized cash-flow note')
    return normalize(text.encode('utf-8'), metadata.get('note_sha256'))


def note_receipt(payload):
    expected = from_evidence(payload['metadata'])
    if canonical(payload) != canonical(expected):
        raise ValueError('cash-flow snapshot differs from note')
    document, = expected['documents']
    return (document['source_id'], analysis_cutoff(document['available_at'])), expected['metadata']['note_sha256']


def audit_cashflow(snapshots, facts):
    """Each note replaces one entire filing, including its missing cells."""
    latest = {}
    seen = set()
    for snapshot in snapshots:
        if not cashflow_snapshot(snapshot):
            continue
        payload = from_evidence(snapshot['metadata'])
        if (hashlib.sha256(canonical(payload)).hexdigest() != snapshot['sha256']
                or canonical(snapshot['metadata']) != canonical(payload['metadata'])
                or canonical(snapshot['sources']) != canonical(payload['sources'])):
            raise ValueError('cash-flow evidence differs from snapshot')
        sid = payload['sources'][0]['source_id']
        observed = analysis_cutoff(snapshot['observed_at'])
        if (sid, observed) in seen:
            raise ValueError('conflicting same-time cash-flow notes')
        seen.add((sid, observed))
        if sid not in latest or observed > latest[sid][0]:
            latest[sid] = observed, snapshot['sha256'], payload
    expected = {}
    for _, checksum, payload in latest.values():
        for row in payload['financial_metrics']:
            expected[checksum, row['metric']] = dict(financial_definition(row), source=payload['sources'][0])
    derived = {'id', 'kind', 'input_snapshot_sha256', 'registered_at', 'recorded_at',
               'recorded_at_status', 'source_available_at', 'observed_at'}
    for fact in facts:
        if not (fact['source_id'].startswith(CASHFLOW_PREFIX) or fact.get('normalization_version') == CASHFLOW_VERSION):
            continue
        if fact['kind'] != 'financial_metric':
            raise ValueError('unexpected cash-flow fact type')
        key = fact.get('input_snapshot_sha256'), fact['metric']
        row = {k: v for k, v in fact.items() if k not in derived}
        row['available_at'] = fact['source_available_at']
        if canonical(expected.pop(key, None)) != canonical(row):
            raise ValueError('cash-flow fact differs from note')
    if expected:
        raise ValueError('missing cash-flow facts')
