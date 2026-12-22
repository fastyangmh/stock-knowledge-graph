"""Source identities of quarterly company classifications in daily MOPS files."""

import base64

from .dates import timestamp

MARKETS = {20756: 'twse', 20757: 'tpex'}
SOURCE_IDS = {dataset: f'{market}-industry-{dataset}' for dataset, market in MARKETS.items()}
INDUSTRIES = {key: dataset for dataset, key in SOURCE_IDS.items()}
INDUSTRY_SOURCES = tuple(INDUSTRIES)
VERSION = 'mops-industry-1'
BASIS = 'source_reported_industry'

LOCATION = ('raw_sha256', 'row_number', 'source_column')
CLASSIFICATION = LOCATION + ('relation_basis', 'industry', 'period_end')
DOCUMENT_PREFIXES = tuple(source + ':' for source in INDUSTRY_SOURCES)


def industry_snapshot(snapshot):
    meta = snapshot.get('metadata')
    if not isinstance(meta, dict):
        meta = {}
    return (meta.get('adapter_version') == VERSION
            or any(isinstance(s, dict) and s.get('source_id') in INDUSTRY_SOURCES for s in snapshot.get('sources') or [])
            or any(isinstance(s, dict) and s.get('dataset_id') in INDUSTRY_SOURCES
                   for s in meta.get('source_snapshots') or []))


def industry_receipt(payload):
    """Recreate the entire table, including rows outside the current selection."""
    if not industry_snapshot(payload):
        notice = payload.get('source_revision', {}).get('key', {})
        if (any(s.get('source_id') in INDUSTRY_SOURCES for s in payload['stocks'])
                or any(d.get('document_id', '').startswith(DOCUMENT_PREFIXES)
                       or d.get('relation_basis') == BASIS
                       for d in [*payload.get('documents', []), notice])):
            raise ValueError('industry classification requires a registered source')
        return None
    from .industry_import import project
    from .research_history import canonical
    try:
        source, = payload['sources']
        key = source['source_id']
        manifest = base64.b64decode(payload['acquisition_b64'], validate=True)
        body = base64.b64decode(payload['source_csv_b64'], validate=True)
        expected = project(manifest, body, INDUSTRIES[key])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError('invalid industry capture') from exc
    if canonical(expected) != canonical(payload):
        raise ValueError('industry projection differs from original CSV')
    meta = payload['metadata']
    receipt, = meta['source_snapshots']
    return (key, timestamp(meta['observed_at'])), receipt['sha256']
