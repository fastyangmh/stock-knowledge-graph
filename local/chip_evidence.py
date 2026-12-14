"""Check daily TPEx chip observations before admission and during replay."""

import base64
from contextlib import closing
import sqlite3

from .dates import timestamp

CATALOG_ID = 11856
SOURCE = f'tpex_institutional_{CATALOG_ID}'
VERSION = 'tpex-institutional-2'
PREFIX = 'tpex_institutional_'


def chip_snapshot(snapshot):
    """Recognize the TPEx 11856 adapter, including incomplete archived metadata."""
    if not isinstance(snapshot, dict):
        return False
    metadata = snapshot.get('metadata')
    if not isinstance(metadata, dict):
        metadata = {}
    return (metadata.get('adapter_version') == VERSION
            or any(isinstance(s, dict) and s.get('source_id') == SOURCE for s in snapshot.get('sources') or [])
            or any(isinstance(s, dict) and s.get('dataset_id') == SOURCE
                   for s in metadata.get('source_snapshots') or []))


def _registered_metric(row):
    from .institutional_import import METRICS
    key = row.get('metric', '')
    return key.startswith(PREFIX) and key[len(PREFIX):] in METRICS


def chip_receipt(payload):
    """Verify a complete private TPEx 11856 capture before using its receipt."""
    if not chip_snapshot(payload):
        notice = payload.get('source_revision', {}).get('key', {})
        metrics = [*payload.get('chip_metrics', []), *payload.get('financial_metrics', []), notice]
        documents = [*payload.get('documents', []), notice]
        if (any(row.get('source_id') == SOURCE for row in payload['stocks'])
                or any(_registered_metric(row) for row in metrics)
                or any(row.get('document_id', '').startswith(SOURCE + ':') for row in documents)):
            raise ValueError('chip observations require the registered source')
        return None
    if 'source_revision' in payload or payload['metadata'].get('adapter_version') != VERSION:
        raise ValueError('chip source requires a complete daily observation')
    from .institutional_import import project
    from .research_history import canonical, validate_symbols
    meta = payload['metadata']
    try:
        manifest = base64.b64decode(payload['acquisition_b64'], validate=True)
        body = base64.b64decode(payload['source_csv_b64'], validate=True)
        symbols = validate_symbols(s['ticker'] for s in payload['stocks'])
        expected = project(manifest, body, meta['trade_date'], symbols)
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError('invalid chip capture') from exc
    if canonical(expected) != canonical(payload):
        raise ValueError('chip projection differs from original CSV')
    receipt, = meta['source_snapshots']
    return (SOURCE, timestamp(meta['observed_at'])), receipt['sha256']


def chip_path(sha):
    return f'chips/{sha}.json'


def _audit_visible_nodes(graphs, payload, manifest):
    used = set()
    documents = {'doc:' + d['document_id']: d for d in payload['documents']}
    stocks = {'stock:' + s['stock_id']: s for s in payload['stocks']}
    for graph in graphs.values():
        for node in graph['nodes']:
            key = node['id']
            if node.get('source_id') != SOURCE and not key.startswith('doc:' + SOURCE + ':'):
                continue
            used.add(SOURCE)
            if key in stocks:
                row = stocks[key]
                expected = dict(type='stock', label=row['name'], ticker=row['ticker'])
            elif key in documents:
                row = documents[key]
                expected = dict(type=row['doc_type'], label=row['title'], description=row['content'][:240])
                for field in ('input_snapshot_sha256', 'registered_at', 'available_at', 'published_at', 'availability_basis'):
                    expected[field] = row[field]
            else:
                raise ValueError('chip graph node has no archived observation')
            for field in ('source_id', 'source_url', 'attribution', 'license_url'):
                expected[field] = row[field]
            if any(node.get(field) != value for field, value in expected.items()):
                raise ValueError('chip graph node differs from archived observation')

    fields = ('source_id', 'provider', 'url', 'license_type')
    expected_sources = [{key: row[key] for key in fields} for row in payload['sources'] if row['source_id'] in used]
    if [s for s in manifest.get('sources', []) if s['source_id'] == SOURCE] != expected_sources:
        raise ValueError('chip manifest differs from archived observation')


def audit_chip_facts(report, facts, captured, digests, graphs, manifest):
    """Replay only archived chip inputs using the same selection and cutoff rules."""
    from .research_facts import build_facts
    from .research_history import TABLE, canonical, replay, strict_json

    snapshots = [s for s in report['quality']['snapshots'] if chip_snapshot(s)]
    expected = {chip_path(s['sha256']) for s in snapshots}
    if expected != {path for path in captured if path.startswith('chips/')}:
        raise ValueError('chip file set mismatch')
    reported_chip_facts = [f for f in facts['facts'] if f['source_id'] == SOURCE or _registered_metric(f)]
    if not snapshots and not reported_chip_facts:
        return
    if canonical(snapshots) != canonical([s for s in facts['normalized_snapshots'] if chip_snapshot(s)]):
        raise ValueError('chip receipt types differ from report')
    selected = set()
    with closing(sqlite3.connect(':memory:')) as conn:
        conn.execute(TABLE)
        for snapshot in snapshots:
            sha = snapshot['sha256']
            path = chip_path(sha)
            if digests[path] != sha:
                raise ValueError('chip capture checksum mismatch')
            raw = captured[path]
            payload = strict_json(raw)
            if not chip_snapshot(payload) or canonical(payload) != raw:
                raise ValueError('unverified chip contribution')
            selected.update(s['stock_id'] for s in payload['stocks'] if s['stock_id'] in graphs)
            conn.execute('INSERT INTO research_snapshots VALUES(?,?,?,?)',
                         (sha, snapshot['observed_at'], snapshot['recorded_at'], raw.decode()))
        if not selected:
            raise ValueError('chip contribution has no selected stock')
        cutoff = report['known_at']
        payload, quality = replay(conn, selected, cutoff)
        if canonical(quality['snapshots']) != canonical(snapshots):
            raise ValueError('chip snapshot provenance mismatch')
        _audit_visible_nodes(graphs, payload, manifest)
        rebuilt = build_facts(payload, quality, selected, cutoff)['facts']
        if canonical(rebuilt) != canonical(reported_chip_facts):
            raise ValueError('chip facts differ from original observations')
