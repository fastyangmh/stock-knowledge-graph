"""Refresh a private two-market company network. No scheduler or Git operations."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
import time

from . import collect_official, crawl_financial, source_registry
from .collect_official import atomic_bytes
from .network_schema import INCOME
from .announcement_evidence import MARKETS
from .dates import iso_date
from .research_history import strict_json_value
from .network_export import (DatasetError, TAIPEI, batch_file, company_feed, export, price_receipt,
                             read_prices, reading, saved_entry)
from .offline_receipt import MAX_RECEIPT, MAX_RESPONSE, read_private
from .market_prices import FEEDS
from .validate_release import validate_data_dir
from .safety import exclusive_lock, guarded_private_path


REPORTS = (*MARKETS, 20756, 20757, *INCOME['twse'], *INCOME['tpex'])


def write(path, record):
    atomic_bytes(path, (json.dumps(record, sort_keys=True) + '\n').encode())


def copy_prices(source, history, expected, as_of, report, previous=None):
    report['checking'] = expected.isoformat()
    target = history/expected.isoformat()
    hashes = report['receipts'][expected.isoformat()] = {}
    for market, feed in FEEDS.items():
        dataset = int(feed['dataset_id'])
        report['dataset'] = dataset
        write(history.parent/'status.json', report)
        folder = str(dataset)
        manifest, body, _ = price_receipt(source/folder, feed)
        # Each validated receipt already binds the response bytes by SHA-256.
        hashes[folder] = hashlib.sha256(manifest).hexdigest()
        if previous is not None and previous[expected.isoformat()][folder] != hashes[folder]:
            raise ValueError('previous price receipt changed')
        atomic_bytes(target/folder/'manifest.json', manifest)
        atomic_bytes(target/folder/f'{dataset}.response', body)
    report.pop('dataset')
    read_prices({'twse': target/'11549', 'tpex': target/'11371'}, as_of, expected=expected.isoformat())
    report.pop('checking')
    return target/'11549', target/'11371'


def completed_folder(source, dataset, report, trade=None):
    report['dataset'] = dataset
    folder = batch_file(source, dataset)
    saved_entry(folder.parent, dataset, trade)
    return folder


def fetch(source, datasets, trade=None):
    sources = {}
    for n in datasets:
        with reading(n):
            sources[n] = crawl_financial.reviewed_source(n)
    source.mkdir(mode=0o700, exist_ok=True)
    batch = Path(tempfile.mkdtemp(dir=source, prefix='capture-'))
    results = crawl_financial.download(sources, batch, trade)
    write(batch/'report.json', results)
    for item in results:
        if item['status'] != 'saved':
            raise DatasetError(item['id'], 'incomplete government capture')


def company_sources(source, market):
    registry = source/(market + '.json')
    entries = []
    for kind in ('companies', 'monthly_revenue'):
        name = market + '_' + kind
        with reading(name):
            entry = dict(company_feed(name), enabled=True)
            write(registry, [entry])
            if source_registry.load_approved(registry) != [entry]:
                raise ValueError('unreviewed company source')
            entries.append(entry)
    write(registry, entries)
    collect_official.download(registry, source/market, expected_datasets=entries)


def previous_run(root):
    pointer = guarded_private_path(root/'latest.json')
    if not pointer.exists():
        for run in root.glob('run-*'):
            saved = strict_json_value(read_private(run/'status.json', MAX_RECEIPT), max_bytes=MAX_RECEIPT)
            if not isinstance(saved, dict) or saved.get('status') not in ('running', 'failed'):
                raise ValueError('missing previous success pointer')
        return None, None, None
    record = read_private(pointer, MAX_RECEIPT)
    prior = json.loads(record)
    if (not isinstance(prior, dict) or prior.get('status') != 'success'
            or not re.fullmatch(r'run-[a-z0-9_]{8}', prior['run'])):
        raise ValueError('invalid latest report')
    path = root/prior['run']
    if read_private(path/'status.json', MAX_RECEIPT) != record:
        raise ValueError('unexpected latest report')
    raw = read_private(path/'preview/manifest.json', MAX_RESPONSE)
    if hashlib.sha256(raw).hexdigest() != prior['manifest_sha256']:
        raise ValueError('previous network changed')
    if not isinstance(prior['receipts'], dict):
        raise ValueError('missing receipt hashes')
    validate_data_dir(path/'preview')
    return path/'history', json.loads(raw)['network'], prior['receipts']


def refresh(root, args):
    run = Path(tempfile.mkdtemp(dir=root, prefix='run-'))
    report = dict(run=run.name, status='running', started_at=datetime.now(TAIPEI).isoformat())

    def stage(name):
        report['stage'] = name
        write(run/'status.json', report)

    try:
        stage('capacity')
        report['free_bytes'] = shutil.disk_usage(root).free
        if report['free_bytes'] < 1024 ** 3:
            raise OSError('less than 1 GiB free')
        stage('previous')
        seed, prior, receipts = previous_run(root)
        stage('history')
        if prior is None:
            if not args.seed:
                raise ValueError('missing seed')
            seed = guarded_private_path(args.seed)
        as_of = datetime.now(TAIPEI).date()
        trade = args.trade_date or as_of
        report.update(expected=trade.isoformat(), mode='fetch' if args.fetch else 'replay')
        days = sorted(iso_date(f.name) for f in seed.iterdir())
        if prior is not None:
            if prior['days'] != [d.isoformat() for d in days]:
                raise ValueError('history does not match the last network')
            if days[-1] == trade:
                days.pop()
        if len(days) < 4 or days[-1] >= trade or trade > as_of:
            raise ValueError('need four earlier trading days')
        days = days[-19:]
        report['receipts'] = {}
        history = [copy_prices(seed/d.isoformat(), run/'history', d, as_of, report, receipts) for d in days]
        stage('announcement-history')
        captures = [guarded_private_path(path) for path in args.announcement_history]
        report['announcement_history'] = [str(path) for path in captures]
        stage('sources')
        source = run/'sources' if args.fetch else guarded_private_path(args.replay)
        report['sources'] = str(source)
        if args.fetch:
            stage('fetch-prices')
            fetch(source, [11549, 11371], trade)
        stage('prices')
        current, = {completed_folder(source, n, report, trade).parent for n in (11549, 11371)}
        copy_prices(current, run/'history', trade, as_of, report)
        if args.fetch:
            stage('fetch-reports')
            time.sleep(1)
            fetch(source, REPORTS)
            for market in ('twse', 'tpex'):
                stage('fetch-' + market)
                time.sleep(1)
                company_sources(source, market)
        stage('network')
        for dataset in REPORTS:
            if dataset not in MARKETS:
                completed_folder(source, dataset, report)
        report.pop('dataset')
        output = run/'preview'
        export(source, history, output, price_capture=run/'history'/trade.isoformat(),
               announcement_history=captures, require_report=True)
        raw = (output/'manifest.json').read_bytes()
        graph = json.loads(raw)['network']
        if graph['days'] != [d.isoformat() for d in days + [trade]]:
            raise ValueError('inconsistent network dates')
        if args.fetch and graph['as_of'] != as_of.isoformat():
            raise ValueError('capture crossed Taipei midnight')
        if prior and any(graph[k] < prior[k] for k in ('as_of', 'quarter', 'month')):
            raise ValueError('report period regressed')
        report.update(stage='complete', status='success', trade_date=trade.isoformat(),
                      as_of=graph['as_of'], month=graph['month'], quarter=graph['quarter'],
                      days=graph['days'], manifest_sha256=hashlib.sha256(raw).hexdigest())
        write(run/'status.json', report)
        write(root/'latest.json', report)
    except Exception as error:  # The CLI reports the failing stage, never raw input or credentials.
        if isinstance(error, DatasetError):
            report['dataset'] = error.dataset
            if error.checking:
                report['checking'] = error.checking.isoformat()
        report.update(status='failed', error=type(error).__name__)
        write(run/'status.json', report)
        print(run/'status.json', report['stage'], report['error'])
        return 2
    print(output/'manifest.json')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--seed', type=Path)
    parser.add_argument('--trade-date', type=iso_date)
    parser.add_argument('--announcement-history', action='append', type=Path, default=[])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--fetch', action='store_true')
    mode.add_argument('--replay', type=Path)
    args = parser.parse_args(argv)
    root = guarded_private_path(args.root)
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    with exclusive_lock(root):
        return refresh(root, args)


if __name__ == '__main__':
    raise SystemExit(main())
