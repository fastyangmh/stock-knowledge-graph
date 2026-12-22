"""Acquire or replay the two reviewed financial feeds and one market price feed."""
import hashlib
import json
import sqlite3
import time
import uuid
from collections import Counter
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo

from . import collect_official, market_prices, official_import, research
from .calendar_coverage import research_inputs
from .collect_official import atomic_bytes, download, save_failure
from .core import ROOT
from .dates import timestamp
from .market_graph import market_snapshot
from .http_evidence import ResponseBytes, body_metadata
from .official_adapter import csv_rows, dataset_profile, validate_selected_source
from .research import guarded
from .research_history import MAX_INPUT_BYTES, canonical, strict_json, strict_json_value, utc_now, validate_source_receipts, validate_symbols
from .source_registry import load_approved


def read_json(path):
    with guarded(path).open('rb') as stream:
        return strict_json(stream.read(MAX_INPUT_BYTES + 1))


def optional_json(path):
    return read_json(path) if guarded(path).exists() else None


def checked_bytes(path, expected, limit):
    with guarded(path).open('rb') as stream:
        body = stream.read(limit + 1)
    if len(body) > limit or hashlib.sha256(body).hexdigest() != expected:
        raise ValueError(f'input exceeds budget or checksum mismatch: {path}')
    return body


def registry_for(plan, job):
    registry = Path(plan.get('registry', ROOT/'local/official_datasets.json'))
    approved = load_approved(registry)
    expected = {plan['market'] + suffix for suffix in ('_companies', '_monthly_revenue')}
    if {s['dataset_id'] for s in approved} != expected:
        raise ValueError('financial registry must enable the two sources for the requested market')
    official = {s['dataset_id']: s for s in json.loads((ROOT/'local/official_datasets.json').read_bytes())}
    for source in approved:
        trusted = official[source['dataset_id']]
        for field in ('kind', 'format', 'resource_url', 'dataset_url', 'license_url', 'provider', 'attribution'):
            if trusted[field] != source[field]:
                raise ValueError('registry differs from approved dataset: ' + source['dataset_id'])
    pinned = guarded(job/'approved-registry.json')
    body = canonical(approved)
    baseline_path = guarded(job/'baseline.json')
    baseline = read_json(baseline_path)
    digest = hashlib.sha256(body).hexdigest()
    if 'registry_sha256' in baseline:
        if not pinned.exists() or baseline['registry_sha256'] != digest:
            raise ValueError('missing or changed approved registry')
    elif not pinned.exists():
        atomic_bytes(pinned, body)
    checked_bytes(pinned, digest, 4*1024**2)
    if 'registry_sha256' not in baseline:
        atomic_bytes(baseline_path, canonical({**baseline, 'registry_sha256': digest}))
    return pinned, approved


def verify_entry(plan, reviewed, entry, root, status):
    validate_source_receipts({'source_snapshots': [entry]})
    if timestamp(entry['retrieved_at']) > timestamp(utc_now()):
        raise ValueError('snapshot retrieval is in the future')
    relative = Path(entry['path'])
    if relative.is_absolute() or '..' in relative.parts or entry['resource_url'] != reviewed['resource_url']:
        raise ValueError('snapshot path or source differs from reviewed source')
    body = checked_bytes(root/relative, entry['sha256'], 15_000_000)
    if len(body) != entry['bytes']:
        raise ValueError('snapshot byte length mismatch')
    rows = csv_rows(body)
    symbols = validate_symbols(plan['symbols'])
    profile = dataset_profile(reviewed, rows, entry['retrieved_at'], symbols)
    detail = {'dataset_id': entry['dataset_id'], 'retrieved_at': entry['retrieved_at'], 'sha256': entry['sha256'],
              'retrieval_day': profile['retrieval_day'], 'report_dates': list(profile['report_dates']),
              'revenue_months': list(profile['revenue_months'])}
    if profile['retrieval_day'] != plan['as_of']:
        status.update(kind='stale', actual=detail)
        raise ValueError('snapshot retrieval day differs from requested as_of')
    if reviewed['kind'] == 'monthly_revenue' and plan.get('expected_revenue_month') and (
            detail['revenue_months'] != [plan['expected_revenue_month']]):
        status.update(kind='stale', actual=detail)
        raise ValueError('financial period differs from expected ' + plan['expected_revenue_month'])
    status['actual'] = detail
    validate_selected_source(reviewed, rows, entry['retrieved_at'], symbols, as_of=plan['as_of'])
    status.pop('actual')
    return detail


def collect_sources(plan, job, approved, status):
    snapshots = guarded(job/'official')
    datasets = []
    downloaded = False
    verified = guarded(job/'verified-sources.json')
    receipts = optional_json(verified) or {}
    complete = guarded(snapshots/'retrieval_manifest.json').exists()
    unexpected = receipts.keys() - {source['dataset_id'] for source in approved}
    if unexpected:
        status['unexpected_sources'] = sorted(unexpected)
        raise ValueError('unexpected entry in verified source index')
    # The first durable index already contains one successful source. A
    # missing index is possible between the first pin and the index rename.
    if verified.exists() and (not receipts or receipts.keys() != {
            row['dataset_id'] for row in approved[:len(receipts)]}):
        status['failed_source'] = approved[0]['dataset_id']
        raise ValueError('incomplete verified source index')
    for source in approved:
        ident = source['dataset_id']
        status['failed_source'] = ident
        dest = guarded(snapshots/ident)
        dest.mkdir(parents=True, exist_ok=True)
        manifest_path = guarded(dest/'retrieval_manifest.json')
        pin = guarded(dest/'verified-receipt.json')
        saved_pin = optional_json(pin)
        if (complete and ident not in receipts) or (ident in receipts and receipts[ident] != saved_pin):
            raise ValueError('verified receipt missing or changed: ' + ident)
        if saved_pin is None:
            registry = guarded(dest/'registry.json')
            atomic_bytes(registry, canonical([source]))
            if downloaded:
                time.sleep(1)
            today = timestamp(collect_official.now()).astimezone(ZoneInfo('Asia/Taipei')).date()
            if today.isoformat() != plan['as_of']:
                status.update(kind='stale', retrieval_day=today.isoformat())
                raise ValueError('start a new job for the current acquisition day')
            captured = download(registry, dest, expected_datasets=[source], acquisition_day=plan['as_of'])
            downloaded = True
        if saved_pin is not None:
            manifest = strict_json(checked_bytes(manifest_path, saved_pin['sha256'], 4*1024**2))
        else:
            with manifest_path.open('rb') as stream:
                receipt_bytes = stream.read(4*1024**2 + 1)
            if len(receipt_bytes) > 4*1024**2:
                raise ValueError('financial receipt exceeds budget')
            manifest = strict_json(receipt_bytes)
            if canonical(manifest['datasets']) != canonical(captured):
                raise ValueError('receipt differs from the downloaded source: ' + ident)
        [entry] = manifest['datasets']
        if entry['dataset_id'] != ident or entry['resource_url'] != source['resource_url']:
            raise ValueError('cached receipt does not match the requested source')
        status['sources'].append(verify_entry(plan, source, entry, dest, status))
        if saved_pin is None:
            saved_pin = {'sha256': hashlib.sha256(receipt_bytes).hexdigest()}
            atomic_bytes(pin, canonical(saved_pin))
        if ident not in receipts:
            receipts[ident] = saved_pin
            atomic_bytes(verified, canonical(receipts))
        datasets.append({**entry, 'path': str(Path(ident)/entry['path'])})
    status.pop('failed_source')
    status['kind'] = 'combined_receipt'
    combined = {'schema_version': '1.0', 'datasets': datasets}
    atomic_bytes(guarded(snapshots/'retrieval_manifest.json'), canonical(combined))
    status.pop('kind')
    return snapshots


def financial_sources(plan, job, status):
    registry, approved = registry_for(plan, job)
    status['registry_sha256'] = hashlib.sha256(canonical(approved)).hexdigest()
    expected = {s['dataset_id'] for s in approved}
    status['sources'] = []
    if plan.get('download_financial') is True:
        snapshots = collect_sources(plan, job, approved, status)
        return snapshots, registry
    snapshots = guarded(plan['financial_dir'])
    manifest = strict_json(checked_bytes(snapshots/'retrieval_manifest.json',
                                         plan['financial_manifest_sha256'], 4*1024**2))
    if manifest.get('schema_version') != '1.0':
        raise ValueError('unsupported financial receipt schema')
    counts = Counter(row['dataset_id'] for row in manifest['datasets'])
    if counts != Counter(expected):
        status.update(missing_sources=sorted(expected - counts.keys()),
                      unexpected_sources=sorted(counts.keys() - expected),
                      duplicate_sources=sorted(key for key, count in counts.items() if count > 1))
        raise ValueError('missing, duplicate or unexpected financial source')
    reviewed = {s['dataset_id']: s for s in approved}
    for source in manifest['datasets']:
        ident = source['dataset_id']
        status['failed_source'] = ident
        status['sources'].append(verify_entry(plan, reviewed[ident], source, snapshots, status))
    status.pop('failed_source')
    return snapshots, registry


def normalize(plan, snapshots, registry, job, acquisition):
    approved = strict_json_value(checked_bytes(registry, acquisition['registry_sha256'], 4*1024**2))
    verified_sources = acquisition['sources']
    output = guarded(job/'normalizing.json')
    args = ['--snapshot-dir', str(snapshots), '--registry', str(registry),
            '--symbols', *plan['symbols'], '--as-of', plan['as_of'], '--output', str(output)]
    if plan.get('unit_evidence'):
        checked_bytes(plan['unit_evidence'], plan['unit_evidence_sha256'], 4*1024**2)
        args += ['--unit-evidence', plan['unit_evidence']]
    digest = official_import.main(args)
    checked_bytes(registry, acquisition['registry_sha256'], 4*1024**2)
    body = checked_bytes(output, digest, MAX_INPUT_BYTES)
    payload = strict_json(body)
    attribution = {s['dataset_id']: (s['provider'], s['dataset_url']) for s in approved}
    if {s['source_id']: (s['provider'], s['url']) for s in payload['sources']} != attribution:
        raise ValueError('source attribution differs from reviewed registry')

    def receipt_keys(rows):
        return Counter((r['dataset_id'], r['sha256'], r['retrieved_at']) for r in rows)

    validate_source_receipts(payload['metadata'])
    actual = receipt_keys(payload['metadata']['source_snapshots'])
    expected = receipt_keys(verified_sources)
    if actual != expected:
        error = ValueError('normalized sources changed after verification')
        error.dataset_id = sorted({row[0] for row in (actual - expected) + (expected - actual)})[0]
        raise error
    if payload['metadata'].get('unit_evidence_sha256') != plan.get('unit_evidence_sha256'):
        raise ValueError('normalized sources or unit evidence changed after verification')
    saved = guarded(job/'input.json')
    if not saved.exists():
        atomic_bytes(saved, body)
    checked_bytes(saved, digest, MAX_INPUT_BYTES)
    return {'revenue_months': sorted({m['period_end'][:7] for m in payload['financial_metrics']}),
            'revenue_report_dates': sorted({d['source_report_date'] for d in payload['documents']}),
            'retrieval_day': plan['as_of'], 'input_sha256': digest}


def check_attachments(source, field, market):
    """Check declared paths before writing. Stage readers validate the index format."""
    # Both readers require relative paths, reject '..' and forbid symlinks.
    if field not in ('calendar', 'unit_evidence') or not market.is_relative_to(source.parent):
        return
    if not source.is_file():
        raise ValueError('missing or non-file index could overlap market output: ' + field)
    document = read_json(source)

    def rows(items):
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise ValueError('cannot resolve attachments in shared parent index: ' + field)
        return items

    if field == 'calendar':
        references = rows(document.get('entries'))
    else:
        references = (ref for item in rows(document.get('decisions')) for ref in rows(item.get('references')))
    for ref in references:
        path = ref.get('path')
        if not isinstance(path, str) or not path:
            raise ValueError('missing attachment path in shared parent index: ' + field)
        if (source.parent / path).resolve().is_relative_to(market):
            raise ValueError('keep attachments separate from market output: ' + field)


def closed_day_evidence(plan, calendar, market, bundles):
    date = plan['trade_date']
    witnesses = research_inputs(bundles, plan['market'], set(), date, date, timestamp(utc_now()))[3]
    if date in witnesses:
        calendar.update(market_status='conflict', reason='closed_with_saved_observation',
                        conflicting_observation=witnesses[date])
        return
    # A previous job may have stored prices but stopped before research.
    db = guarded(market/'prices.db')
    if db.exists():
        with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as conn:
            row = conn.execute('SELECT raw_sha256 FROM market_price_observations '
                               'WHERE market=? AND trade_date=? ORDER BY observed_at, symbol LIMIT 1',
                               (market_prices.FEEDS[plan['market']]['market'], date)).fetchone()
        if row:
            calendar.update(market_status='conflict', reason='closed_with_saved_observation', price_sha256=row[0])
            return
    if not plan.get('price_file'):
        return
    # A saved file explicitly supplied for a holiday can contradict the calendar.
    # Do not fetch quotes to check a holiday.
    raw = checked_bytes(plan['price_file'], plan['price_sha256'], market_prices.MAX_BYTES)
    try:
        market_prices.normalize(raw, plan['market'], plan['symbols'], plan['trade_date'], utc_now())
    except ValueError as exc:
        profile = getattr(exc, 'profile', {})
        dates = profile.get('date_distribution', {})
        if profile.get('profile_complete') and len(dates) == 1 and plan['trade_date'] not in dates:
            other = next(iter(dates))
            market_prices.normalize(raw, plan['market'], plan['symbols'], other, utc_now())
            calendar['other_price_date'] = other
            return
        raise
    calendar.update(market_status='conflict', reason='verified_quote_on_closed_day',
                    price_sha256=plan['price_sha256'])


def replay_prices(response, plan, market, observed, acquisition):
    # Later successes must not be affected by a retry, even if the old
    # job was interrupted between writing its receipt and committing SQLite.
    payload = market_prices.normalize(response, plan['market'], plan['symbols'], plan['trade_date'], observed)
    source = payload['source']
    relative = source['source_id'] + '/' + payload['raw_sha256'] + '.csv'
    snapshots = guarded(market/'prices')
    checked_bytes(snapshots/relative, payload['raw_sha256'], market_prices.MAX_BYTES)
    payload.update(acquisition=acquisition, snapshot_path=relative)
    receipt = market_prices.encode_json(payload)
    digest = hashlib.sha256(receipt).hexdigest()
    checked_bytes(snapshots/'receipts'/(digest+'.json'), digest, len(receipt))
    with market_snapshot(guarded(market/'prices.db')) as conn:
        for record in payload['records']:
            row = conn.execute('SELECT market, raw_sha256, record_json, source_json, acquisition '
                               'FROM market_price_observations WHERE source_id=? AND symbol=? '
                               'AND trade_date=? AND observed_at=?',
                               (source['source_id'], record['symbol'], plan['trade_date'], payload['observed_at'])).fetchone()
            expected = (source['market'], payload['raw_sha256'], market_prices.encode_json(record).decode(),
                        market_prices.encode_json(source).decode(), acquisition)
            if not row or tuple(row) != expected:
                raise ValueError('missing or changed price observation after another job advanced')
    payload['inserted_observations'] = 0
    return payload


def ingest_prices(plan, market, job, *, replay_only):
    source = market_prices.source_info(plan['market'])
    online = plan.get('download_prices') is True
    acquisition = 'https_download' if online else 'local_file_unverified'
    receipt = guarded(job/'price-observation.json')
    raw_path = guarded(job/'downloaded-price.csv' if online else plan['price_file'])
    proof = guarded(job/'price-proof.json')
    saved = optional_json(proof)
    if replay_only and saved is None:
        raise ValueError('another job advanced the last success pointer before price acquisition')
    if saved is None and receipt.exists():
        raise ValueError('missing price observation proof')
    if saved is not None:
        if not receipt.exists():
            atomic_bytes(receipt, canonical(saved))
        if research.file_digest(receipt) != hashlib.sha256(canonical(saved)).hexdigest():
            raise ValueError('price observation receipt changed')
    body = None
    try:
        if online and saved is None:
            body = market_prices.fetch(plan['market'])
            observed = utc_now()
            # Persist only a matching, complete target day as reusable evidence.
            market_prices.normalize(body, plan['market'], plan['symbols'], plan['trade_date'], observed)
            if raw_path.exists():
                # An interruption may have saved the CSV but not its observation time.
                raw_path.rename(guarded(job/('unpaired-price-'+uuid.uuid4().hex+'.csv')))
            atomic_bytes(raw_path, body)
        else:
            expected = saved['sha256'] if online else plan['price_sha256']
            body = checked_bytes(raw_path, expected, market_prices.MAX_BYTES)
            observed = saved['observed_at'] if saved else utc_now()
        if timestamp(observed) > timestamp(utc_now()):
            raise ValueError('price observation is in the future')
        if saved is None:
            saved = {'sha256': hashlib.sha256(body).hexdigest(), 'observed_at': observed,
                     'http': body_metadata(body, source['resource_url'])}
            atomic_bytes(proof, canonical(saved))
            atomic_bytes(receipt, canonical(saved))
        if hashlib.sha256(body).hexdigest() != saved['sha256']:
            raise ValueError('saved price observation checksum mismatch')
        response = ResponseBytes(body, saved['http'])
        if replay_only:
            payload = replay_prices(response, plan, market, observed, acquisition)
        else:
            payload = market_prices.ingest(response, plan['market'], plan['symbols'], plan['trade_date'],
                                           db=guarded(market/'prices.db'), output=guarded(market/'prices'),
                                           acquisition=acquisition, observed_at=observed)
    except Exception as exc:
        save_failure(guarded(job/'price-failures'), source, [], 'manual_prices', exc, body)
        raise
    return {'trade_date': payload['expected_date'], 'observed_at': payload['observed_at'],
            'acquisition': acquisition, 'raw_sha256': payload['raw_sha256'],
            'inserted': payload['inserted_observations']}
