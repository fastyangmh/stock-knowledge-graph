"""Audit staged private runs and promote one pointer under the market and runs locks."""
import hashlib
import re
import sqlite3
import uuid
from contextlib import closing

from . import research
from .bundle_audit import (MANUAL_STAGE_PREFIX, MAX_BUNDLE_BYTES, audit_bundle, check_catalog_entries,
                           manual_pointer, pending_pointer)
from .collect_official import atomic_bytes
from .manual_sources import optional_json, read_json
from .portable_audit import check_history
from .research import guarded
from .research_history import canonical, utc_now


def check_saved_history(market, bundles):
    for name in ('ledger.db', 'prices.db'):
        if not guarded(market/name).is_file():
            raise FileNotFoundError('missing research database: ' + name)
    with closing(sqlite3.connect(guarded(market/'ledger.db').as_uri() + '?mode=ro', uri=True)) as conn:
        conn.execute('PRAGMA trusted_schema=OFF')
        for bundle in bundles:
            check_history(market, bundle, conn)


def stage_candidate(plan, market, job, through, report):
    candidate = guarded(job/'candidate')
    runs = guarded(market/'runs')
    pointer_path = guarded(runs/'latest.json')
    previous = read_json(job/'baseline.json')['pointer']
    if not guarded(candidate/'latest.json').exists():
        built = research.run(
            job/'input.json', plan['symbols'], history_db=guarded(market/'ledger.db'),
            expected_input_sha256=report['stages']['normalize']['input_sha256'], cache_root=runs,
            output_root=candidate, prices_db=guarded(market/'prices.db'), price_snapshots=market/'prices',
            trade_date=plan['trade_date'], price_market=plan['market'], alerts=True,
            analysis=plan.get('analysis', 'none'), revision=plan.get('revision'))
        atomic_bytes(guarded(job/'candidate-owner.json'), canonical({
            'job': job.name, 'run': built['run'],
            'report_sha256': research.file_digest(guarded(candidate/built['run']/'report.json'))}))
    current = optional_json(pointer_path)
    staged = any(runs.glob(MANUAL_STAGE_PREFIX + '*'))
    try:
        pointer = manual_pointer(candidate/'latest.json')
        pointer['previous_run'] = previous and previous['run']
        if read_json(job/'candidate-owner.json') != {'job': job.name, 'run': pointer['run'],
                                                     'report_sha256': pointer['report_sha256']}:
            raise ValueError('candidate does not belong to this job')
        final = guarded(runs/pointer['run'])
        bundle_root = runs if final.exists() else candidate
        pending = optional_json(pending_pointer(runs, pointer['run']))
        published = final.exists() and pending is None
        if published and (current == previous or (candidate/pointer['run']).exists()):
            raise ValueError('candidate points to a different published job')
        bundle = audit_bundle(bundle_root, pointer['run'], allow_pending=pending is not None)
        publication = optional_json(job/'publication.json')
        if publication and publication['original'] == pointer:
            allowed = {publication['after']} if final.exists() else {publication['before'], publication['after']}
            if bundle.report_sha256 not in allowed:
                raise ValueError('publication checksum mismatch')
            pointer['report_sha256'] = bundle.report_sha256
        if bundle.report_sha256 != pointer['report_sha256'] or pending is not None and pending != pointer:
            raise ValueError('candidate checksum mismatch')
    except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError):
        if not staged:
            candidate.rename(guarded(job/('rejected-candidate-'+uuid.uuid4().hex)))
        raise
    report['stages']['research'].update(status='success', run=pointer['run'])
    if through != 'research':
        report['stage'] = 'audit'
    if bundle.report['input_sha256'] != report['stages']['normalize']['input_sha256'] or bundle.alerts is None:
        raise ValueError('candidate input or alerts mismatch')
    prices = report['stages']['prices']
    observations = bundle.report['market_observations']
    if ({row['symbol'] for row in observations} != set(plan['symbols']) or
            any(row['raw_sha256'] != prices['raw_sha256'] or row['trade_date'] != plan['trade_date']
                or row['observed_at'] != prices['observed_at'] or row['source_id'] != prices['source']
                for row in observations)):
        raise ValueError('candidate price evidence differs from the verified job input')
    if published:
        # The original job can refresh its log even after a newer run won.
        if through != 'research':
            report['stages']['audit'].update(status='success', run=pointer['run'])
        return
    if current not in (previous, pointer):
        raise ValueError('another job advanced the last success pointer')
    if through == 'research':
        return
    check_saved_history(market, [bundle])
    existing = report.get('catalog', {})
    # The completion timestamps have a fixed width. Also reserve the link to
    # the previously published version, which is added only on first promotion.
    size = bundle.size_bytes
    if 'manual_previous_run' not in bundle.report:
        size += len(canonical({'manual_previous_run': pointer['previous_run']})) - 1
    if current != pointer and (existing.get('runs', 0) >= 50 or
                               existing.get('bytes', 0) + size > MAX_BUNDLE_BYTES):
        raise ValueError('new candidate would exceed the default research catalog budget')
    runs.mkdir(exist_ok=True, mode=0o700)
    report['stages']['audit'].update(status='success', run=pointer['run'])
    return pointer


def check_pending(runs, job, current):
    """Only the interrupted job may finish moving its candidate into the catalog."""
    if not runs.exists():
        return
    staged = optional_json(job/'candidate-owner.json')
    pending_run = None
    if staged and staged.get('job') == job.name and re.fullmatch('[a-f0-9]{32}', staged['run']):
        pending_run = staged['run']
    missing_pointer = False
    for path in runs.iterdir():
        if path.name.startswith(MANUAL_STAGE_PREFIX):
            if not pending_run or path != pending_pointer(runs, pending_run):
                raise ValueError('pending promotion must be resumed by its original job')
            pointer = manual_pointer(path, pending=True)
            if pointer.pop('previous_run') != (current and current['run']):
                raise ValueError('stale pending marker')
            original = manual_pointer(job/'candidate/latest.json')
            publication = read_json(job/'publication.json')
            if (pointer != {**original, 'report_sha256': publication['after']} or
                    pointer['run'] != pending_run):
                raise ValueError('pending pointer differs from the candidate')
        elif current is None and (path.name != pending_run or not pending_pointer(runs, path.name).exists()):
            missing_pointer = True
    if missing_pointer:
        raise ValueError('existing research catalog missing last success pointer')


def promote(job, pointer_path, candidate):
    run = candidate['run']
    pending = pending_pointer(pointer_path.parent, run)
    final = guarded(pointer_path.parent/run)
    source = guarded(job/'candidate'/run)
    # Until the marker itself becomes latest, catalog and event readers exclude this run.
    entries = sum(1 for _ in pointer_path.parent.iterdir())
    check_catalog_entries(entries + int(not pending.exists()) + int(not final.exists()))
    if pending.exists():
        if manual_pointer(pending, pending=True) != candidate:
            raise ValueError('pending pointer differs from the audited job')
        if final.exists():
            final.rename(source)
        pending.unlink()

    # A paused candidate has not been available to event readers. Stamp only
    # this unpublished report. The receipt covers either side of its rename.
    path = guarded(source/'report.json')
    report = read_json(path)
    if hashlib.sha256(canonical(report)).hexdigest() != candidate['report_sha256']:
        raise ValueError('candidate changed before promotion')
    original = manual_pointer(job/'candidate/latest.json')
    original['previous_run'] = candidate['previous_run']
    body = canonical({**report, 'completed_at': utc_now(), 'manual_previous_run': candidate['previous_run']})
    digest = hashlib.sha256(body).hexdigest()
    atomic_bytes(guarded(job/'publication.json'), canonical({
        'original': original, 'before': candidate['report_sha256'], 'after': digest}))
    staged = guarded(job/'publication-report.json')
    atomic_bytes(staged, body)
    staged.replace(path)
    audit_bundle(source.parent, run, expected_report_sha=digest)
    marker = guarded(job/'pending-pointer.json')
    atomic_bytes(marker, canonical({**candidate, 'report_sha256': digest}))
    marker.rename(pending)
    try:
        source.rename(final)
        pending.replace(pointer_path)
    except OSError:
        if final.exists() and not source.exists():
            final.rename(source)
        pending.unlink()
        raise
