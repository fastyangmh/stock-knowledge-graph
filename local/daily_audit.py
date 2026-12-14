"""Rebuild private daily observations from immutable captures, never executing archived SQL."""
from contextlib import closing
import sqlite3

from .announcement_evidence import ANNOUNCEMENT_SOURCES, PREFIXES, VERSION
from .chip_evidence import CHIP_SOURCES, METRICS, NODE_PREFIXES, chip_snapshot
from .news_index import news_snapshot
from .industry_evidence import (BASIS as INDUSTRY_BASIS, CLASSIFICATION, DOCUMENT_PREFIXES as INDUSTRY_PREFIXES,
                                INDUSTRY_SOURCES, LOCATION, industry_snapshot)

DAILY_SOURCES = CHIP_SOURCES + ANNOUNCEMENT_SOURCES + INDUSTRY_SOURCES
DOCUMENT_PREFIXES = NODE_PREFIXES + tuple('doc:' + prefix for prefix in PREFIXES + INDUSTRY_PREFIXES)
DAILY_DIRS = ('chips/', 'announcements/', 'industry/')


def daily_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        return False
    metadata = snapshot.get('metadata')
    return (chip_snapshot(snapshot) or industry_snapshot(snapshot)
            or (isinstance(metadata, dict) and metadata.get('adapter_version') == VERSION)
            or any(isinstance(s, dict) and s.get('source_id') in ANNOUNCEMENT_SOURCES
                   for s in snapshot.get('sources') or []))


def daily_node(node):
    return (node.get('source_id') in DAILY_SOURCES or node['id'].startswith(DOCUMENT_PREFIXES)
            or node.get('relation_basis') == INDUSTRY_BASIS)


def capture_paths(quality):
    """Use the existing notice and parent archives when present."""
    parents = set(quality.get('revision_parent_evidence', {}).get('snapshots', []))
    paths = {}
    for snapshot in quality['snapshots']:
        if not daily_snapshot(snapshot):
            continue
        sha = snapshot['sha256']
        if 'revision_path' in snapshot:
            paths[sha] = snapshot['revision_path']
        elif sha in parents:
            paths[sha] = f'revision_parents/{sha}.json'
        elif industry_snapshot(snapshot):
            paths[sha] = f'industry/{sha}.json'
        else:
            folder = 'chips' if chip_snapshot(snapshot) else 'announcements'
            paths[sha] = f'{folder}/{sha}.json'
    return paths


def _audit_document_links(graph, documents):
    # Only owned documents expand to every linked stock. A similar document
    # may appear solely as a neighbour without bringing its other edges.
    visible = {node['id'] for node in graph['nodes']}
    expected = {('stock:' + sid, did) for did in visible if did in documents
                and graph['stock_id'] in documents[did]['stock_ids']
                for sid in documents[did]['stock_ids'] if 'stock:' + sid in visible}
    for edge in graph['edges']:
        src, dst = edge['source'], edge['target']
        if not ((src in documents and dst.startswith('stock:'))
                or (dst in documents and src.startswith('stock:'))
                or (edge['relation'] == 'contains' and (src in documents or dst in documents))):
            continue
        if ((src, dst) not in expected or edge['relation'] != 'contains' or edge['method'] != 'explicit'
                or edge.get('evidence_ids') != [documents[dst]['document_id']]):
            raise ValueError('invalid daily chip, announcement or industry link')
        expected.remove((src, dst))
    if expected:
        raise ValueError('missing daily chip, announcement or industry link')


def _audit_visible_nodes(graphs, payload, manifest, *, daily_only, daily_digests):
    used = set()
    documents = {'doc:' + d['document_id']: d for d in payload['documents']}
    stocks = {'stock:' + s['stock_id']: s for s in payload['stocks']}
    for entry in manifest['stocks']:
        graph = graphs[entry['stock_id']]
        primary = next((n for n in graph['nodes'] if n['id'] == 'stock:' + graph['stock_id']), None)
        if (not primary or primary['type'] != 'stock' or entry.get('ticker') != primary.get('ticker')
                or entry.get('label') != f"{primary.get('ticker')} {primary['label']}"):
            raise ValueError('daily manifest differs from primary stock')
        _audit_document_links(graph, documents)
        for node in graph['nodes']:
            key = node['id']
            # A pure daily ledger supplies every stock and document. Market
            # observations arrive separately. Mixed ledgers can have a master.
            if not daily_node(node) and node.get('input_snapshot_sha256') not in daily_digests:
                if not daily_only or (key.startswith('market:') and node['type'] == 'market_price'):
                    continue
            used.add(node.get('source_id'))
            if key in stocks:
                row = stocks[key]
                expected = dict(type='stock', label=row['name'], ticker=row['ticker'],
                                industry=row.get('industry'), relation_basis=None)
                if row['source_id'] in ANNOUNCEMENT_SOURCES + INDUSTRY_SOURCES:
                    expected.update({field: row[field] for field in LOCATION})
            elif key in documents:
                row = documents[key]
                expected = dict(type=row['doc_type'], label=row['title'], description=row['content'][:240])
                expected.update({field: row.get(field) for field in CLASSIFICATION})
                for field in ('input_snapshot_sha256', 'registered_at', 'available_at', 'published_at',
                              'availability_basis', 'source_report_date'):
                    expected[field] = row.get(field)
            else:
                raise ValueError('daily chip, announcement or industry graph node has no archived observation')
            for field in ('source_id', 'source_url', 'attribution', 'license_url'):
                expected[field] = row.get(field)
            if any(type(node.get(field)) is not type(value) or node.get(field) != value
                   for field, value in expected.items()):
                raise ValueError('daily chip, announcement or industry graph node differs from archived observation')

    fields = ('source_id', 'provider', 'url', 'license_type')
    expected_sources = [{key: row[key] for key in fields} for row in payload['sources'] if row['source_id'] in used]
    if [s for s in manifest.get('sources', []) if s['source_id'] in DAILY_SOURCES] != expected_sources:
        raise ValueError('daily chip, announcement or industry manifest differs from archived observation')


def audit_daily(report, facts, captured, digests, graphs, manifest):
    """Replay only archived daily inputs using the same selection and cutoff rules."""
    from .research_facts import build_facts
    from .research_history import TABLE, canonical, replay, strict_json

    snapshots = [s for s in report['quality']['snapshots'] if daily_snapshot(s)]
    paths = capture_paths(report['quality'])
    expected = {p for p in paths.values() if p.startswith(DAILY_DIRS)}
    if expected != {p for p in captured if p.startswith(DAILY_DIRS)}:
        raise ValueError('daily chip, announcement or industry file set mismatch')
    reported_facts = [f for f in facts['facts'] if f['source_id'] in DAILY_SOURCES or f.get('metric') in METRICS]
    if not snapshots and not reported_facts:
        return
    if canonical(snapshots) != canonical([s for s in facts['normalized_snapshots'] if daily_snapshot(s)]):
        raise ValueError('daily chip, announcement or industry receipt types differ from report')
    selected = set()
    with closing(sqlite3.connect(':memory:')) as conn:
        conn.execute(TABLE)
        conn.execute('PRAGMA user_version=1')
        for snapshot in snapshots:
            sha = snapshot['sha256']
            path = paths[sha]
            if digests[path] != sha:
                raise ValueError('daily chip, announcement or industry capture checksum mismatch')
            raw = captured[path]
            payload = strict_json(raw)
            if not daily_snapshot(payload) or canonical(payload) != raw:
                raise ValueError('unverified daily chip, announcement or industry contribution')
            selected.update(s['stock_id'] for s in payload['stocks'] if s['stock_id'] in graphs)
            conn.execute('INSERT INTO research_snapshots VALUES(?,?,?,?)',
                         (sha, snapshot['observed_at'], snapshot['recorded_at'], raw.decode()))
        if not selected:
            raise ValueError('daily chip, announcement or industry contribution has no selected stock')
        cutoff = report['known_at']
        payload, quality = replay(conn, selected, cutoff)
        for item in quality['snapshots']:
            if item.pop('revision_payload', None) is not None:
                item['revision_path'] = 'revisions/' + item['sha256'] + '.json'
        if canonical(quality['snapshots']) != canonical(snapshots):
            raise ValueError('daily chip, announcement or industry snapshot provenance mismatch')
        _audit_visible_nodes(graphs, payload, manifest,
                             daily_only=all(daily_snapshot(s) or news_snapshot(s)
                                            for s in report['quality']['snapshots']),
                             daily_digests=set(paths))
        rebuilt = build_facts(payload, quality, selected, cutoff)['facts']
        if canonical(rebuilt) != canonical(reported_facts):
            raise ValueError('chip facts differ from original observations')
