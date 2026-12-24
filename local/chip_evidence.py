"""Check daily chip observations before admission and during replay."""

import base64

from .chip_import import project
from .dates import timestamp
from .institutional_import import REPORT as INSTITUTIONAL
from .margin_import import LISTED, REPORT as MARGIN

REPORTS = (INSTITUTIONAL, MARGIN, LISTED)
CATALOG_IDS = {spec.source_id: spec.catalog_id for spec in REPORTS}
CHIP_SOURCES = tuple(CATALOG_IDS)
METRICS = {spec.prefix + key for spec in REPORTS for key in spec.metrics}
DOCUMENT_PREFIXES = tuple(source + ':' for source in CHIP_SOURCES)
NODE_PREFIXES = tuple('doc:' + prefix for prefix in DOCUMENT_PREFIXES)


def chip_snapshot(snapshot):
    """Recognize the chip adapters, including incomplete archived metadata."""
    if not isinstance(snapshot, dict):
        return False
    metadata = snapshot.get('metadata')
    if not isinstance(metadata, dict):
        metadata = {}
    return (any(metadata.get('adapter_version') == spec.version for spec in REPORTS)
            or any(isinstance(s, dict) and s.get('source_id') in CHIP_SOURCES for s in snapshot.get('sources') or [])
            or any(isinstance(s, dict) and s.get('dataset_id') in CHIP_SOURCES
                   for s in metadata.get('source_snapshots') or []))


def chip_receipt(payload):
    """Verify a complete private daily capture before using its receipt."""
    if not chip_snapshot(payload):
        notice = payload.get('source_revision', {}).get('key', {})
        metrics = [*payload.get('chip_metrics', []), *payload.get('financial_metrics', []), notice]
        documents = [*payload.get('documents', []), notice]
        if (any(row.get('source_id') in CHIP_SOURCES for row in payload['stocks'])
                or any(row.get('metric') in METRICS for row in metrics)
                or any(row.get('document_id', '').startswith(DOCUMENT_PREFIXES) for row in documents)):
            raise ValueError('chip observations require the registered source')
        return None
    version = payload['metadata'].get('adapter_version')
    spec = next((report for report in REPORTS if report.version == version), None)
    if 'source_revision' in payload or spec is None:
        raise ValueError('chip source requires a complete daily observation')
    from .research_history import canonical, validate_symbols
    meta = payload['metadata']
    try:
        manifest = base64.b64decode(payload['acquisition_b64'], validate=True)
        body = base64.b64decode(payload['source_csv_b64'], validate=True)
        symbols = validate_symbols(s['ticker'] for s in payload['stocks'])
        expected = project(spec, manifest, body, meta['trade_date'], symbols, references=payload.get('date_references'))
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError('invalid chip capture') from exc
    if canonical(expected) != canonical(payload):
        raise ValueError('chip projection differs from original CSV')
    receipt, = meta['source_snapshots']
    # One undated acquisition must not be projected onto two trading dates,
    # even if non-overlapping reference files each look unambiguous in isolation.
    return (spec.source_id, timestamp(meta['observed_at'])), (receipt['sha256'], meta['trade_date'])


def missing_listed_cells(payload):
    """Track blanks for version selection without adding numeric observations."""
    meta = payload['metadata']
    if meta.get('adapter_version') != LISTED.version:
        return
    present = {(r['stock_id'], r['metric']) for r in payload['chip_metrics']}
    for stock in payload['stocks']:
        for key in LISTED.metrics:
            metric = LISTED.prefix + key
            if (stock['stock_id'], metric) not in present:
                yield dict(source_id=LISTED.source_id, stock_id=stock['stock_id'], metric=metric,
                           trade_date=meta['trade_date'], available_at=meta['observed_at'])
