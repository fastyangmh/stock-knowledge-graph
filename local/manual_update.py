"""Run a private, manually requested update for one market."""
import argparse
import hashlib
import re
import shutil
import sys
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

from . import research
from .bundle_audit import catalog
from .manual_candidate import check_pending, check_saved_history, promote, stage_candidate
from .manual_sources import (check_attachments, closed_day_evidence, financial_sources, ingest_prices,
                             normalize, optional_json, read_json)
from .calendar_archive import bounded_bytes
from .calendar_coverage import calendar_day, load_calendar
from .collect_official import atomic_bytes
from .dates import iso_date, timestamp
from .market_prices import FEEDS
from .research import guarded
from .research_history import canonical, utc_now, validate_symbols
from .safety import exclusive_lock

SOURCE_PATHS = ('calendar', 'registry', 'financial_dir', 'price_file', 'unit_evidence')
STAGES = ('preflight', 'calendar', 'acquire', 'normalize', 'prices', 'research', 'audit')


def preflight(plan, report):
    fields = {'market', 'symbols', 'trade_date', 'as_of', 'calendar', 'registry', 'financial_dir',
              'financial_manifest_sha256', 'price_file', 'price_sha256', 'download_financial', 'download_prices',
              'expected_revenue_month', 'unit_evidence', 'unit_evidence_sha256', 'min_free_bytes', 'analysis', 'revision'}
    if unknown := set(plan) - fields:
        raise ValueError('unrecognized plan fields: ' + ', '.join(sorted(unknown)))
    if not isinstance(plan['symbols'], list):
        raise ValueError('symbols must be a list')
    validate_symbols(plan['symbols'])
    if plan.get('analysis', 'none') not in ('none', 'lexical', 'semantic'):
        raise ValueError('unknown research analysis mode')
    if plan.get('analysis') == 'semantic' and not re.fullmatch('[a-f0-9]{40}', plan.get('revision', '')):
        raise ValueError('semantic research requires a pinned model revision')
    today = timestamp(utc_now()).astimezone(ZoneInfo('Asia/Taipei')).date()
    if iso_date(plan['trade_date']) > today or iso_date(plan['as_of']) > today:
        raise ValueError('future trade date or acquisition day')
    if 'expected_revenue_month' in plan:
        iso_date(plan['expected_revenue_month'] + '-01')
    for field in SOURCE_PATHS:
        if field in plan and not Path(plan[field]).is_absolute():
            raise ValueError('plan paths must be absolute: ' + field)
    for flag, path, digest in [('download_financial', 'financial_dir', 'financial_manifest_sha256'),
                                ('download_prices', 'price_file', 'price_sha256')]:
        if type(plan.get(flag, False)) is not bool or (plan.get(flag) and (path in plan or digest in plan)):
            raise ValueError('ambiguous or invalid acquisition mode: ' + flag)
    for path, digest in [('financial_dir', 'financial_manifest_sha256'), ('price_file', 'price_sha256'),
                         ('unit_evidence', 'unit_evidence_sha256')]:
        if (path in plan) != (digest in plan) or (digest in plan and not re.fullmatch('[0-9a-f]{64}', plan[digest])):
            raise ValueError('provide a path and SHA256 together: ' + path)
    minimum = plan.get('min_free_bytes', 0)
    if type(minimum) is not int or minimum < 0:
        raise ValueError('min_free_bytes must be a nonnegative integer')
    report['disk']['min_free_bytes'] = minimum
    if report['disk']['free'] < minimum:
        report['stages']['preflight']['kind'] = 'low_disk'
        raise ValueError('available disk space is below the requested minimum')


def update(plan, market, job, through, report, bundles):
    report['stage'] = 'preflight'
    preflight(plan, report)
    report['stages']['preflight']['status'] = 'success'
    if through == 'preflight':
        return
    report['stage'] = 'calendar'
    index = guarded(plan['calendar'])
    initial = index.stat()
    index_sha256 = hashlib.sha256(bounded_bytes(index, 4*1024**2)).hexdigest()
    entries, _ = load_calendar(index, timestamp(utc_now()), 256*1024**2)
    final = index.stat()
    if (initial.st_ino, initial.st_size, initial.st_mtime_ns, initial.st_ctime_ns) != (
            final.st_ino, final.st_size, final.st_mtime_ns, final.st_ctime_ns):
        raise ValueError('calendar changed during verification')
    day = calendar_day(entries, plan['market'], iso_date(plan['trade_date']))
    versions = [{k: row[k] for k in ('id', 'source_url', 'retrieved_at', 'saved_at', 'sha256')}
                for row in entries if row['id'] in day['evidence_ids']]
    report['calendar'] = {**day, 'index_sha256': index_sha256, 'versions': versions}
    pin = guarded(job/'calendar.json')
    if report['calendar']['market_status'] == 'closed':
        closed_day_evidence(plan, report['calendar'], market, bundles)
    if pin.exists() and read_json(pin) != report['calendar']:
        raise ValueError('calendar changed since this job started; use a new job ID')
    state = report['calendar']['market_status']
    if state not in ('open', 'closed'):
        report['stages']['calendar']['kind'] = state
        raise ValueError('market calendar status: ' + state)
    baseline = read_json(job/'baseline.json')
    calendar_body = canonical(report['calendar'])
    digest = hashlib.sha256(calendar_body).hexdigest()
    if 'calendar_sha256' in baseline:
        if not pin.exists() or baseline['calendar_sha256'] != digest:
            raise ValueError('missing or changed calendar proof')
    else:
        if not pin.exists():
            atomic_bytes(pin, calendar_body)
        atomic_bytes(guarded(job/'baseline.json'), canonical({**baseline, 'calendar_sha256': digest}))
    report['stages']['calendar']['status'] = 'success'
    if state == 'closed' or through == 'calendar':
        return
    report['stage'] = 'acquire'
    snapshots, registry = financial_sources(plan, job, report['stages']['acquire'])
    report['stages']['acquire']['status'] = 'success'
    if through == 'acquire':
        return
    report['stage'] = 'normalize'
    detail = normalize(plan, snapshots, registry, job, report['stages']['acquire'])
    report['stages']['normalize'].update(status='success', **detail)
    if through == 'normalize':
        return
    report['stage'] = 'prices'
    report['stages']['prices']['source'] = FEEDS[plan['market']]['source_id']
    advanced = baseline['pointer'] != optional_json(market/'runs/latest.json')
    prices = ingest_prices(plan, market, job, replay_only=advanced)
    report['stages']['prices'].update(status='success', **prices)
    if through == 'prices':
        return
    report['stage'] = 'research'
    return stage_candidate(plan, market, job, through, report)


def save_report(job, report):
    body = canonical(report)
    atomic_bytes(guarded(job/'attempts'/(report['attempt']+'.json')), body)
    atomic_bytes(guarded(job/'report.json'), body)


def bind_plan(job, plan, current):
    saved_plan = guarded(job/'plan.json')
    baseline = guarded(job/'baseline.json')
    body = canonical(plan)
    digest = hashlib.sha256(body).hexdigest()
    if not baseline.exists():
        if any(path.name not in ('attempts', 'report.json') for path in job.iterdir()):
            raise ValueError('existing job has no baseline')
        atomic_bytes(baseline, canonical({'pointer': current, 'plan_sha256': digest}))
    if read_json(baseline)['plan_sha256'] != digest:
        raise ValueError('retry requires the same plan; use a new job ID')
    if not saved_plan.exists():
        atomic_bytes(saved_plan, body)
    if canonical(read_json(saved_plan)) != body:
        raise ValueError('saved plan differs from job baseline')


def execute(plan, market, job, through):
    pointer_path = guarded(market/'runs/latest.json')
    previous_success = None
    report = {'market': plan['market'], 'trade_date': plan.get('trade_date'), 'job': job.name,
              'attempt': uuid.uuid4().hex, 'started_at': utc_now(), 'through': through,
              'stage': 'preflight', 'last_success': None,
              'stages': {s: {'status': 'skipped'} for s in STAGES}}
    current = None
    try:
        report['disk'] = shutil.disk_usage(job)._asdict()
        current = optional_json(pointer_path)
        bundles = {}
        if current is not None:
            summary, bundles = catalog(pointer_path.parent)
            if summary['counts']['invalid'] or not summary['latest_valid']:
                raise ValueError('invalid research catalog or last success pointer')
            previous_success = report['last_success'] = summary['latest']
            report['catalog'] = {'runs': summary['counts']['valid'], 'bytes': summary['validated_bytes']}
        check_pending(pointer_path.parent, job, current)
        if current is not None:
            check_saved_history(market, bundles.values())
        bind_plan(job, plan, current)
        candidate = update(plan, market, job, through, report, bundles.values())
        if not candidate or current == candidate:
            report.update(status='success', finished_at=utc_now())
            save_report(job, report)
            return 0
        # This log must be durable before promotion. An interrupted job never
        # reports an unpublished candidate as the last successful run.
        report.update(status='ready', verified_at=utc_now())
        save_report(job, report)
        with exclusive_lock(pointer_path):
            promote(job, pointer_path, candidate)
    except Exception as exc:
        report['last_success'] = previous_success
        detail = report['stages'][report['stage']]
        if getattr(exc, 'dataset_id', None):
            detail['failed_source'] = exc.dataset_id
        if hasattr(exc, 'profile'):
            detail['profile'] = exc.profile
            dates = exc.profile.get('date_distribution', {})
            if dates and set(dates) != {plan['trade_date']}:
                detail['kind'] = 'stale'
        detail.setdefault('kind', 'missing' if isinstance(exc, FileNotFoundError) else type(exc).__name__)
        detail.update(status='failed', reason=str(exc))
        report.update(status='failed', finished_at=utc_now())
        try:
            save_report(job, report)
        except (OSError, ValueError) as report_error:
            print('Unable to save update report:', report_error, file=sys.stderr)
        return 2
    report.update(status='success', last_success=candidate['run'], finished_at=utc_now())
    try:
        save_report(job, report)
    except (OSError, ValueError) as exc:
        # The commit point has passed. Keep the verified attempt and allow
        # the same job to refresh its status without moving the pointer.
        print('Pointer committed. Retry this job to refresh its status:', exc, file=sys.stderr)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--plan', required=True, type=Path)
    parser.add_argument('--job', required=True, help='Private job ID, reused only with the same plan')
    parser.add_argument('--through', choices=STAGES, default='audit')
    args = parser.parse_args(argv)
    plan = read_json(args.plan)
    if plan.get('market') not in FEEDS or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}', args.job):
        parser.error('invalid market or job ID')
    market = guarded(args.root/plan['market'])
    for parent in (market, *market.parents):
        if ((parent/'latest.json').exists() or (parent/'model-provenance.json').exists()
                or ((parent/'report.json').exists() and (parent/'graph.db').exists())
                or ((parent/'manifest.json').exists() and (parent/'payload').is_dir())):
            raise ValueError('keep manual output outside research catalogs, backups and model caches')
    job = guarded(market/'jobs'/args.job)
    if guarded(args.plan).is_relative_to(market) and guarded(args.plan) != job/'plan.json':
        raise ValueError('store input plan outside the market output directory')
    for field in SOURCE_PATHS:
        if isinstance(plan.get(field), str):
            source = Path(plan[field]).resolve()
            if source.is_relative_to(market) or (field == 'financial_dir' and market.is_relative_to(source)):
                raise ValueError('keep source inputs separate from market output: ' + field)
            check_attachments(source, field, market)
    job.mkdir(parents=True, exist_ok=True, mode=0o700)
    with exclusive_lock(market), exclusive_lock(guarded(market/'runs')):
        code = execute(plan, market, job, args.through)
    print(job/'report.json')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
