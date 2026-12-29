"""Offline checks of the daily refresh CLI and its persisted results."""
import json
from unittest.mock import patch


def test_short_bootstrap_fails_before_network_and_keeps_a_report(tmp_path):
    from local.network_refresh import main

    history = tmp_path / 'seed'
    history.mkdir()
    root = tmp_path / 'private'
    with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('unexpected download')):
        assert main(['--root', str(root), '--seed', str(history), '--fetch']) == 2
    report, = root.glob('run-*/status.json')
    assert json.loads(report.read_bytes())['stage'] == 'history'
    assert not (root / 'latest.json').exists()


def prices(root, day, *, missing=False):
    import hashlib
    from local.market_prices import FEEDS
    from local.tests.test_market_prices import fixture

    raw_date = f'10901{day:02d}'
    folder = root / f'2020-01-{day:02d}'
    for market, feed in FEEDS.items():
        number = feed['dataset_id']
        target = folder / number
        target.mkdir(parents=True)
        row = [raw_date, '1000', '甲', '9', '10', '9', '10', '1', '10', '1']
        if market == 'tpex':
            row = [raw_date, '2000', '乙', '10', '10', '10', '10', '1', '10', '1']
        if missing and market == 'tpex':
            row[3:] = ['----'] * 4 + ['0'] * 3
        body = fixture(market, [row])
        (target / f'{number}.response').write_bytes(body)
        when = '2020-02-01T10:30:00Z'
        item = dict(id=int(number), catalog=feed['dataset_url'], url=feed['resource_url'],
                    started_at=when, received_at=when, status='200', exit=0, error='',
                    mime='text/csv', bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
        (target / 'manifest.json').write_text(json.dumps([item]))
    return folder


def populate(seed):
    for day in (2, 3, 6, 7):
        prices(seed, day)


def test_replay_checks_both_markets_and_fails_closed_without_today(tmp_path):
    from local.network_refresh import main

    seed, root = tmp_path/'seed', tmp_path/'private'
    populate(seed)
    with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('unexpected network')):
        assert main(['--root', str(root), '--seed', str(seed), '--trade-date', '2020-02-01',
                     '--replay', str(tmp_path/'missing')]) == 2
    report, = root.glob('run-*/status.json')
    assert json.loads(report.read_bytes())['stage'] == 'prices'
    assert not (root/'latest.json').exists()


def test_matching_trade_date_does_not_promote_incomplete_network(tmp_path):
    from local.network_refresh import main

    root, seed, source = tmp_path/'workspace', tmp_path/'seed', tmp_path/'source'
    populate(seed)
    prices(source, 8).rename(source/'capture-example')
    (source/'capture-example/report.json').write_text(json.dumps(
        [dict(id=n, status='saved', trade_date='2020-01-08') for n in (11549, 11371)]))
    with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('unexpected network')):
        assert main(['--root', str(root), '--seed', str(seed), '--trade-date', '2020-01-08',
                     '--replay', str(source)]) == 2
    report, = root.glob('run-*/status.json')
    assert json.loads(report.read_bytes())['stage'] == 'network'
    assert not (root/'latest.json').exists()

def test_fetch_stops_on_forbidden_request(tmp_path):
    from urllib.error import HTTPError
    from local.network_refresh import main

    seed, root = tmp_path/'seed', tmp_path/'private'
    populate(seed)
    with patch('urllib.request.OpenerDirector.open', side_effect=HTTPError('test', 403, 'blocked', {}, None)):
        assert main(['--root', str(root), '--seed', str(seed), '--fetch']) == 2
    report, = root.glob('run-*/status.json')
    record = json.loads(report.read_bytes())
    assert record['stage'] == 'fetch-prices'
    assert record['sources'] == str(report.parent/'sources')
    batch, = (report.parent/'sources').glob('capture-*/report.json')
    assert json.loads(batch.read_bytes())[0]['id'] == record['dataset'] == 11549
    assert not (root/'latest.json').exists()


def test_unknown_latest_marker_is_never_overwritten(tmp_path):
    from local.network_refresh import main

    pointer = tmp_path/'latest.json'
    pointer.write_text('{"run": "../elsewhere"}')
    assert main(['--root', str(tmp_path), '--replay', str(tmp_path/'missing')]) == 2
    assert pointer.read_text() == '{"run": "../elsewhere"}'
    report, = tmp_path.glob('run-*/status.json')
    assert json.loads(report.read_bytes())['stage'] == 'previous'


def test_no_space_is_reported_without_touching_sources(tmp_path):
    from types import SimpleNamespace
    from local.network_refresh import main

    with patch('shutil.disk_usage', return_value=SimpleNamespace(free=0)):
        assert main(['--root', str(tmp_path), '--fetch']) == 2
    report, = tmp_path.glob('run-*/status.json')
    assert json.loads(report.read_bytes())['stage'] == 'capacity'


def test_repeated_day_uses_four_prior_days_and_rejects_rollback(tmp_path):
    import hashlib
    import shutil
    from local.core import ROOT
    from local.network_refresh import main
    from local.public_network import build_network

    old = tmp_path/'run-abcdefgh'
    prior = old/'history'
    samples = {prices(prior, day).name: {} for day in (2, 3, 6, 7, 8)}
    shutil.copytree(ROOT/'data', old/'preview')
    manifest = old/'preview/manifest.json'
    value = json.loads(manifest.read_bytes())
    value['daily_analysis']['trade_date'] = '2020-01-08'
    company = dict(name='甲', market='twse', sector='電子', eps=None, source=None, yoy=0)
    value['network'] = build_network({'1000': company}, [], samples, '2020-02-01', '2019-12-31', '2019-12-31', None)
    manifest.write_text(json.dumps(value))
    pointer = tmp_path/'latest.json'
    receipts = {d: {m: hashlib.sha256((prior/d/m/'manifest.json').read_bytes()).hexdigest()
                    for m in ('11549', '11371')} for d in samples}
    original = json.dumps(dict(run=old.name, status='success', receipts=receipts,
                               manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest()))
    pointer.write_text(original)
    (old/'status.json').write_text(original)

    def failed_stage(day):
        before = set(tmp_path.iterdir())
        assert main(['--root', str(tmp_path), '--replay', str(tmp_path/'missing'),
                     '--trade-date', day]) == 2
        folder, = set(tmp_path.iterdir()) - before
        assert pointer.read_text() == original
        return json.loads((folder/'status.json').read_bytes())['stage']

    assert failed_stage('2020-01-07') == 'history'
    assert failed_stage('2020-01-08') == 'prices'
    (prior/'2020-01-06/11371/11371.response').write_bytes(b'broken')
    assert failed_stage('2020-01-09') == 'history'
    failure, = [data for p in tmp_path.glob('run-*/status.json')
                if (data := json.loads(p.read_bytes())).get('expected') == '2020-01-09']
    assert failure['dataset'] == 11371
    assert failure['checking'] == '2020-01-06'


def responses(tmp_path, day, *, title="董事長異動", month="10910"):
    """Synthetic HTTP inputs. An excluded personnel title keeps the test model-free."""
    import csv
    import io
    from local.crawl_financial import RESOURCES
    from local.network_schema import INCOME
    from local.quarterly_sources import read_dataset
    from local.tests.quarterly_fixtures import HEADERS, quarterly_row
    from local.tests.test_announcement_import import announcement_csv, ROW
    from local.tests.test_industry_import import industry_csv, ROW as classification
    from local.tests.test_official_collection import Response

    bodies = {}
    quote = prices(tmp_path/'feed', day)
    for market, code, price, sector, news in [('twse', '1000', 11549, 20756, 18415),
                                               ('tpex', '2000', 11371, 20757, 18418)]:
        bodies[RESOURCES[price].url] = (quote/str(price)/f'{price}.response').read_bytes()
        bodies[RESOURCES[sector].url] = industry_csv([*classification[:3], code, *classification[4:]]).encode()
        bodies[RESOURCES[news].url] = announcement_csv([*ROW[:3], code, '甲公司', title, *ROW[6:]]).encode()
        for i, n in enumerate(INCOME[market]):
            buf = io.StringIO()
            writer = csv.DictWriter(buf, HEADERS[str(n)])
            writer.writeheader()
            writer.writerow(quarterly_row('甲公司', {'公司代號': str(int(code)+i)}))
            bodies[RESOURCES[n].url] = buf.getvalue().encode()
        companies = read_dataset(market + '_companies')
        revenue = read_dataset(market + '_monthly_revenue')
        bodies[companies['resource_url']] = f'出表日期,公司代號,公司名稱,公司簡稱\n1091110,{code},甲公司,甲\n'.encode()
        bodies[revenue['resource_url']] = (
            f'出表日期,資料年月,公司代號,公司名稱,營業收入-當月營收,營業收入-去年同月增減(%)\n1091110,{month},{code},甲公司,30,1\n'
        ).encode()

    def open_response(request, **kwargs):
        return Response(bodies[request.full_url], request.full_url)
    return open_response


def test_live_batch_then_new_day_and_replay_require_complete_report(tmp_path):
    from local.network_refresh import main

    root, seed = tmp_path/'private', tmp_path/'seed'
    populate(seed)
    pointer = root/'latest.json'
    for day in (8, 9):
        with patch('urllib.request.OpenerDirector.open', side_effect=responses(tmp_path, day)), patch('time.sleep'):
            assert main(['--root', str(root), '--seed', str(seed), '--trade-date', f'2020-01-0{day}', '--fetch']) == 0
        state = json.loads(pointer.read_bytes())
        assert len(state['days']) == day - 3
    source = root/state['run']/'sources'
    args = ['--root', str(root), '--trade-date', '2020-01-09', '--replay', str(source)]
    with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('offline')):
        # After the quotes are validated and copied, the original may move.
        from pathlib import Path
        quote, = source.glob('capture-*/11549/11549.response')
        backup = quote.read_bytes()
        original = Path.open

        def read(path, *args, **kwargs):
            if path.name == 'report.json' and (path.parent/'18415').exists():
                quote.write_bytes(b'replaced')
            return original(path, *args, **kwargs)

        with patch.object(Path, 'open', read):
            assert main(args) == 0
        assert quote.read_bytes() == b'replaced'
        quote.write_bytes(backup)
        current = pointer.read_bytes()
        repeated = json.loads(current)
        assert repeated['days'] == state['days']
        assert repeated['run'] != state['run']
        assert repeated['manifest_sha256'] == state['manifest_sha256']
        # Replacing both an archived quote and its receipt can be internally
        # consistent, yet it is no longer the capture used by this network.
        archive = root/repeated['run']/'history/2020-01-02/11549'
        response, receipt = archive/'11549.response', archive/'manifest.json'
        saved_body, saved_receipt = response.read_bytes(), receipt.read_bytes()
        other = prices(tmp_path/'replacement', 2) / '11549'
        import hashlib
        revised = (other/'11549.response').read_bytes().replace(b',9,10,9,10,', b',9,11,9,11,')
        assert revised != saved_body
        data, = json.loads(saved_receipt)
        data.update(sha256=hashlib.sha256(revised).hexdigest(), bytes=len(revised))
        response.write_bytes(revised)
        receipt.write_text(json.dumps([data]))
        assert main(args) == 2
        assert pointer.read_bytes() == current
        response.write_bytes(saved_body)
        receipt.write_bytes(saved_receipt)
        statement, = source.glob('capture-*/94853/94853.response')
        before = set(root.iterdir())
        original_body = statement.read_bytes()
        statement.write_bytes(b'corrupt')
        assert main(args) == 2
        failure, = set(root.iterdir()) - before
        assert json.loads((failure/'status.json').read_bytes())['dataset'] == 94853
        assert pointer.read_bytes() == current
        receipt = statement.parent/'manifest.json'
        old = receipt.read_bytes()
        entry, = json.loads(old)
        malformed = b'header\n"unclosed'
        statement.write_bytes(malformed)
        entry.update(bytes=len(malformed), sha256=hashlib.sha256(malformed).hexdigest())
        receipt.write_text(json.dumps([entry]))
        before = set(root.iterdir())
        assert main(args) == 2
        failure, = set(root.iterdir()) - before
        assert json.loads((failure/'status.json').read_bytes())['dataset'] == 94853
        receipt.write_bytes(old)
        statement.write_bytes(original_body)
        read_bytes = Path.read_bytes

        def incomplete_registry(path):
            raw = read_bytes(path)
            if path.name == 'official_datasets.json':
                return json.dumps([r for r in json.loads(raw)
                                   if r['dataset_id'] != 'tpex_monthly_revenue']).encode()
            return raw

        before = set(root.iterdir())
        with patch.object(Path, 'read_bytes', incomplete_registry):
            assert main(args) == 2
        failure, = set(root.iterdir()) - before
        assert json.loads((failure/'status.json').read_bytes())['dataset'] == 'tpex_monthly_revenue'
        assert pointer.read_bytes() == current
        before = set(root.iterdir())
        responder = responses(tmp_path, 10)
        with patch.object(Path, 'read_bytes', incomplete_registry), patch('time.sleep'), \
                patch('urllib.request.OpenerDirector.open', side_effect=responder):
            assert main(['--root', str(root), '--fetch', '--trade-date', '2020-01-10']) == 2
        failure, = set(root.iterdir()) - before
        assert json.loads((failure/'status.json').read_bytes())['dataset'] == 'tpex_monthly_revenue'
        assert pointer.read_bytes() == current
        report, = source.glob('capture-*/11549/manifest.json')
        (report.parent.parent/'report.json').unlink()
        assert main(args) == 2
        assert pointer.read_bytes() == current

def test_source_registry_refusal_preserves_stage(tmp_path):
    from pathlib import Path
    from local.network_refresh import main

    seed, root = tmp_path/'seed', tmp_path/'private'
    populate(seed)
    # Simulate the registry being withdrawn from disk.
    original = Path.read_bytes

    def read(path):
        return b'[]' if path.name == 'official_datasets.json' else original(path)
    with patch.object(Path, 'read_bytes', read):
        assert main(['--root', str(root), '--seed', str(seed), '--fetch']) == 2
    report, = root.glob('run-*/status.json')
    assert json.loads(report.read_bytes())['stage'] == 'fetch-prices'
    assert json.loads(report.read_bytes())['dataset'] == 11549


def test_full_window_keeps_last_success_on_mapping_model_and_period_failures(tmp_path):
    from pathlib import Path
    from local.network_refresh import main

    seed, root = tmp_path/'seed', tmp_path/'private'
    for day in range(1, 20):
        prices(seed, day)

    def run(day, **options):
        responder = responses(tmp_path, day, **options)
        with patch('time.sleep'), patch('urllib.request.OpenerDirector.open', side_effect=responder):
            return main(['--root', str(root), '--seed', str(seed), '--fetch',
                         '--trade-date', f'2020-01-{day}'])

    assert run(20) == run(21) == 0
    pointer = root/'latest.json'
    current = pointer.read_bytes()
    saved = json.loads(current)
    assert saved['days'] == [f'2020-01-{d:02d}' for d in range(2, 22)]
    assert len(saved['receipts']) == 20
    with patch('local.network_export.encode_titles', side_effect=RuntimeError('model offline')) as encode:
        assert run(22, title='法人說明會') == 2
        encode.assert_called_once()
    assert pointer.read_bytes() == current
    assert run(23, month='10909') == 2
    assert pointer.read_bytes() == current

    read = Path.read_bytes

    def swapped(path):
        raw = read(path)
        if path.name != 'official_datasets.json':
            return raw
        entries = json.loads(raw)
        by_id = {r['dataset_id']: r for r in entries}
        for key in ('resource_url', 'dataset_url'):
            by_id['twse_monthly_revenue'][key] = by_id['tpex_monthly_revenue'][key]
        return json.dumps(entries).encode()

    before = set(root.iterdir())
    with patch.object(Path, 'read_bytes', swapped):
        assert run(24) == 2
    failure, = set(root.iterdir()) - before
    report = json.loads((failure/'status.json').read_bytes())
    assert report['stage'] == 'fetch-twse'
    assert report['dataset'] == 'twse_monthly_revenue'
    assert pointer.read_bytes() == current


def test_wrong_day_is_attributed_to_the_first_mismatched_feed(tmp_path):
    from local.network_refresh import main

    for wrong in (('11549',), ('11549', '11371'), ('11371',)):
        root = tmp_path/'-'.join(wrong)
        seed = root/'seed'
        populate(seed)
        for market in wrong:
            old = seed/'2020-01-03'/market
            old.rename(root/market)
            (seed/'2020-01-06'/market).rename(old)
        assert main(['--root', str(root), '--seed', str(seed), '--fetch']) == 2
        report, = root.glob('run-*/status.json')
        record = json.loads(report.read_bytes())
        assert record['checking'] == '2020-01-03'
        assert record['dataset'] == int(wrong[0])


def test_interrupted_download_leaves_stage_for_diagnosis(tmp_path):
    import pytest
    from local.network_refresh import main

    seed = tmp_path/'seed'
    populate(seed)
    with patch('urllib.request.OpenerDirector.open', side_effect=KeyboardInterrupt), pytest.raises(KeyboardInterrupt):
        main(['--root', str(tmp_path), '--seed', str(seed), '--fetch'])
    report, = tmp_path.glob('run-*/status.json')
    record = json.loads(report.read_bytes())
    assert record['stage'] == 'fetch-prices' and record['status'] == 'running'
    assert not (tmp_path/'latest.json').exists()


def test_replay_rejects_conflicting_price_batch_date(tmp_path):
    from local.network_refresh import main

    root, seed = tmp_path/'private', tmp_path/'seed'
    populate(seed)
    args = ['--root', str(root), '--seed', str(seed), '--trade-date', '2020-01-08']
    with patch('urllib.request.OpenerDirector.open', side_effect=responses(tmp_path, 8)), patch('time.sleep'):
        assert main([*args, '--fetch']) == 0
    current = (root/'latest.json').read_bytes()
    source = root/json.loads(current)['run']/'sources'
    receipt, = source.glob('capture-*/11549/manifest.json')
    batch = receipt.parent.parent/'report.json'
    items = json.loads(batch.read_bytes())
    items[0]['trade_date'] = '2020-01-07'
    batch.write_text(json.dumps(items))
    assert main([*args, '--replay', str(source)]) == 2
    assert (root/'latest.json').read_bytes() == current


def test_missing_success_pointer_cannot_silently_bootstrap(tmp_path):
    from local.network_refresh import main

    root, seed = tmp_path/'private', tmp_path/'seed'
    populate(seed)
    args = ['--root', str(root), '--seed', str(seed), '--fetch', '--trade-date']
    with patch('urllib.request.OpenerDirector.open', side_effect=responses(tmp_path, 9)), patch('time.sleep'):
        assert main([*args, '2020-01-09']) == 0
    (root/'latest.json').unlink()
    before = set(root.iterdir())
    with patch('urllib.request.OpenerDirector.open', side_effect=responses(tmp_path, 8)), patch('time.sleep'):
        assert main([*args, '2020-01-08']) == 2
    failure, = set(root.iterdir()) - before
    assert json.loads((failure/'status.json').read_bytes())['stage'] == 'previous'
    assert not (root/'latest.json').exists()


def test_no_comparable_prices_in_one_market_blocks_history(tmp_path):
    from local.network_refresh import main

    seed = tmp_path/'seed'
    for day in (2, 3, 6, 7):
        prices(seed, day, missing=day == 6)
    assert main(['--root', str(tmp_path), '--seed', str(seed), '--replay', str(tmp_path/'unused')]) == 2
    report, = tmp_path.glob('run-*/status.json')
    record = json.loads(report.read_bytes())
    assert record['stage'] == 'history'
    assert record['dataset'] == 11371 and record['checking'] == '2020-01-06'


def test_interrupted_history_identifies_receipt(tmp_path):
    import pytest
    from pathlib import Path
    from local.network_refresh import main

    seed = tmp_path/'seed'
    populate(seed)
    original = Path.open

    def read(path, *args, **kwargs):
        if path == seed/'2020-01-06/11371/manifest.json':
            raise KeyboardInterrupt
        return original(path, *args, **kwargs)

    with patch.object(Path, 'open', read), pytest.raises(KeyboardInterrupt):
        main(['--root', str(tmp_path), '--seed', str(seed), '--fetch'])
    report, = tmp_path.glob('run-*/status.json')
    record = json.loads(report.read_bytes())
    assert record['status'] == 'running'
    assert record['dataset'] == 11371 and record['checking'] == '2020-01-06'


def announcement_pair(folder, day, *, otc_title='法人說明會', otc_day=None):
    import hashlib
    from local.crawl_financial import RESOURCES
    from local.tests.test_announcement_import import ROW, announcement_csv

    report = []
    for dataset, code in [(18415, '1000'), (18418, '2000')]:
        raw = folder/str(dataset)
        raw.mkdir(parents=True, exist_ok=True)
        title = otc_title if dataset == 18418 else '法人說明會'
        body = announcement_csv([*ROW[:3], code, '甲公司', title, *ROW[6:]]).encode()
        date = otc_day if dataset == 18418 and otc_day else day
        received = f'2020-01-{date:02d}T10:00:00+08:00'
        entry = dict(id=dataset, catalog=f'https://data.gov.tw/dataset/{dataset}', url=RESOURCES[dataset].url,
                     status='200', exit=0, error='', mime='text/csv', started_at=received, received_at=received,
                     bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
        (raw/f'{dataset}.response').write_bytes(body)
        (raw/'manifest.json').write_text(json.dumps([entry]))
        report.append(dict(id=dataset, status='saved', rows=1, announcements=1, report_date='2020-01-03'))
    (folder/'report.json').write_text(json.dumps(report))
    return ['--announcement-history', str(folder)]


def test_older_announcement_pairs_deduplicate_before_filtering_and_preserve_latest(tmp_path):
    from local.network_refresh import main
    from local.crawl_financial import read_dataset

    root, seed = tmp_path/'private', tmp_path/'seed'
    populate(seed)
    args = ['--root', str(root), '--trade-date', '2020-01-08']
    pointer = root/'latest.json'
    with patch('urllib.request.OpenerDirector.open', side_effect=responses(tmp_path, 8, title='法人說明會')), \
            patch('time.sleep'), patch('local.network_export.encode_titles', return_value=[[1, 0]]*2):
        assert main([*args, '--seed', str(seed), '--fetch']) == 0
    source = root/json.loads(pointer.read_bytes())['run']/'sources'
    replay = [*args, '--replay', str(source)]
    old = tmp_path/'older'
    history = [announcement_pair(tmp_path/f'pair-{day}', day) for day in range(8, 17)]
    with patch('local.network_export.encode_titles', return_value=[[1, 0]]*2) as encode:
        assert main([*replay, *sum(reversed(history), [])]) == 0
        encode.assert_called_once_with(['法人說明會']*2)
    success = pointer.read_bytes()
    path = root/json.loads(success)['run']/'preview/manifest.json'
    docs = json.loads(path.read_bytes())['network']['documents']
    assert [(d['captured_on'], d['row']) for d in docs] == [('2020-01-08', 2)]*2

    def rejected(*options):
        before = set(root.glob('run-*'))
        with patch('local.network_export.encode_titles', return_value=[[1, 0]]*2) as encode:
            assert main([*replay, *options]) == 2
            encode.assert_not_called()
        assert pointer.read_bytes() == success
        failure, = set(root.glob('run-*')) - before
        return json.loads((failure/'status.json').read_bytes())

    invalid = rejected('--announcement-history', 'data/')
    assert invalid['stage'] == 'announcement-history' and 'dataset' not in invalid

    def revoked(name):
        item = read_dataset(name)
        return dict(item, manual_capture_reviewed_at=None) if name == 'twse-mops-18415' else item

    with patch('local.crawl_financial.read_dataset', side_effect=revoked):
        assert rejected()['dataset'] == 18415
    rejected(*sum(history, []), *announcement_pair(old, 7))
    rejected(*history[0], *announcement_pair(old, 8))
    assert rejected(*announcement_pair(old, 7, otc_day=6))['dataset'] == 18418
    conflict = rejected(*announcement_pair(old, 7, otc_title='董事長異動'))
    assert conflict['dataset'] == 18418 and conflict['checking'] == json.loads(success)['as_of']
    options = announcement_pair(old, 7)
    raw = old/'18418/18418.response'
    raw.write_bytes(raw.read_bytes()+b' ')
    assert rejected(*options)['dataset'] == 18418
    announcement_pair(old, 7)
    report = json.loads((old/'report.json').read_bytes())
    for changes in [dict(rows=2), dict(announcements=True), dict(report_date='2020-01-04'), dict(status='failed')]:
        (old/'report.json').write_text(json.dumps([report[0], dict(report[1], **changes)]))
        assert rejected(*options)['dataset'] == 18418
