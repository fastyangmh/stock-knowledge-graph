"""Market-wide news is not evidence of a link to an individual stock."""
import base64
import hashlib
import re
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

from .dates import timestamp
from .fsc_news import fsc_articles, fsc_news_path
from .official_adapter import report_date
from .offline_receipt import csv_records, verified_capture

VERSION = 'official-news-index-2'
URL_TRIM = ''.join(map(chr, range(33)))


def twse_articles(body, received):
    rows = csv_records(body, 11546)
    if next(rows, None) != ['標題', '連結', '日期']:
        raise ValueError('unsupported 11546 news header')
    seen = set()
    received_date = received.astimezone(ZoneInfo('Asia/Taipei')).date()
    for index, row in enumerate(rows, 2):
        try:
            title, link, day = row
            if not title.strip() or '\x00' in title:
                raise ValueError('empty or invalid title')
            if not re.fullmatch(r'https://www\.twse\.com\.tw/zh/about/news/news/content\.html\?[0-9a-f]{32}', link):
                raise ValueError('unsupported article URL')
            if link in seen:
                raise ValueError('duplicate article identity')
            if not re.fullmatch('[0-9]{7}', day) or day.startswith('000'):
                raise ValueError('invalid publication date')
            published = report_date(day)
            if published > received_date:
                raise ValueError('invalid publication date')
        except ValueError as exc:
            raise ValueError(f'11546 row {index}: {exc}') from exc
        seen.add(link)
        yield dict(title=title, external_id=link, link=link,
                   published_date=published.isoformat(), row_number=index)
    if not seen:
        raise ValueError('empty 11546 index')


FEEDS = {
    11546: ('twse_news_11546', 'csv', twse_articles),
    6040: ('fsc_news_6040', 'xml', fsc_articles),
}
NEWS = {number: sid for number, (sid, _, _) in FEEDS.items()}
CATALOGS = {sid: number for number, sid in NEWS.items()}
NEWS_IDS = frozenset((*CATALOGS, *map(str, NEWS)))


def project(manifest, body, dataset):
    sid, fmt, parse = FEEDS[dataset]
    source, entry = verified_capture(sid, dataset, manifest, body, expected_format=fmt)
    received = timestamp(entry['received_at'])
    articles = list(parse(body, received))
    provenance = dict(source_id=sid, provider=source['provider'], url=source['dataset_url'],
                      license_type='OGDL-1.0', license_url=source['license_url'], attribution=source['attribution'],
                      usage=source['usage'], permitted_use=source['permitted_use'])
    receipt = dict(dataset_id=sid, sha256=entry['sha256'], bytes=entry['bytes'],
                   retrieved_at=received.isoformat(), resource_url=source['resource_url'])
    meta = dict(adapter_version=VERSION, observed_at=received.isoformat(), raw_row_count=len(articles),
                source_snapshots=[receipt], acquisition_sha256=hashlib.sha256(manifest).hexdigest())
    return dict(metadata=meta, sources=[provenance], articles=articles, stocks=[], documents=[],
                financial_metrics=[], chip_metrics=[], acquisition_b64=base64.b64encode(manifest).decode('ascii'),
                source_b64=base64.b64encode(body).decode('ascii'))


def news_url(value):
    """Identify the reviewed index, API and article endpoints in provenance fields only."""
    if not isinstance(value, str) or ('/' not in value and '\\' not in value):
        return False
    try:
        locator = value.strip().strip(URL_TRIM).replace('\\', '/')
        parts = urlsplit(re.sub(r'^(https?:)/+', r'\1//', locator, flags=re.I))
        host = unquote(parts.hostname or '').encode('idna').decode('ascii').lower().rstrip('.')
    except ValueError:
        return False
    # In a URL the previous segment may be empty, as in /dataset//../11546.
    segments = []
    for segment in parts.path.split('/')[1:]:
        value = unquote(segment)
        if value == '..':
            if segments:
                segments.pop()
        elif value != '.':
            segments.append(value)
    path = '/' + '/'.join(segments).strip('/')
    return ((host == 'data.gov.tw' and path in {f'/dataset/{number}' for number in NEWS})
            or (host == 'www.fsc.gov.tw' and fsc_news_path(path, parts.query))
            or (host == 'www.twse.com.tw' and path in {'/news/newsList', '/zh/about/news/news/content.html'})
            or (host == 'openapi.twse.com.tw' and path == '/v1/news/newsList'))


def _direct_reference(row):
    fields = ('url', 'source_url', 'resource_url', 'dataset_url', 'link', 'external_id',
              'source_id', 'dataset_id', 'source_reference', 'reference_url')
    for name in ('source_id', 'dataset_id'):
        value = row.get(name)
        if type(value) in (int, str) and str(value).strip() in NEWS_IDS:
            return True
    return any(news_url(row.get(field)) for field in fields)


def _references(row):
    # Inspect source fields and declared evidence, never titles or free text.
    for entry in (row, row.get('normalization'), row.get('unit_review'), row.get('issuer_review'), row.get('source')):
        if not isinstance(entry, dict):
            continue
        yield entry
        for field in ('universe_memberships', 'references', 'evidence'):
            entries = entry.get(field)
            if isinstance(entries, list):
                yield from (item for item in entries if isinstance(item, dict))


def news_reference(row, hashes=None):
    if not isinstance(row, dict):
        raise ValueError('invalid source for news audit')
    return any(_direct_reference(ref) or (hashes and not hashes.isdisjoint(_reference_hashes(ref)))
               for ref in _references(row))


def check_market_evidence(record, source, raw_sha256, news_hashes=frozenset()):
    if (raw_sha256 in news_hashes or news_reference(record, news_hashes)
            or news_reference(source, news_hashes)):
        raise ValueError('news cannot support a market observation')


def news_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError('invalid snapshot for news audit')
    meta = snapshot.get('metadata')
    if not isinstance(meta, dict):
        meta = {}
    receipts = meta.get('source_snapshots')
    return (meta.get('adapter_version') == VERSION
            or any(isinstance(s, dict) and news_reference(s) for s in snapshot.get('sources') or [])
            or (isinstance(receipts, list) and any(
                isinstance(s, dict) and news_reference(s) for s in receipts)))


def validate_news(payload):
    """Only a complete reconstruction of a reviewed capture may omit stocks."""
    if not news_snapshot(payload):
        notice = payload.get('source_revision')
        if ('articles' in payload or 'news_indexes' in payload
                or (isinstance(notice, dict) and news_reference(notice))
                or any(news_reference(row) for group in ('stocks', 'documents', 'financial_metrics', 'chip_metrics')
                       for row in payload.get(group, []))):
            raise ValueError('unverified news source')
        return False
    from .research_history import canonical
    try:
        source, = payload['sources']
        dataset = CATALOGS[source['source_id']]
        manifest = base64.b64decode(payload['acquisition_b64'], validate=True)
        body = base64.b64decode(payload['source_b64'], validate=True)
        expected = project(manifest, body, dataset)
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError('invalid news capture') from exc
    if canonical(expected) != canonical(payload):
        raise ValueError('news index differs from the archived source')
    return True


def _reference_hashes(ref):
    for field in ('sha256', 'input_snapshot_sha256', 'raw_sha256', 'raw_snapshot_sha256', 'evidence_manifest_sha256',
                  'review_sha256', 'note_sha256', 'unit_evidence_sha256', 'acquisition_sha256'):
        if isinstance(ref.get(field), str):
            yield ref[field]


def _original_hashes(snapshot):
    meta = snapshot['metadata']
    yield from _reference_hashes(meta)
    for group in ('stocks', 'sources', 'documents', 'financial_metrics', 'chip_metrics'):
        for row in snapshot.get(group, []):
            for ref in _references(row):
                yield from _reference_hashes(ref)
    receipts = meta.get('source_snapshots')
    if isinstance(receipts, list):
        for receipt in receipts:
            if isinstance(receipt, dict) and isinstance(receipt.get('sha256'), str):
                yield receipt['sha256']
    universe = meta.get('research_universe')
    if isinstance(universe, dict) and isinstance(universe.get('input_sha256'), dict):
        yield from (sha for sha in universe['input_sha256'].values() if isinstance(sha, str))


class NewsIndexes:
    """Track whole feed observations. Absence from a later list is not a withdrawal."""

    def __init__(self):
        self.latest = {}
        self.observations = {}
        self.originals = {}

    def check(self, snapshot, sha, observed):
        """Check across all symbols, independent of arrival order or projection."""
        is_news = news_snapshot(snapshot)
        for digest in _original_hashes(snapshot):
            if self.originals.setdefault(digest, is_news) != is_news:
                raise ValueError('news original cannot support company data')
        if is_news:
            if self.originals.setdefault(sha, True) is False:
                raise ValueError('news snapshot cannot support company data')
            sources = snapshot.get('sources')
            if not sources or len(sources) != 1 or sources[0].get('source_id') not in NEWS.values():
                raise ValueError('unverified news source')
            key = sources[0]['source_id'], timestamp(observed)
            if self.observations.setdefault(key, sha) != sha:
                raise ValueError('conflicting same-time news capture')
        return is_news

    def observe(self, snapshot, payload):
        sid = payload['sources'][0]['source_id']
        moment = timestamp(snapshot['observed_at'])
        if sid not in self.latest or moment > self.latest[sid][0]:
            receipt, = payload['metadata']['source_snapshots']
            index = dict(source_id=sid, snapshot_sha256=snapshot['sha256'],
                         raw_sha256=receipt['sha256'], articles=payload['articles'])
            self.latest[sid] = moment, index

    def news_hashes(self):
        return {sha for sha, is_news in self.originals.items() if is_news}

    def context(self):
        return {'news_indexes': [self.latest[key][1] for key in sorted(self.latest)]} if self.latest else {}


def archive_path(sha):
    return f'news/{sha}.json'


def news_paths(quality):
    return {archive_path(s['sha256']): s['sha256'] for s in quality['snapshots'] if news_snapshot(s)}


def check_notice_evidence(entries, hashes):
    for entry in entries:
        notice = entry["notice"]
        if (notice["evidence_sha256"] in hashes or notice["target_raw_sha256"] in hashes
                or notice["replacement_raw_sha256"] in hashes
                or news_reference(notice.get("replacement_unit_review", {}), hashes)):
            raise ValueError("news cannot support a market notice")


def exclude_news_references(graphs, manifest, facts, hashes):
    if facts:
        check_notice_evidence(facts.get("market_notices", []), hashes)
    evidence = (row for graph in graphs.values()
                for checks in graph.get('research_alerts', {}).get('categories', {}).values()
                for check in checks for row in check['evidence'])
    if (news_snapshot(manifest)
            or any(news_reference(n, hashes) for g in graphs.values() for n in g['nodes'])
            or any(news_reference(row, hashes) for row in evidence)
            or (facts and any(news_reference(f, hashes) for f in facts['facts']))):
        raise ValueError('news index cannot contribute graph nodes, alerts, sources or facts')


def audit_news(quality, facts, captured, digests, graphs, manifest):
    """Rebuild the displayed indexes from all captures visible at the report cutoff."""
    from .research_history import canonical, strict_json
    paths = {p for p in captured if p.startswith('news/')}
    snapshots = [s for s in quality.get('snapshots', []) if news_snapshot(s)]
    indexes = NewsIndexes()
    if not snapshots and not paths and 'news_indexes' not in quality:
        exclude_news_references(graphs, manifest, facts, indexes.news_hashes())
        return
    if not facts or not snapshots or paths != set(news_paths(quality)):
        raise ValueError('missing or unexpected archived news capture')
    if len(snapshots) == len(quality['snapshots']):
        raise ValueError('news index requires stock observations')
    if canonical(snapshots) != canonical([s for s in facts['normalized_snapshots'] if news_snapshot(s)]):
        raise ValueError('news snapshot provenance mismatch')
    for snapshot in quality['snapshots']:
        indexes.check(snapshot, snapshot['sha256'], snapshot['observed_at'])
    for saved in snapshots:
        sha = saved['sha256']
        path = archive_path(sha)
        raw = captured[path]
        if digests[path] != sha:
            raise ValueError('archived news checksum mismatch')
        payload = strict_json(raw)
        if not validate_news(payload) or canonical(payload) != raw:
            raise ValueError('unverified archived news capture')
        meta = payload['metadata']
        observed = timestamp(meta['observed_at']).isoformat(timespec='microseconds')
        expected = dict(sha256=sha, sources=payload['sources'], metadata=meta,
                        observed_at=observed, recorded_at=saved['recorded_at'])
        if canonical(saved) != canonical(expected):
            raise ValueError('news archive differs from reported source')
        indexes.observe(saved, payload)
    if canonical(indexes.context()) != canonical({'news_indexes': quality.get('news_indexes')}):
        raise ValueError('news index differs from archived observations')
    exclude_news_references(graphs, manifest, facts, indexes.news_hashes())
