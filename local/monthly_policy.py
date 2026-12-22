"""Reviewed monthly revenue definitions shared by official import and ledger admission."""
import calendar
from pathlib import Path
import re
from urllib.parse import urlsplit

from .dates import iso_date, timestamp
from .financial_definitions import COMPANY_SOURCES, MONTHLY_SOURCES, MONTHLY_VERSION, financial_definition


def monthly_scale(metric):
    if metric == 'monthly_revenue':
        return 'TWD_thousands', 'TWD', 1000
    if metric in ('monthly_revenue_yoy_pct', 'monthly_revenue_mom_pct'):
        return 'percent', 'percent', 1
    raise ValueError('unsupported official monthly metric')


def validate_references(references, source_hash):
    if not isinstance(references, list) or not 1 <= len(references) <= 10:
        raise ValueError('financial evidence requires reference entries')
    for ref in references:
        if not isinstance(ref, dict) or any(not isinstance(ref.get(k), str) or not ref[k].strip()
                                            for k in ('path', 'sha256', 'url', 'locator')):
            raise ValueError('invalid financial evidence reference')
        relative = Path(ref['path'])
        if relative.is_absolute() or '..' in relative.parts or not relative.parts:
            raise ValueError('unsafe financial evidence path')
        url = urlsplit(ref['url'])
        if url.scheme != 'https' or not url.hostname or url.username is not None or url.password is not None:
            raise ValueError('financial evidence requires HTTPS URL and locator')
        if not re.fullmatch('[0-9a-f]{64}', ref['sha256']):
            raise ValueError('invalid financial evidence hash')
        if ref['sha256'] == source_hash:
            raise ValueError('financial evidence must be independent of the source CSV')


def _reviewed_monthly(row, version, digest, sources):
    evidence = row.get('normalization')
    if (version != MONTHLY_VERSION or row.get('normalization_version') != version
            or not isinstance(evidence, dict) or not isinstance(digest, str)
            or not re.fullmatch('[a-f0-9]{64}', digest) or evidence.get('evidence_manifest_sha256') != digest):
        raise ValueError('monthly normalization version requires matching evidence')
    checksum = sources.get(row['source_id'])
    if (not isinstance(checksum, str) or not re.fullmatch('[a-f0-9]{64}', checksum)
            or evidence.get('raw_snapshot_sha256') != checksum):
        raise ValueError('monthly normalization version differs from raw snapshot')

    validate_references(evidence.get('references'), checksum)
    raw_unit, unit, multiplier = monthly_scale(row['metric'])
    raw = row.get('raw_value')
    definition = financial_definition(row)
    if (row.get('currency') != 'TWD' or row['period_type'] != 'month'
            or definition['report_basis'] != 'single_period'
            or definition['statement_scope'] not in ('consolidated', 'separate')
            or row.get('raw_unit') != raw_unit
            or row.get('unit') != unit
            or type(evidence.get('multiplier')) is not int or evidence['multiplier'] != multiplier
            or type(raw) not in (int, float) or type(raw) is not type(row['value'])
            or (unit == 'TWD' and type(raw) is not int) or raw * multiplier != row['value']):
        raise ValueError('monthly normalization version differs from unit definition')
    return definition['statement_scope'], evidence['references']


def has_monthly_source(payload):
    return any(s['source_id'] in MONTHLY_SOURCES for s in payload.get('sources', []))


def _monthly_receipts(payload):
    metadata = payload['metadata']
    if not metadata.get('normalization_version') and 'source_snapshots' not in metadata:
        return {}  # Older direct adapter output does not include the retrieval manifest.
    receipts = metadata.get('source_snapshots', [])
    if not isinstance(receipts, list):
        raise ValueError('invalid monthly normalization version receipts')
    sources = {}
    for item in receipts:
        if (not isinstance(item, dict) or not isinstance(item.get('dataset_id'), str)
                or item['dataset_id'] in sources):
            raise ValueError('invalid monthly normalization version source list')
        sources[item['dataset_id']] = item.get('sha256')
    if 'source_revision' not in payload:
        if sources.keys() != {s['source_id'] for s in payload['sources']}:
            raise ValueError('monthly normalization version requires matching receipt sources')
        retrieved = {item['dataset_id']: timestamp(item.get('retrieved_at')) for item in receipts}
        if not retrieved or max(retrieved.values()) != timestamp(metadata['observed_at']):
            raise ValueError('monthly normalization version requires matching receipt time')
        for group in ('documents', 'financial_metrics'):
            for row in payload.get(group, []):
                sid = row['source_id']
                if sid not in MONTHLY_SOURCES:
                    continue
                if (retrieved.get(sid) != timestamp(row.get('available_at'))
                        or group == 'documents' and retrieved[sid] != timestamp(row['published_at'])):
                    raise ValueError('official monthly availability differs from receipt time')
    return sources


def _check_reviewed_documents(payload, decisions):
    """A reviewed decision must still point to the adapter's issuer and month."""
    documents = {doc['document_id']: doc for doc in payload.get('documents', [])}
    months = {}
    for (sid, stock, period), decision in decisions.items():
        if decision is None:
            continue
        identifier = f'{sid}:{stock[3:]}:{period[:7]}'
        doc = documents.get(identifier)
        if (not doc or doc['source_id'] != sid or doc['stock_ids'] != [stock]
                or doc.get('period_end') != period or doc.get('external_id') != identifier
                or months.setdefault(sid, period) != period):
            raise ValueError('reviewed monthly document differs from the issuer or period')


def validate_monthly_versions(payload):
    """Undecided monthly cells stay unversioned under a partial review."""
    metadata = payload['metadata']
    version = metadata.get('normalization_version')
    official = metadata.get('adapter_version') == 'official-csv-v1' or version == MONTHLY_VERSION
    if 'source_revision' not in payload:
        declared = {s['source_id'] for s in payload.get('sources', [])}
        for stock in payload['stocks']:
            sid = stock.get('source_id')
            if sid in COMPANY_SOURCES and sid not in declared:
                raise ValueError('undeclared company source in stock identity')
    for doc in payload.get('documents', []):
        sid = doc['source_id']
        prefix, separator, suffix = doc['document_id'].partition(':')
        if official or sid in COMPANY_SOURCES or sid in MONTHLY_SOURCES or prefix in MONTHLY_SOURCES:
            if sid not in MONTHLY_SOURCES or prefix != sid or not separator or not suffix:
                raise ValueError('official monthly document has an inconsistent source')
    for group in ('financial_metrics', 'chip_metrics'):
        for row in payload.get(group, []):
            if group == 'financial_metrics' and row['source_id'] in MONTHLY_SOURCES:
                continue
            if (official or row.get('normalization_version') == MONTHLY_VERSION
                    or row['source_id'] in MONTHLY_SOURCES or row['source_id'] in COMPANY_SOURCES):
                raise ValueError('official monthly metric has an inconsistent source')
    if not has_monthly_source(payload):
        if version == MONTHLY_VERSION:
            raise ValueError('official monthly normalization version requires a monthly source')
        return
    if version not in (None, MONTHLY_VERSION):
        raise ValueError('unsupported monthly normalization version')
    sources = _monthly_receipts(payload)
    decisions = {}
    for row in payload.get('financial_metrics', []):
        if row['source_id'] not in MONTHLY_SOURCES:
            continue
        end = iso_date(row['period_end'])
        if end.day != calendar.monthrange(end.year, end.month)[1]:
            raise ValueError('official monthly period must end on the last calendar day')
        if row.get('normalization_version') is not None:
            decision = _reviewed_monthly(row, version, metadata.get('unit_evidence_sha256'), sources)
        else:
            definition = financial_definition(row)
            _, unit, _ = monthly_scale(row['metric'])
            original = 'source_reported' if unit == 'TWD' else 'percent'
            if ('normalization' in row or row['period_type'] != 'month' or row.get('unit') != original
                    or any(definition[k] is not None for k in ('statement_scope', 'report_basis'))
                    or row.get('currency') is not None or row.get('raw_unit', original) != original
                    or row.get('raw_value', row['value']) != row['value']
                    or type(row.get('raw_value', row['value'])) is not type(row['value'])):
                raise ValueError('unreviewed monthly row contradicts normalization version')
            decision = None
        key = row['source_id'], row['stock_id'], row['period_end']
        if decisions.setdefault(key, decision) != decision:
            raise ValueError('monthly normalization version requires one decision per issuer and month')
    if version and 'source_revision' not in payload:
        if not any(decisions.values()):
            raise ValueError('monthly normalization version requires a reviewed decision')
        _check_reviewed_documents(payload, decisions)
