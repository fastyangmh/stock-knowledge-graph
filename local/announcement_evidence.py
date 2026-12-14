"""Identity and raw evidence shared by daily MOPS announcement readers."""
import base64
from datetime import datetime, timezone

from .dates import timestamp

MARKETS = {18415: 'twse', 18418: 'tpex'}
ANNOUNCEMENTS = {f'{market}-mops-{dataset}': dataset for dataset, market in MARKETS.items()}
ANNOUNCEMENT_SOURCES = tuple(ANNOUNCEMENTS)
PREFIXES = tuple(f'{market}:{dataset}:' for dataset, market in MARKETS.items())
VERSION = 'mops-announcement-2'


def announcement_receipt(payload, conn):
    """Only admit projections reproducible from the saved CSV and private review."""
    meta = payload['metadata']
    sources = [s['source_id'] for s in payload.get('sources', []) if s['source_id'] in ANNOUNCEMENTS]
    if not sources:
        notice = payload.get('source_revision', {}).get('key', {})
        if (meta.get('adapter_version') == VERSION
                or any(s.get('source_id') in ANNOUNCEMENT_SOURCES for s in payload['stocks'])
                or any(s.get('dataset_id') in ANNOUNCEMENT_SOURCES for s in meta.get('source_snapshots', []))
                or any(d.get('document_id', '').startswith(PREFIXES) for d in [*payload.get('documents', []), notice])):
            raise ValueError('announcement requires a registered source')
        return None
    if len(sources) != 1 or meta.get('adapter_version') != VERSION:
        raise ValueError('announcement requires a reviewed daily capture')
    from .announcement_import import project
    from .research_history import canonical, strict_json
    source, = sources
    try:
        manifest = base64.b64decode(payload['acquisition_b64'], validate=True)
        body = base64.b64decode(payload['source_csv_b64'], validate=True)
        review = base64.b64decode(payload['review_b64'], validate=True) if 'review_b64' in payload else None
        parent = None
        if 'source_revision' in payload:
            target = payload['source_revision']['target_snapshot_sha256']
            row = conn.execute("SELECT payload_json FROM research_snapshots WHERE sha256=?", (target,)).fetchone()
            if not row or not review:
                raise ValueError('missing reviewed announcement parent')
            parent = strict_json(row[0].encode())
        expected = project(manifest, body, ANNOUNCEMENTS[source], meta['selected_record'], review, parent)
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError('invalid announcement capture') from exc
    if canonical(payload) != canonical(expected):
        raise ValueError('announcement differs from original capture or reviewed links')
    receipt, = meta['source_snapshots']
    return (source, timestamp(meta['observed_at'])), receipt['sha256']


def notice_identity(payload):
    """Discard only acquisition timing and its derived fields on verified notices."""
    from .research_history import canonical, strict_json_value
    manifest = base64.b64decode(payload['acquisition_b64'], validate=True)
    capture, = strict_json_value(manifest)
    del capture['started_at'], capture['received_at']
    meta = dict(payload['metadata'])
    del meta['acquisition_sha256'], meta['observed_at']
    receipt, = meta['source_snapshots']
    meta['source_snapshots'] = [dict(receipt, retrieved_at=None)]
    docs = [dict(doc, available_at=None) for doc in payload['documents']]
    return canonical(dict(payload, acquisition_b64=capture, metadata=meta, documents=docs))


def announcement_records(payload):
    metadata = payload.get('metadata')
    if not isinstance(metadata, dict) or metadata.get('adapter_version') != VERSION:
        return {}
    return {r['document_id']: r for r in metadata['records']}


def document_rank(locator, observed, available, registered):
    """Prefer the first registration of reviewed links, then the first plain posting."""
    if locator is None:
        return observed, available
    return 'reviewed_links' in locator, datetime.min.replace(tzinfo=timezone.utc) - registered


class AnnouncementObservations:
    """One source identity and at most one explicit stock scope per posting."""

    def __init__(self):
        self.digests = {}
        self.scopes = {}
        self.chain_roots = {}

    def _scope(self, did, stock_ids):
        links = frozenset(stock_ids)
        if self.scopes.setdefault(did, links) != links:
            raise ValueError('conflicting announcement posting or reviewed links')

    def check(self, payload):
        locators = announcement_records(payload)
        if not locators:
            return
        for did, locator in locators.items():
            digest = locator['posting_sha256']
            if self.digests.setdefault(did, digest) != digest:
                raise ValueError('conflicting announcement posting')
        if 'source_revision' in payload:
            posting_id, = locators
            links = [s['stock_id'] for s in payload['stocks']]
            target = payload['source_revision']['key']['document_id']
            for did in (posting_id, target):
                if self.chain_roots.setdefault(did, target) != target:
                    raise ValueError('conflicting announcement revision chain')
                self._scope(did, links)
            return
        for doc in payload['documents']:
            did = doc['document_id']
            if 'reviewed_links' in locators[did]:
                self._scope(did, doc['stock_ids'])
