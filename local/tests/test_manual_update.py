"""Manual operations exercised through the CLI using private files and SQLite."""
import hashlib
import json
import os
from unittest.mock import patch
import tempfile
import unittest
from pathlib import Path


def save(path, document):
    path.write_text(json.dumps(document), encoding='utf-8')


class ManualUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base/'work'
        self.market = self.root/'twse'
        raw = self.base/'calendar.txt'
        raw.write_bytes(b'synthetic calendar')
        self.calendar = self.base/'calendar.json'
        save(self.calendar, {'schema_version': 'market-calendar-1', 'entries': [{
            'id': 'calendar-test', 'market': 'twse', 'start': '2019-12-31', 'end': '2020-01-03',
            'source_url': 'https://example.org/calendar', 'date_semantics': 'fixture',
            'retrieved_at': '2019-12-20T08:00:00Z', 'saved_at': '2019-12-20T09:00:00Z',
            'path': raw.name, 'sha256': hashlib.sha256(raw.read_bytes()).hexdigest(),
            'days': {'2020-01-01': 'closed', '2020-01-02': 'open', '2020-01-03': 'open'}}]})
        self.plan = {'market': 'twse', 'symbols': ['1000'], 'trade_date': '2020-01-02',
                     'as_of': '2020-01-02', 'calendar': str(self.calendar)}

    def invoke(self, job='daily', through='audit'):
        from local.manual_update import main
        plan_path = self.base/'plan.json'
        save(plan_path, self.plan)
        code = main(['--root', str(self.root), '--plan', str(plan_path),
                     '--job', job, '--through', through])
        report = json.loads((self.market/'jobs'/job/'report.json').read_bytes())
        return code, report

    def interrupt_promotion(self, job):
        replace = os.replace

        def interrupt(src, target):
            if Path(target) == self.market/'runs/latest.json':
                raise KeyboardInterrupt
            return replace(src, target)

        with patch.object(os, 'replace', interrupt), self.assertRaises(KeyboardInterrupt):
            self.invoke(job)

    def test_calendar_holiday_skips_sources_and_preserves_latest(self):
        self.plan['trade_date'] = '2020-01-01'
        code, report = self.invoke()
        self.assertEqual(code, 0)
        self.assertEqual(report['calendar']['market_status'], 'closed')
        self.assertGreater(report['disk']['free'], 0)
        self.assertEqual(report['stages']['prices']['status'], 'skipped')
        self.assertFalse((self.market/'runs/latest.json').exists())

    def replay_sources(self):
        from local.core import ROOT
        from local.tests.test_market_prices import fixture
        sources = [s for s in json.loads((ROOT/'local/official_datasets.json').read_bytes())
                   if s['enabled']]
        snapshots = self.base/'snapshots'
        snapshots.mkdir()
        datasets = []
        for source, csv in zip(sources, [
            '出表日期,公司代號,公司名稱\n1090102,1000,測試\n',
            '出表日期,資料年月,公司代號,公司名稱,營業收入-當月營收\n1090102,10812,1000,測試,100\n']):
            path = snapshots/(source['dataset_id']+'.csv')
            body = csv.encode()
            path.write_bytes(body)
            datasets.append({'dataset_id': source['dataset_id'], 'path': path.name,
                             'retrieved_at': '2020-01-02T09:00:00Z', 'bytes': len(body),
                             'resource_url': source['resource_url'],
                             'sha256': hashlib.sha256(body).hexdigest()})
        manifest = snapshots/'retrieval_manifest.json'
        save(manifest, {'schema_version': '1.0', 'datasets': datasets})
        prices = self.base/'prices.csv'
        prices.write_bytes(fixture())
        self.plan.update(financial_dir=str(snapshots),
                         financial_manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),
                         price_file=str(prices), price_sha256=hashlib.sha256(prices.read_bytes()).hexdigest(),
                         expected_revenue_month='2019-12')

    def assert_standalone_rejected(self, runs):
        from local import research

        with self.assertRaisesRegex(ValueError, 'separate output'):
            research.main(['--input', str(self.market/'jobs/daily/input.json'), '--symbols', '1000',
                           '--history-db', str(self.base/'separate.db'), '--output-root', str(runs)])
        self.assertFalse((self.base/'separate.db').exists())

    def test_research_preserves_manual_catalog(self):
        from local.bundle_audit import catalog

        self.replay_sources()
        self.assertEqual(self.invoke()[0], 0)
        runs = self.market/'runs'
        before = catalog(runs)[0]
        self.assert_standalone_rejected(runs)
        self.assertEqual(catalog(runs)[0], before)
        self.assertEqual(self.invoke()[0], 0)

    def test_research_preserves_interrupted_first_manual_promotion(self):
        from local.bundle_audit import catalog

        self.replay_sources()
        self.interrupt_promotion('daily')
        runs = self.market/'runs'
        marker, = runs.glob('.research-stage-manual-*')
        before = marker.read_bytes()
        self.assert_standalone_rejected(runs)
        self.assertEqual(marker.read_bytes(), before)
        self.assertFalse((runs/'latest.json').exists())
        self.assertEqual(self.invoke()[0], 0)
        self.assertTrue(catalog(runs)[0]['latest_valid'])

    def test_replayed_financial_period_and_dates_are_distinct_from_price_day(self):
        self.replay_sources()
        code, result = self.invoke(through='normalize')
        self.assertEqual(code, 0, result)
        self.assertEqual(result['stages']['prices']['status'], 'skipped')
        self.assertEqual(result['stages']['normalize']['retrieval_day'], '2020-01-02')
        self.assertEqual(result['stages']['normalize']['revenue_months'], ['2019-12'])
        self.assertEqual(result['stages']['acquire']['sources'][0]['report_dates'], ['2020-01-02'])
        self.assertFalse((self.market/'runs/latest.json').exists())

    def test_same_job_replays_its_first_price_observation_before_research(self):
        self.replay_sources()
        code, result = self.invoke(through='prices')
        self.assertEqual(code, 0, result)
        prices = result['stages']['prices']
        self.assertEqual(prices['inserted'], 1)
        code, repeated = self.invoke(through='prices')
        self.assertEqual(code, 0, repeated)
        self.assertEqual(repeated['stages']['prices'], {**prices, 'inserted': 0})
        self.assertFalse((self.market/'runs/latest.json').exists())

    def test_on_confirmed_closure_verified_same_day_quote_is_a_conflict(self):
        self.replay_sources()
        price = Path(self.plan['price_file'])
        price.write_bytes(price.read_bytes().replace(b'1090102', b'1090101'))
        self.plan.update(trade_date='2020-01-01', price_sha256=hashlib.sha256(price.read_bytes()).hexdigest())
        code, report = self.invoke()
        self.assertEqual(code, 2)
        self.assertEqual(report['calendar']['market_status'], 'conflict')
        self.assertFalse((self.market/'runs/latest.json').exists())

    def test_full_replay_promotes_audited_research_and_separate_reminders(self):
        from local.bundle_audit import audit_bundle
        self.replay_sources()
        code, report = self.invoke()
        self.assertEqual(code, 0)
        pointer = json.loads((self.market/'runs/latest.json').read_bytes())
        bundle = audit_bundle(self.market/'runs', pointer['run'], expected_report_sha=pointer['report_sha256'])
        self.assertEqual(set(bundle.alerts['stocks']['TW:1000']['categories']), {'monthly_revenue', 'price_volume'})
        self.assertEqual(report['stages']['normalize']['revenue_months'], ['2019-12'])
        self.assertEqual(report['stages']['prices']['trade_date'], '2020-01-02')
        self.assertEqual(report['last_success'], pointer['run'])

    def test_same_job_retry_and_candidate_audit_failure_keep_prior_success(self):
        self.replay_sources()
        self.assertEqual(self.invoke()[0], 0)
        pointer = self.market/'runs/latest.json'
        old = pointer.read_bytes()
        code, retry = self.invoke()
        self.assertEqual(code, 0)
        self.assertEqual(pointer.read_bytes(), old)
        self.assertEqual(retry['stages']['prices']['inserted'], 0)
        code, partial = self.invoke('next', through='research')
        self.assertEqual(code, 0)
        self.assertEqual(pointer.read_bytes(), old)
        candidate = self.market/'jobs/next/candidate'/partial['stages']['research']['run']
        (candidate/'alerts.json').write_bytes(b'{}')
        code, failed = self.invoke('next')
        self.assertEqual(code, 2)
        self.assertEqual(failed['stages']['research']['status'], 'failed')
        self.assertEqual(failed['last_success'], json.loads(old)['run'])
        self.assertEqual(pointer.read_bytes(), old)
        code, repaired = self.invoke('next', through='research')
        self.assertEqual(code, 0, repaired)
        self.assertNotEqual(repaired['stages']['research']['run'], partial['stages']['research']['run'])
        self.assertEqual(pointer.read_bytes(), old)
        self.assertEqual(self.invoke('next')[0], 0)

    def test_freshness_calendar_and_disk_failure_never_replace_last_success(self):
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        pointer = self.market/'runs/latest.json'
        old = pointer.read_bytes()
        base = self.plan.copy()
        cases = [('month', {'expected_revenue_month': '2020-01'}, 'acquire', 'stale'),
                 ('oldquote', {'trade_date': '2020-01-03'}, 'prices', 'stale'),
                 ('unknown', {'trade_date': '2020-01-04'}, 'calendar', 'unknown'),
                 ('disk', {'min_free_bytes': 10**18}, 'preflight', 'low_disk'),
                 ('missing', {'price_file': str(self.base/'missing.csv')}, 'prices', 'missing')]
        for job, changes, stage, kind in cases:
            with self.subTest(job=job):
                self.plan = {**base, **changes}
                code, report = self.invoke(job)
                self.assertEqual(code, 2)
                self.assertEqual(report['stages'][stage]['kind'], kind)
                self.assertEqual(report['last_success'], json.loads(old)['run'])
                self.assertEqual(pointer.read_bytes(), old)

    def test_inability_to_save_update_report_keeps_last_success(self):
        from local.manual_update import main
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        old = (self.market/'runs/latest.json').read_bytes()
        self.assertEqual(self.invoke('next', through='research')[0], 0)
        report_path = self.market/'jobs/next/report.json'
        report_path.unlink()
        report_path.mkdir()
        code = main(['--root', str(self.root), '--plan', str(self.base/'plan.json'),
                     '--job', 'next'])
        self.assertNotEqual(code, 0)
        self.assertEqual((self.market/'runs/latest.json').read_bytes(), old)
        from local.bundle_audit import catalog
        from local.event_study import build
        from local.research_history import utc_now
        self.assertEqual(set(catalog(self.market/'runs')[1]), {json.loads(old)['run']})
        events = build(self.market/'runs', utc_now())
        self.assertEqual([row['run'] for row in events['inputs']], [json.loads(old)['run']])
        report_path.rmdir()
        self.assertEqual(self.invoke('next')[0], 0)
        self.assertEqual(catalog(self.market/'runs')[0]['counts']['valid'], 2)

    def test_foreign_candidate_pointer_cannot_claim_prior_success(self):
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        current = (self.market/'runs/latest.json').read_bytes()
        self.assertEqual(self.invoke('next', through='research')[0], 0)
        (self.market/'jobs/next/candidate/latest.json').write_bytes(current)
        code, _ = self.invoke('next', through='research')
        self.assertEqual(code, 2)
        self.assertEqual((self.market/'runs/latest.json').read_bytes(), current)
        self.assertEqual(self.invoke('next')[0], 0)

    def test_interrupted_pointer_commit_is_hidden_and_same_job_can_resume(self):
        from local.bundle_audit import audit_bundle, catalog
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        previous = (self.market/'runs/latest.json').read_bytes()
        code, candidate = self.invoke('next', through='research')
        self.assertEqual(code, 0)
        run = candidate['stages']['research']['run']
        self.interrupt_promotion('next')
        self.assertEqual((self.market/'runs/latest.json').read_bytes(), previous)
        self.assertNotIn(run, catalog(self.market/'runs')[1])
        with self.assertRaisesRegex(ValueError, 'unpublished'):
            audit_bundle(self.market/'runs', run)
        self.assertEqual(self.invoke('next')[0], 0)
        self.assertEqual(set(catalog(self.market/'runs')[1]), {json.loads(previous)['run'], run})

    def test_newer_price_observation_cannot_silently_replace_job_input(self):
        self.replay_sources()
        self.assertEqual(self.invoke('first', 'prices')[0], 0)
        original = self.plan.copy()
        new_price = self.base/'different.csv'
        new_price.write_bytes(Path(original['price_file']).read_bytes().replace(b'11.50', b'11.60'))
        self.plan.update(price_file=str(new_price), price_sha256=hashlib.sha256(new_price.read_bytes()).hexdigest())
        self.assertEqual(self.invoke('second')[0], 0)
        old = (self.market/'runs/latest.json').read_bytes()
        self.plan = original
        code, report = self.invoke('first')
        self.assertEqual(code, 2)
        self.assertIn('price', report['stages']['audit']['reason'])
        self.assertEqual((self.market/'runs/latest.json').read_bytes(), old)

    def test_replay_revalidates_pins_and_cannot_promote_over_another_job(self):
        self.replay_sources()
        code, _ = self.invoke('staged', 'research')
        self.assertEqual(code, 0)
        self.assertEqual(self.invoke('winner')[0], 0)
        old = (self.market/'runs/latest.json').read_bytes()
        code, rejected = self.invoke('staged')
        self.assertEqual(code, 2)
        self.assertIn('advanced', rejected['stages']['audit']['reason'])
        raw = Path(self.plan['financial_dir'])/'twse_companies.csv'
        raw.write_bytes(raw.read_bytes() + b' ')
        code, altered = self.invoke('winner')
        self.assertEqual(code, 2)
        self.assertEqual(altered['stages']['acquire']['failed_source'], 'twse_companies')
        self.assertEqual((self.market/'runs/latest.json').read_bytes(), old)

    def test_partial_download_retries_only_missing_source_and_records_attempts(self):
        from local.tests.test_official_collection import Response
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        old = (self.market/'runs/latest.json').read_bytes()
        snapshots = Path(self.plan.pop('financial_dir'))
        self.plan.pop('financial_manifest_sha256')
        price = Path(self.plan.pop('price_file')).read_bytes()
        self.plan.pop('price_sha256')
        self.plan.update(download_financial=True, download_prices=True)
        collected = json.loads((snapshots/'retrieval_manifest.json').read_bytes())['datasets']
        company, revenue = [Response((snapshots/s['path']).read_bytes(), s['resource_url']) for s in collected]
        with patch('local.collect_official.build_opener') as client, \
             patch('local.collect_official.now', return_value='2020-01-02T09:03:00Z'):
            client.return_value.open.side_effect = [company, OSError('feed unavailable')]
            code, failed = self.invoke('online')
            self.assertEqual(code, 2)
            self.assertEqual(failed['stages']['acquire']['failed_source'], 'twse_monthly_revenue')
            self.assertEqual(failed['stages']['acquire']['sources'][0]['report_dates'], ['2020-01-02'])
            self.assertEqual(failed['stages']['acquire']['sources'][0]['sha256'], collected[0]['sha256'])
            self.assertEqual((self.market/'runs/latest.json').read_bytes(), old)
            client.return_value.open.side_effect = [revenue]
            with patch('local.market_prices.build_opener') as prices:
                prices.return_value.open.return_value = Response(price, 'https://www.twse.com.tw/')
                code, result = self.invoke('online')
                self.assertEqual(code, 0, result)
        self.assertEqual(result['stages']['prices']['acquisition'], 'https_download')
        self.assertEqual(len(list((self.market/'jobs/online/attempts').glob('*.json'))), 2)

    def online_financial_sources(self):
        self.replay_sources()
        snapshots = Path(self.plan.pop('financial_dir'))
        self.plan.pop('financial_manifest_sha256')
        self.plan['download_financial'] = True
        return snapshots

    def exercise_monthly_retry(self, original, invalid):
        from local.tests.test_official_collection import Response
        snapshots = self.online_financial_sources()
        company, revenue = json.loads((snapshots/'retrieval_manifest.json').read_bytes())['datasets']

        def response(row, changed=False):
            body = (snapshots/row['path']).read_bytes()
            return Response(body.replace(original, invalid) if changed else body, row['resource_url'])

        with patch('local.collect_official.build_opener') as client, \
             patch('local.collect_official.now', return_value='2020-01-02T09:03:00Z'):
            client.return_value.open.side_effect = [response(company), response(revenue, True)]
            code, failed = self.invoke()
            self.assertEqual(code, 2)
            actual = failed['stages']['acquire']['actual']
            self.assertEqual(actual['report_dates'], ['2020-01-02'])
            self.assertEqual(actual['revenue_months'], ['2019-11' if invalid == b'10811' else '2019-12'])
            client.return_value.open.side_effect = [response(revenue)]
            code, success = self.invoke()
            self.assertEqual(code, 0, success)
            self.assertEqual(success['stages']['normalize']['revenue_months'], ['2019-12'])

    def test_online_retry_can_replace_stale_monthly_receipt_without_refetching_company(self):
        self.exercise_monthly_retry(b'10812', b'10811')

    def test_retry_reuses_company_after_invalid_selected_revenue(self):
        self.exercise_monthly_retry(b',100\n', b',ERR\n')

    def test_a_job_cannot_accept_a_different_winners_pointer_after_staging(self):
        self.replay_sources()
        self.assertEqual(self.invoke('staged', 'research')[0], 0)
        self.assertEqual(self.invoke('other')[0], 0)
        current = (self.market/'runs/latest.json').read_bytes()
        staged = self.market/'jobs/staged'
        (staged/'candidate/latest.json').write_bytes(current)
        for name in ('price-observation.json', 'price-proof.json'):
            (staged/name).write_bytes((self.market/'jobs/other'/name).read_bytes())
        code, report = self.invoke('staged')
        self.assertEqual(code, 2)
        self.assertEqual(report['stages']['research']['status'], 'failed')
        self.assertEqual((self.market/'runs/latest.json').read_bytes(), current)

    def test_retries_bind_calendar_bytes_and_source_dates_before_promotion(self):
        self.replay_sources()
        code, partial = self.invoke(through='research')
        self.assertEqual(code, 0)
        index = self.calendar.read_bytes()
        changed = json.loads(index)
        changed['entries'][0]['days']['2020-01-02'] = 'closed'
        save(self.calendar, changed)
        code, failed = self.invoke()
        self.assertEqual(code, 2)
        self.assertIn('calendar changed', failed['stages']['calendar']['reason'])
        self.assertFalse((self.market/'runs/latest.json').exists())
        self.calendar.write_bytes(index)
        code, success = self.invoke()
        self.assertEqual(code, 0)
        self.assertEqual(success['calendar']['index_sha256'], hashlib.sha256(index).hexdigest())
        self.assertEqual(success['calendar']['versions'][0]['sha256'],
                         changed['entries'][0]['sha256'])
        self.assertEqual(success['calendar']['index_sha256'], partial['calendar']['index_sha256'])

    def test_acquire_rejects_missing_schemas_and_unusable_selected_values(self):
        self.replay_sources()
        path = Path(self.plan['financial_dir'])/'retrieval_manifest.json'
        original = path.read_bytes()
        for kind in ('version', 'amount'):
            doc = json.loads(original)
            if kind == 'version':
                del doc['schema_version']
            else:
                row = doc['datasets'][1]
                csv = path.parent/row['path']
                body = csv.read_bytes().replace(b',100\n', b',ERR\n')
                csv.write_bytes(body)
                row.update(sha256=hashlib.sha256(body).hexdigest())
            save(path, doc)
            self.plan['financial_manifest_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
            with self.subTest(kind=kind):
                code, failed = self.invoke(kind, 'acquire')
                self.assertEqual(code, 2)
                if kind == 'amount':
                    self.assertEqual(failed['stages']['acquire']['failed_source'], 'twse_monthly_revenue')

    def test_manual_output_cannot_invalidate_an_existing_bundle_or_catalog(self):
        from local.manual_update import main
        from local.bundle_audit import catalog
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        runs = self.market/'runs'
        before = catalog(runs)[0]
        for root in (runs, runs/before['latest']/'data', self.market/'jobs/prior/candidate'):
            with self.subTest(root=root), self.assertRaisesRegex(ValueError, 'research'):
                main(['--root', str(root), '--plan', str(self.base/'plan.json'), '--job', 'other',
                      '--through', 'preflight'])
        self.assertEqual(catalog(runs)[0], before)

    def test_invalid_plan_cannot_turn_a_retry_into_a_download(self):
        self.replay_sources()
        self.assertEqual(self.invoke('one', 'preflight')[0], 0)
        self.plan['download_financial'] = True
        self.plan.pop('financial_dir')
        code, report = self.invoke('two', 'preflight')
        self.assertEqual(code, 2)
        self.assertIn('ambiguous', report['stages']['preflight']['reason'])

    def test_failed_older_bundle_audit_blocks_promotion(self):
        self.replay_sources()
        self.assertEqual(self.invoke('first')[0], 0)
        runs = self.market/'runs'
        first = json.loads((runs/'latest.json').read_bytes())['run']
        self.assertEqual(self.invoke('second')[0], 0)
        old = (runs/'latest.json').read_bytes()
        (runs/first/'alerts.json').write_bytes(b'{}')
        code, report = self.invoke('third')
        self.assertEqual(code, 2)
        self.assertIn('catalog', report['stages']['preflight']['reason'])
        self.assertEqual((runs/'latest.json').read_bytes(), old)

    def test_bad_pending_marker_cannot_silently_mask_historical_inputs(self):
        from local.bundle_audit import catalog
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        runs = self.market/'runs'
        run = catalog(runs)[0]['latest']
        self.assertEqual(self.invoke('other')[0], 0)
        (runs/('.research-stage-manual-'+run)).write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'pending'):
            catalog(runs)

    def test_missing_pointer_does_not_reinitialize_an_existing_market(self):
        self.replay_sources()
        self.assertEqual(self.invoke('first')[0], 0)
        pointer = self.market/'runs/latest.json'
        pointer.rename(self.base/'displaced.json')
        code, report = self.invoke('second')
        self.assertEqual(code, 2)
        self.assertIn('pointer', report['stages']['preflight']['reason'])
        self.assertFalse(pointer.exists())

    def test_following_job_cannot_strand_an_interrupted_first_promotion(self):
        self.replay_sources()
        self.interrupt_promotion('first')
        code, report = self.invoke('second')
        self.assertEqual(code, 2)
        self.assertIn('pending', report['stages']['preflight']['reason'])
        self.assertEqual(self.invoke('first')[0], 0)
        self.assertEqual(self.invoke('second')[0], 0)

    def test_interruption_does_not_leave_a_false_success_report(self):
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        latest = self.market/'runs/latest.json'
        old = latest.read_bytes()
        self.interrupt_promotion('next')
        log = json.loads((self.market/'jobs/next/report.json').read_bytes())
        self.assertEqual((log['status'], log['last_success']), ('ready', json.loads(old)['run']))
        self.assertEqual(latest.read_bytes(), old)
        self.assertEqual(self.invoke('next')[0], 0)

    def test_replay_never_overwrites_a_raw_file_located_at_a_job_output(self):
        from local.manual_update import main
        self.replay_sources()
        original = Path(self.plan['price_file']).read_bytes()
        target = self.market/'jobs/daily/input.json'
        target.parent.mkdir(parents=True)
        target.write_bytes(original)
        self.plan['price_file'] = str(target)
        save(self.base/'plan.json', self.plan)
        with self.assertRaisesRegex(ValueError, 'input'):
            main(['--root', str(self.root), '--plan', str(self.base/'plan.json'), '--job', 'daily'])
        self.assertEqual(target.read_bytes(), original)

    def test_replay_rejects_intraday_receipts_from_the_future(self):
        self.replay_sources()
        path = Path(self.plan['financial_dir'])/'retrieval_manifest.json'
        doc = json.loads(path.read_bytes())
        for row in doc['datasets']:
            row['retrieved_at'] = '2020-01-02T09:05:00Z'
        save(path, doc)
        self.plan['financial_manifest_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        with patch('local.manual_sources.utc_now', return_value='2020-01-02T09:00:00Z'):
            code, result = self.invoke(through='acquire')
        self.assertEqual(code, 2)
        self.assertIn('future', result['stages'][result['stage']]['reason'])

    def test_closed_day_with_previous_quotes_replays_without_requesting_new_data(self):
        self.replay_sources()
        prices = Path(self.plan['price_file'])
        old = prices.read_bytes().replace(b'1090102', b'1081231')
        prices.write_bytes(old)
        self.plan.update(trade_date='2020-01-01', price_sha256=hashlib.sha256(old).hexdigest())
        for _ in range(2):
            code, report = self.invoke()
            self.assertEqual(code, 0, report)
            self.assertEqual(report['calendar']['market_status'], 'closed')
            self.assertEqual(report['calendar']['other_price_date'], '2019-12-31')
            self.assertEqual(report['stages']['acquire']['status'], 'skipped')
        self.assertFalse((self.market/'runs/latest.json').exists())

    def test_partial_older_price_file_is_not_verified_holiday_evidence(self):
        self.replay_sources()
        prices = Path(self.plan['price_file'])
        raw = prices.read_bytes().replace(b'1090102', b'1081231') + b'broken,row\n'
        prices.write_bytes(raw)
        self.plan.update(trade_date='2020-01-01', price_sha256=hashlib.sha256(raw).hexdigest())
        code, report = self.invoke()
        self.assertEqual(code, 2)
        self.assertEqual(report['stages']['calendar']['status'], 'failed')

    def test_an_earlier_price_stage_cannot_displace_the_next_days_success(self):
        self.replay_sources()
        self.assertEqual(self.invoke('first', 'prices')[0], 0)
        first = self.plan.copy()
        prices = self.base/'other-day.csv'
        raw = Path(self.plan['price_file']).read_bytes().replace(b'1090102', b'1090103')
        prices.write_bytes(raw)
        self.plan.update(trade_date='2020-01-03', price_file=str(prices), price_sha256=hashlib.sha256(raw).hexdigest())
        self.assertEqual(self.invoke('second')[0], 0)
        pointer = self.market/'runs/latest.json'
        saved = pointer.read_bytes()
        self.plan = first
        code, report = self.invoke('first')
        self.assertEqual(code, 2)
        self.assertIn('advanced', report['stages'][report['stage']]['reason'])
        self.assertEqual(pointer.read_bytes(), saved)

    def test_extended_candidate_pointer_cannot_break_the_catalog(self):
        from local.bundle_audit import catalog
        self.replay_sources()
        self.assertEqual(self.invoke('first')[0], 0)
        prior = catalog(self.market/'runs')[0]
        self.assertEqual(self.invoke('second', 'research')[0], 0)
        pointer = self.market/'jobs/second/candidate/latest.json'
        save(pointer, {**json.loads(pointer.read_bytes()), 'note': 'x' * 70000})
        self.assertEqual(self.invoke('second')[0], 2)
        self.assertEqual(catalog(self.market/'runs')[0], prior)

    def test_pending_digest_must_identify_the_exact_staged_report(self):
        from local.bundle_audit import catalog
        self.replay_sources()
        self.assertEqual(self.invoke('first')[0], 0)
        runs = self.market/'runs'
        first = json.loads((runs/'latest.json').read_bytes())
        self.assertEqual(self.invoke('second')[0], 0)
        save(runs/('.research-stage-manual-'+first['run']), {**first, 'report_sha256': '0'*64})
        with self.assertRaisesRegex(ValueError, 'pending'):
            catalog(runs)

    def test_incomplete_financial_receipt_identifies_missing_source(self):
        self.replay_sources()
        receipt = Path(self.plan['financial_dir'])/'retrieval_manifest.json'
        doc = json.loads(receipt.read_bytes())
        doc['datasets'].pop()
        save(receipt, doc)
        self.plan['financial_manifest_sha256'] = hashlib.sha256(receipt.read_bytes()).hexdigest()
        code, result = self.invoke(through='acquire')
        self.assertEqual(code, 2)
        self.assertEqual(result['stages']['acquire']['missing_sources'], ['twse_monthly_revenue'])

    def test_saved_plan_cannot_change_the_analysis_of_a_staged_run(self):
        from local.manual_update import main
        self.replay_sources()
        self.assertEqual(self.invoke(through='research')[0], 0)
        plan = self.market/'jobs/daily/plan.json'
        save(plan, {**self.plan, 'analysis': 'lexical'})
        code = main(['--root', str(self.root), '--plan', str(plan), '--job', 'daily'])
        self.assertEqual(code, 2)
        self.assertFalse((self.market/'runs/latest.json').exists())

    def test_missing_plan_cannot_reset_the_baseline_of_a_staged_run(self):
        self.replay_sources()
        self.assertEqual(self.invoke('first', 'research')[0], 0)
        self.assertEqual(self.invoke('second')[0], 0)
        job = self.market/'jobs/first'
        prior = (job/'baseline.json').read_bytes()
        (job/'plan.json').unlink()
        self.assertEqual(self.invoke('first')[0], 2)
        self.assertEqual((job/'baseline.json').read_bytes(), prior)

    def test_closed_day_conflicts_with_saved_quotes_without_a_network_call(self):
        self.replay_sources()
        for stage in ('prices', 'audit'):
            day = json.loads(self.calendar.read_bytes())
            day['entries'][0]['days']['2020-01-02'] = 'open'
            save(self.calendar, day)
            with self.subTest(stage=stage):
                self.assertEqual(self.invoke(stage, stage)[0], 0)
                day['entries'][0]['days']['2020-01-02'] = 'closed'
                save(self.calendar, day)
                original = self.plan.copy()
                self.plan.pop('price_file')
                self.plan.pop('price_sha256')
                self.plan['download_prices'] = True
                with patch('local.market_prices.fetch') as request:
                    code, report = self.invoke('closed-' + stage)
                request.assert_not_called()
                self.plan = original
                self.assertEqual(code, 2)
                self.assertEqual(report['calendar']['market_status'], 'conflict')

    def test_padded_pending_does_not_become_an_unreadable_latest_pointer(self):
        self.replay_sources()
        self.interrupt_promotion('first')
        pending, = (self.market/'runs').glob('.research-stage-manual-*')
        pending.write_bytes(pending.read_bytes() + b' ' * 65536)
        self.assertEqual(self.invoke('first')[0], 2)
        self.assertFalse((self.market/'runs/latest.json').exists())

    def test_a_pending_report_shares_the_catalog_byte_budget(self):
        from local.bundle_audit import catalog
        self.replay_sources()
        runs = self.market/'runs'
        self.assertEqual(self.invoke('first')[0], 0)
        budget = catalog(runs)[0]['validated_bytes']
        self.interrupt_promotion('second')
        with self.assertRaisesRegex(ValueError, 'catalog_size_budget_exceeded'):
            catalog(runs, max_bytes=budget)

    def test_relative_evidence_may_not_be_replaced_by_a_job_report(self):
        from local.manual_update import main
        path = self.market/'jobs/daily/report.json'
        path.parent.mkdir(parents=True)
        original = b'prior calendar evidence'
        path.write_bytes(original)
        document = json.loads(self.calendar.read_bytes())
        document['entries'][0].update(path=str(path.relative_to(self.base)),
                                      sha256=hashlib.sha256(original).hexdigest())
        save(self.calendar, document)
        save(self.base/'plan.json', self.plan)
        with self.assertRaisesRegex(ValueError, 'separate'):
            main(['--root', str(self.root), '--plan', str(self.base/'plan.json'),
                  '--job', 'daily', '--through', 'calendar'])
        self.assertEqual(path.read_bytes(), original)

    def test_online_retry_keeps_the_first_raw_quote_after_an_interruption(self):
        self.replay_sources()
        price = Path(self.plan.pop('price_file')).read_bytes()
        self.plan.pop('price_sha256')
        self.plan['download_prices'] = True
        job = self.market/'jobs/daily'
        replace = os.replace

        def interrupt(src, target):
            if Path(target).name == 'price-proof.json':
                raise KeyboardInterrupt
            return replace(src, target)

        with patch('local.market_prices.fetch', return_value=price), patch.object(os, 'replace', interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.invoke(through='prices')
        revision = price.replace(b'11.50', b'11.60')
        self.assertNotEqual(price, revision)
        with patch('local.market_prices.fetch', return_value=revision):
            self.assertEqual(self.invoke(through='prices')[0], 0)
        self.assertIn(price, [path.read_bytes() for path in job.rglob('*.csv')])

    def retry_after_unreadable_file(self, data):
        original = Path.open

        def fail_once(path, *args, **kwargs):
            if path == data:
                raise OSError('temporary read error')
            return original(path, *args, **kwargs)

        with patch.object(Path, 'open', fail_once):
            self.assertEqual(self.invoke()[0], 2)
        self.assertEqual(self.invoke()[0], 0)

    def test_transient_read_error_during_resume_does_not_strand_pending_promotion(self):
        self.replay_sources()
        self.interrupt_promotion('daily')
        pending, = (self.market/'runs').glob('.research-stage-manual-*')
        run = json.loads(pending.read_bytes())['run']
        data = self.market/'runs'/run/'report.json'
        self.retry_after_unreadable_file(data)
        self.assertEqual(json.loads((self.market/'runs/latest.json').read_bytes())['run'], run)

    def test_promotion_reserves_catalog_space_for_the_interruption_marker(self):
        from local.bundle_audit import catalog
        self.replay_sources()
        self.assertEqual(self.invoke('first')[0], 0)
        runs = self.market/'runs'
        for i in range(147):
            (runs/f'.research-stage-old-{i}').mkdir()
        before = catalog(runs)[0]
        self.assertEqual(self.invoke('second')[0], 2)
        self.assertEqual(catalog(runs)[0], before)

    def test_bad_calendar_is_reported_at_the_calendar_stage(self):
        folder = self.base/'inputs'
        folder.mkdir()
        self.calendar = folder/'calendar.json'
        self.plan['calendar'] = str(self.calendar)
        self.calendar.write_bytes(b'broken index')
        self.assertEqual(self.invoke(through='preflight')[0], 0)
        code, report = self.invoke()
        self.assertEqual(code, 2)
        self.assertEqual(report['stage'], 'calendar')

    def test_unused_bad_unit_index_does_not_block_a_verified_holiday(self):
        folder = self.base/'inputs'
        folder.mkdir()
        unit = folder/'unit.json'
        unit.write_bytes(b'broken index')
        self.plan.update(trade_date='2020-01-01', unit_evidence=str(unit),
                         unit_evidence_sha256=hashlib.sha256(unit.read_bytes()).hexdigest())
        code, report = self.invoke()
        self.assertEqual(code, 0)
        self.assertEqual(report['stages']['normalize']['status'], 'skipped')

    def test_financial_download_rejects_symlink_below_dataset_directory(self):
        from local.tests.test_official_collection import Response
        snapshots = self.online_financial_sources()
        first = json.loads((snapshots/'retrieval_manifest.json').read_bytes())['datasets'][0]
        self.assertEqual(self.invoke(through='preflight')[0], 0)
        directory = self.market/'jobs/daily/official'/first['dataset_id']
        directory.mkdir(parents=True)
        outside = self.base/'elsewhere'
        outside.mkdir()
        (directory/first['dataset_id']).symlink_to(outside, target_is_directory=True)
        with patch('local.collect_official.build_opener') as client, \
             patch('local.collect_official.now', return_value='2020-01-02T09:03:00Z'):
            client.return_value.open.return_value = Response((snapshots/first['path']).read_bytes(),
                                                              first['resource_url'])
            self.assertEqual(self.invoke(through='acquire')[0], 2)
        self.assertEqual(list(outside.iterdir()), [])

    def test_already_promoted_job_survives_a_temporary_pointer_read_error(self):
        self.replay_sources()
        self.assertEqual(self.invoke()[0], 0)
        prior = (self.market/'runs/latest.json').read_bytes()
        pointer = self.market/'jobs/daily/candidate/latest.json'
        self.retry_after_unreadable_file(pointer)
        self.assertEqual((self.market/'runs/latest.json').read_bytes(), prior)

    def test_price_retry_cannot_record_a_changed_observation_time(self):
        import sqlite3
        from contextlib import closing
        self.replay_sources()
        self.assertEqual(self.invoke(through='prices')[0], 0)
        receipt = self.market/'jobs/daily/price-observation.json'
        saved = json.loads(receipt.read_bytes())
        saved['observed_at'] = '2021-01-01T12:01:02Z'
        save(receipt, saved)
        code, report = self.invoke(through='prices')
        self.assertEqual(code, 2)
        self.assertEqual(report['stage'], 'prices')
        with closing(sqlite3.connect(self.market/'prices.db')) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM market_price_observations').fetchone()[0], 1)

    def test_restored_stale_marker_cannot_hide_a_published_run(self):
        from local.bundle_audit import catalog
        self.replay_sources()
        self.interrupt_promotion('first')
        runs = self.market/'runs'
        marker, = runs.glob('.research-stage-manual-*')
        original = marker.read_bytes()
        self.assertEqual(self.invoke('first')[0], 0)
        self.assertEqual(self.invoke('second')[0], 0)
        marker.write_bytes(original)
        with self.assertRaisesRegex(ValueError, 'pending'):
            catalog(runs)

    def test_published_job_can_refresh_its_status_after_another_success(self):
        self.replay_sources()
        replace = os.replace
        latest = self.market/'runs/latest.json'
        report = self.market/'jobs/first/report.json'

        def fail_status(src, dest):
            if Path(dest) == report and latest.exists():
                raise OSError('final report unavailable')
            return replace(src, dest)

        with patch.object(os, 'replace', fail_status):
            code, ready = self.invoke('first')
        self.assertEqual((code, ready['status']), (0, 'ready'))
        first = json.loads(latest.read_bytes())['run']
        self.assertEqual(self.invoke('second')[0], 0)
        prior = latest.read_bytes()
        code, refreshed = self.invoke('first')
        self.assertEqual((code, refreshed['status']), (0, 'success'))
        self.assertEqual(refreshed['stages']['audit']['run'], first)
        self.assertEqual(refreshed['last_success'], json.loads(prior)['run'])
        self.assertEqual(latest.read_bytes(), prior)

    def test_changing_pending_report_during_catalog_scan_is_rejected(self):
        from local.bundle_audit import catalog
        from io import BytesIO
        self.replay_sources()
        self.assertEqual(self.invoke('first')[0], 0)
        self.interrupt_promotion('next')
        runs = self.market/'runs'
        marker, = runs.glob('.research-stage-manual-*')
        report = runs/json.loads(marker.read_bytes())['run']/'report.json'
        original = Path.open

        def change_after_open(path, *args, **kwargs):
            stream = original(path, *args, **kwargs)
            if path != report:
                return stream
            with stream:
                body = stream.read()
            with original(path, 'ab') as output:
                output.write(b' ')
            return BytesIO(body)

        with patch.object(Path, 'open', change_after_open):
            with self.assertRaisesRegex(ValueError, 'file_changed_during_audit'):
                catalog(runs)

    def test_stale_marker_without_a_run_is_also_checked_against_latest(self):
        from local.bundle_audit import catalog
        self.replay_sources()
        self.assertEqual(self.invoke('first')[0], 0)
        runs = self.market/'runs'
        stale = {**json.loads((runs/'latest.json').read_bytes()), 'run': '7'*32}
        save(runs/('.research-stage-manual-'+stale['run']), stale)
        with self.assertRaisesRegex(ValueError, 'pending'):
            catalog(runs)

    def test_calendar_replaced_while_its_evidence_is_being_checked(self):
        self.replay_sources()
        original = Path.open
        raw = self.base/'calendar.txt'
        replacement = json.loads(self.calendar.read_bytes())
        replacement['entries'][0]['days']['2020-01-02'] = 'closed'

        def replace_index(path, *args, **kwargs):
            if path == raw:
                save(self.calendar, replacement)
            return original(path, *args, **kwargs)

        with patch.object(Path, 'open', replace_index):
            code, report = self.invoke(through='calendar')
        self.assertEqual(code, 2)
        self.assertEqual(report['stage'], 'calendar')

    def test_download_receipt_pin_matches_the_bytes_actually_verified(self):
        from local.tests.test_official_collection import Response
        snapshots = self.online_financial_sources()
        first = json.loads((snapshots/'retrieval_manifest.json').read_bytes())['datasets'][0]
        folder = self.market/'jobs/daily/official'/first['dataset_id']
        receipt = folder/'retrieval_manifest.json'
        original = Path.open
        captured = []

        def change_receipt(path, *args, **kwargs):
            if path.suffix == '.csv' and path.is_relative_to(folder) and receipt.exists():
                captured.append(receipt.read_bytes())
                receipt.write_bytes(captured[-1] + b' ')
            return original(path, *args, **kwargs)

        with patch('local.collect_official.build_opener') as client, \
             patch('local.collect_official.now', return_value='2020-01-02T09:03:00Z'), \
             patch.object(Path, 'open', change_receipt):
            client.return_value.open.side_effect = [
                Response((snapshots/first['path']).read_bytes(), first['resource_url']), OSError('unavailable')]
            self.assertEqual(self.invoke(through='acquire')[0], 2)
        pin = json.loads((folder/'verified-receipt.json').read_bytes())
        self.assertEqual(pin['sha256'], hashlib.sha256(captured[0]).hexdigest())

    def test_normalized_input_swap_cannot_register_unverified_bytes(self):
        from io import BytesIO
        self.replay_sources()
        output = self.market/'jobs/daily/input.json'
        original = Path.open
        swaps = []

        def swap_input(path, *args, **kwargs):
            stream = original(path, *args, **kwargs)
            if path != output or swaps:
                return stream
            with stream:
                body = stream.read()
            swaps.append(True)
            with original(path, 'wb') as changed:
                changed.write(body + b' ')
            return BytesIO(body)

        with patch.object(Path, 'open', swap_input):
            code, result = self.invoke()
        self.assertTrue(swaps)
        self.assertEqual(code, 2)
        self.assertFalse((self.market/'ledger.db').exists())
        self.assertFalse((self.market/'runs/latest.json').exists())

    def test_second_semantic_job_reuses_only_matching_published_cache(self):
        from local.tests.test_research import Encoder
        self.replay_sources()
        self.plan.update(analysis='semantic')
        runs = self.market/'runs'
        with patch('local.semantic.load_encoder', return_value=Encoder()) as loader:
            for job, revision, encoded in [('first', '1', 1), ('again', '1', 0), ('different', '2', 1)]:
                self.plan['revision'] = revision * 40
                code, status = self.invoke(job)
                self.assertEqual(code, 0, status)
                report = json.loads((runs/status['last_success']/'report.json').read_bytes())
                self.assertEqual(report['analysis']['encoded'], encoded)
                self.assertEqual(report['analysis']['graph_reused'], encoded == 0)
        self.assertEqual(loader.call_count, 2)

    def test_normalization_uses_the_registry_verified_at_acquisition(self):
        from local.core import ROOT
        self.replay_sources()
        registry = self.base/'approved.json'
        reviewed = json.loads((ROOT/'local/official_datasets.json').read_bytes())
        save(registry, reviewed)
        self.plan['registry'] = str(registry)
        original = Path.open

        def replace_registry(path, *args, **kwargs):
            if path.name == 'retrieval_manifest.json':
                save(registry, [{**row, 'provider': 'changed'} for row in reviewed])
            return original(path, *args, **kwargs)

        with patch.object(Path, 'open', replace_registry):
            self.assertEqual(self.invoke(through='normalize')[0], 0)
        payload = json.loads((self.market/'jobs/daily/input.json').read_bytes())
        self.assertNotIn('changed', {s['provider'] for s in payload['sources']})

    def test_missing_verified_receipt_stops_before_refetching_that_source(self):
        from local.tests.test_official_collection import Response
        snapshots = self.online_financial_sources()
        first = json.loads((snapshots/'retrieval_manifest.json').read_bytes())['datasets'][0]
        with patch('local.collect_official.build_opener') as client, \
             patch('local.collect_official.now', return_value='2020-01-02T09:03:00Z'):
            client.return_value.open.side_effect = [
                Response((snapshots/first['path']).read_bytes(), first['resource_url']), OSError('unavailable')]
            self.assertEqual(self.invoke(through='acquire')[0], 2)
            index = self.market/'jobs/daily/verified-sources.json'
            saved = index.read_bytes()
            save(index, {})
            client.reset_mock()
            self.assertEqual(self.invoke(through='acquire')[0], 2)
            client.return_value.open.assert_not_called()
            index.write_bytes(saved)
            (self.market/'jobs/daily/official'/first['dataset_id']/'verified-receipt.json').unlink()
            client.reset_mock()
            self.assertEqual(self.invoke(through='acquire')[0], 2)
            client.return_value.open.assert_not_called()

    def test_holiday_skips_unreadable_unit_file_in_separate_source_directory(self):
        folder = self.base/'evidence'
        folder.mkdir()
        unit = folder/'unit.json'
        unit.write_bytes(b'{}')
        self.plan.update(trade_date='2020-01-01', unit_evidence=str(unit),
                         unit_evidence_sha256=hashlib.sha256(unit.read_bytes()).hexdigest())
        original = Path.open

        def unreadable(path, *args, **kwargs):
            if path == unit:
                raise PermissionError('temporarily unavailable')
            return original(path, *args, **kwargs)

        with patch.object(Path, 'open', unreadable):
            code, report = self.invoke()
        self.assertEqual(code, 0)
        self.assertEqual(report['stages']['normalize']['status'], 'skipped')

    def test_acquisition_rejects_noninteger_receipt_lengths_before_prices(self):
        self.replay_sources()
        manifest = Path(self.plan['financial_dir'])/'retrieval_manifest.json'
        document = json.loads(manifest.read_bytes())
        entry = document['datasets'][0]
        entry['bytes'] = float(entry['bytes'])
        save(manifest, document)
        self.plan['financial_manifest_sha256'] = hashlib.sha256(manifest.read_bytes()).hexdigest()
        code, report = self.invoke(through='acquire')
        self.assertEqual(code, 2)
        self.assertEqual(report['stages']['acquire']['failed_source'], entry['dataset_id'])

    def test_combined_receipt_failure_does_not_blame_the_last_successful_source(self):
        from local.tests.test_official_collection import Response
        snapshots = self.online_financial_sources()
        rows = json.loads((snapshots/'retrieval_manifest.json').read_bytes())['datasets']
        combined = self.market/'jobs/daily/official/retrieval_manifest.json'
        replace = os.replace

        def full(src, dest):
            if Path(dest) == combined:
                raise OSError('out of space')
            return replace(src, dest)

        with patch('local.collect_official.build_opener') as client, \
             patch('local.collect_official.now', return_value='2020-01-02T09:03:00Z'), \
             patch.object(os, 'replace', full):
            client.return_value.open.side_effect = [
                Response((snapshots/row['path']).read_bytes(), row['resource_url']) for row in rows]
            code, report = self.invoke(through='acquire')
        self.assertEqual(code, 2)
        failed = report['stages']['acquire']
        self.assertEqual(len(failed['sources']), 2)
        self.assertNotIn('failed_source', failed)
        self.assertEqual(failed['kind'], 'combined_receipt')

    def test_parent_index_parse_failure_cannot_replace_an_unresolved_attachment(self):
        from local.manual_update import main
        self.calendar.write_bytes(b'{')
        save(self.base/'plan.json', self.plan)
        with self.assertRaises(ValueError):
            main(['--root', str(self.root), '--plan', str(self.base/'plan.json'), '--job', 'daily'])
        self.assertFalse(self.market.exists())

    def test_replacing_the_pinned_registry_during_acquire_cannot_change_attribution(self):
        self.replay_sources()
        pinned = self.market/'jobs/daily/approved-registry.json'
        original = Path.open

        def change(path, *args, **kwargs):
            if path.name == 'retrieval_manifest.json':
                rows = json.loads(pinned.read_bytes())
                save(pinned, [{**row, 'provider': 'changed'} for row in rows])
            return original(path, *args, **kwargs)

        with patch.object(Path, 'open', change):
            code, report = self.invoke()
        self.assertEqual(code, 2)
        self.assertFalse((self.market/'ledger.db').exists())

    def test_missing_parent_index_does_not_replace_an_unresolved_attachment(self):
        from local.manual_update import main
        self.calendar.unlink()
        path = self.market/'jobs/daily/report.json'
        path.parent.mkdir(parents=True)
        path.write_bytes(b'unresolved attachment')
        save(self.base/'plan.json', self.plan)
        with self.assertRaisesRegex(ValueError, 'index'):
            main(['--root', str(self.root), '--plan', str(self.base/'plan.json'), '--job', 'daily'])
        self.assertEqual(path.read_bytes(), b'unresolved attachment')

    def test_normalization_reread_failure_identifies_the_damaged_csv(self):
        self.replay_sources()
        company = Path(self.plan['financial_dir'])/'twse_companies.csv'
        original = Path.open
        reads = []

        def change(path, *args, **kwargs):
            if path == company:
                reads.append(path)
                if len(reads) == 2:
                    with original(path, 'ab') as stream:
                        stream.write(b' ')
            return original(path, *args, **kwargs)

        with patch.object(Path, 'open', change):
            code, report = self.invoke()
        self.assertEqual(code, 2)
        self.assertEqual(report['stage'], 'normalize')
        self.assertEqual(report['stages']['normalize']['failed_source'], 'twse_companies')

    def test_missing_calendar_pin_cannot_reset_an_existing_research_job(self):
        self.replay_sources()
        self.assertEqual(self.invoke(through='research')[0], 0)
        (self.market/'jobs/daily/calendar.json').unlink()
        data = json.loads(self.calendar.read_bytes())
        data['entries'][0]['id'] = 'changed-interpretation'
        save(self.calendar, data)
        self.assertEqual(self.invoke()[0], 2)
        self.assertFalse((self.market/'runs/latest.json').exists())

    def check_verified_index(self, *, missing):
        from local.tests.test_official_collection import Response
        snapshots = self.online_financial_sources()
        rows = json.loads((snapshots/'retrieval_manifest.json').read_bytes())['datasets']
        with patch('local.collect_official.build_opener') as client, \
             patch('local.collect_official.now', return_value='2020-01-02T09:03:00Z'):
            client.return_value.open.side_effect = [
                Response((snapshots/row['path']).read_bytes(), row['resource_url']) for row in rows]
            self.assertEqual(self.invoke(through='acquire')[0], 0)
            path = self.market/'jobs/daily/verified-sources.json'
            data = json.loads(path.read_bytes())
            if missing:
                data.pop('twse_monthly_revenue')
            else:
                data['tpex_companies'] = data['twse_companies']
            save(path, data)
            code, report = self.invoke(through='acquire')
            self.assertEqual(code, 2)
            self.assertEqual(client.return_value.open.call_count, 2)
            return report['stages']['acquire']

    def test_complete_verified_index_cannot_lose_one_source(self):
        self.assertEqual(self.check_verified_index(missing=True)['failed_source'], 'twse_monthly_revenue')

    def test_verified_index_rejects_an_unrelated_market(self):
        self.assertEqual(self.check_verified_index(missing=False)['unexpected_sources'], ['tpex_companies'])

    def test_another_taipei_day_does_not_request_missing_financial_sources(self):
        self.online_financial_sources()
        with patch('local.collect_official.build_opener') as client, \
             patch('local.collect_official.now', return_value='2020-01-02T16:00:00Z'):
            client.return_value.open.side_effect = OSError('should not fetch')
            self.assertEqual(self.invoke(through='acquire')[0], 2)
            client.return_value.open.assert_not_called()

    def test_older_unobserved_job_cannot_insert_stale_prices_after_a_newer_success(self):
        self.replay_sources()
        self.assertEqual(self.invoke('first', 'normalize')[0], 0)
        original = self.plan.copy()
        second = self.base/'revision.csv'
        second.write_bytes(Path(original['price_file']).read_bytes().replace(b'11.50', b'11.60'))
        self.plan.update(price_file=str(second), price_sha256=hashlib.sha256(second.read_bytes()).hexdigest())
        self.assertEqual(self.invoke('second')[0], 0)
        latest = self.market/'prices/latest-twse.json'
        prior = latest.read_bytes()
        self.plan = original
        self.assertEqual(self.invoke('first', 'prices')[0], 2)
        self.assertEqual(latest.read_bytes(), prior)

    def test_disappearing_approved_registry_does_not_start_a_new_acquisition(self):
        self.replay_sources()
        self.assertEqual(self.invoke(through='acquire')[0], 0)
        (self.market/'jobs/daily/approved-registry.json').unlink()
        self.assertEqual(self.invoke(through='acquire')[0], 2)

    def test_altered_single_source_registry_is_rejected_before_request(self):
        self.online_financial_sources()
        registry = self.market/'jobs/daily/official/twse_companies/registry.json'
        replace = os.replace

        def change(src, dest):
            result = replace(src, dest)
            if Path(dest) == registry:
                row, = json.loads(registry.read_bytes())
                save(registry, [{**row, 'provider': 'other'}])
            return result

        with patch.object(os, 'replace', change), patch('local.collect_official.build_opener') as client, \
             patch('local.collect_official.now', return_value='2020-01-02T09:03:00Z'):
            client.return_value.open.side_effect = OSError('must not call')
            self.assertEqual(self.invoke(through='acquire')[0], 2)
            client.return_value.open.assert_not_called()

    def interrupt_price_commit(self):
        original = os.replace

        def stop(src, dest):
            result = original(src, dest)
            if Path(dest).name == 'price-observation.json':
                raise KeyboardInterrupt
            return result

        with patch.object(os, 'replace', stop), self.assertRaises(KeyboardInterrupt):
            self.invoke('first', 'prices')

    def test_proof_written_before_commit_does_not_authorize_late_price_insertion(self):
        self.replay_sources()
        db = self.market/'prices.db'
        self.interrupt_price_commit()
        self.assertFalse(db.exists())
        self.assertEqual(self.invoke('second')[0], 0)
        latest = self.market/'prices/latest-twse.json'
        prior = latest.read_bytes(), db.read_bytes()
        self.assertEqual(self.invoke('first', 'prices')[0], 2)
        self.assertEqual((latest.read_bytes(), db.read_bytes()), prior)

    def test_financial_server_retry_rechecks_the_acquisition_day(self):
        from urllib.error import HTTPError
        self.online_financial_sources()
        before = '2020-01-02T15:59:59Z'
        after = '2020-01-02T16:00:01Z'
        with patch('local.collect_official.build_opener') as client, \
             patch('local.collect_official.now', return_value=before) as clock, \
             patch('local.collect_official.time.sleep', side_effect=lambda delay: setattr(clock, 'return_value', after)):
            client.return_value.open.side_effect = [
                HTTPError('https://example.org', 503, 'busy', {}, None), OSError('late request')]
            self.assertEqual(self.invoke(through='acquire')[0], 2)
            self.assertEqual(client.return_value.open.call_count, 1)

    def test_replaced_valid_manifest_identifies_the_changed_source(self):
        self.replay_sources()
        self.assertEqual(self.invoke()[0], 0)
        output = self.market/'jobs/daily/input.json'
        original_bytes = output.read_bytes()
        receipt = Path(self.plan['financial_dir'])/'retrieval_manifest.json'
        data = json.loads(receipt.read_bytes())
        data['datasets'][1]['retrieved_at'] = '2020-01-02T10:00:00Z'
        original = Path.open
        reads = []

        def replace(path, *args, **kwargs):
            if path == receipt and 'w' not in str(args):
                reads.append(path)
                if len(reads) == 2:
                    save(receipt, data)
            return original(path, *args, **kwargs)

        with patch.object(Path, 'open', replace):
            code, report = self.invoke(through='normalize')
        self.assertEqual(code, 2)
        self.assertEqual(report['stages']['normalize']['failed_source'], 'twse_monthly_revenue')
        self.assertEqual(output.read_bytes(), original_bytes)

    def check_delayed_promotion(self, interrupt):
        from local.event_study import build
        from local.portable_backup import main
        from local.research_history import canonical, utc_now
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        self.assertEqual(self.invoke('next', 'research')[0], 0)
        if interrupt:
            self.interrupt_promotion('next')
        runs = self.market/'runs'
        when = utc_now()
        event = self.base/'event.json'
        original = build(runs, when)
        event.write_bytes(canonical(original))
        self.assertEqual(self.invoke('next')[0], 0)
        archive = self.base/'backup'
        self.assertEqual(main(['create', '--runs', str(runs), '--ledger', str(self.market/'ledger.db'),
                               '--prices-db', str(self.market/'prices.db'), '--price-snapshots', str(self.market/'prices'),
                               '--input', str(self.market/'jobs/prior/input.json'), '--raw', self.plan['financial_dir'],
                               '--event', str(event), '--output', str(archive)]), 0)
        self.assertEqual(main(['verify', '--bundle', str(archive)]), 0)
        self.assertEqual(build(runs, when)['inputs'], original['inputs'])

    def test_prior_event_survives_delayed_promotion(self):
        self.check_delayed_promotion(False)

    def test_prior_event_survives_resumed_promotion(self):
        self.check_delayed_promotion(True)

    def test_event_reader_does_not_snapshot_half_a_publication(self):
        from local.event_study import build
        from local.research_history import utc_now
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        runs = self.market/'runs'
        original = os.replace
        read = []

        def during_promotion(src, dest):
            if Path(dest) == runs/'latest.json':
                from local.research_archive import archive_snapshot
                with self.assertRaises(RuntimeError):
                    build(runs, utc_now())
                with self.assertRaises(RuntimeError):
                    archive_snapshot(runs)
                read.append(True)
            return original(src, dest)

        with patch.object(os, 'replace', during_promotion):
            self.assertEqual(self.invoke('next')[0], 0)
        self.assertEqual(read, [True])
        self.assertEqual(len(build(runs, utc_now())['inputs']), 2)

    def test_earlier_price_commit_invalidates_paused_candidate_with_incomplete_history(self):
        self.replay_sources()
        self.interrupt_price_commit()
        first = self.plan.copy()
        prices = self.base/'other-day.csv'
        raw = Path(self.plan['price_file']).read_bytes().replace(b'1090102', b'1090103')
        prices.write_bytes(raw)
        self.plan.update(trade_date='2020-01-03', price_file=str(prices), price_sha256=hashlib.sha256(raw).hexdigest())
        self.assertEqual(self.invoke('second', 'research')[0], 0)
        second = self.plan
        self.plan = first
        self.assertEqual(self.invoke('first', 'prices')[0], 0)
        self.plan = second
        code, report = self.invoke('second')
        self.assertEqual((code, report['stage']), (2, 'audit'))
        self.assertFalse((self.market/'runs/latest.json').exists())
        self.assertEqual(self.invoke('retry')[0], 0)

    def test_published_history_requires_both_databases_before_another_job(self):
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        pointer = self.market/'runs/latest.json'
        original = pointer.read_bytes()
        for name in ('ledger.db', 'prices.db'):
            db = self.market/name
            moved = db.rename(self.base/name)
            code, report = self.invoke('next')
            self.assertEqual((code, report['stage']), (2, 'preflight'))
            self.assertIn(name, report['stages']['preflight']['reason'])
            self.assertFalse(db.exists())
            self.assertEqual(pointer.read_bytes(), original)
            moved.rename(db)
        self.assertEqual(self.invoke('next')[0], 0)

    def test_lost_pending_marker_cannot_publish_an_interrupted_run(self):
        from local.bundle_audit import catalog
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        runs = self.market/'runs'
        prior = (runs/'latest.json').read_bytes()
        self.interrupt_promotion('next')
        marker, = runs.glob('.research-stage-manual-*')
        from local.research_compare import main as compare
        interrupted = json.loads(marker.read_bytes())['run']
        args = ['--root', str(runs), '--before', json.loads(prior)['run'], '--after', interrupted]
        moved = marker.rename(self.base/'marker')
        with self.assertRaisesRegex(ValueError, 'unpublished'):
            compare(args)
        with self.assertRaisesRegex(ValueError, 'unpublished'):
            catalog(runs)
        self.assertEqual(self.invoke('next')[0], 2)
        self.assertEqual((runs/'latest.json').read_bytes(), prior)
        moved.rename(marker)
        self.assertEqual(self.invoke('next')[0], 0)
        compare(args)

    def test_damaged_normalization_output_cannot_supply_the_expected_hash(self):
        self.replay_sources()
        original = os.replace

        def change(src, dest):
            result = original(src, dest)
            if Path(dest).name == 'normalizing.json':
                payload = json.loads(Path(dest).read_bytes())
                payload['financial_metrics'][0]['value'] = 101
                save(Path(dest), payload)
            return result

        with patch.object(os, 'replace', change):
            code, report = self.invoke()
        self.assertEqual((code, report['stage']), (2, 'normalize'))
        self.assertFalse((self.market/'jobs/daily/input.json').exists())
        self.assertFalse((self.market/'ledger.db').exists())

    def test_history_preview_does_not_charge_for_a_pending_version(self):
        from local.research_archive import ASSETS, HISTORY_ASSETS, archive_snapshot
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        runs = self.market/'runs'
        assets = self.base/'assets'
        for name in ASSETS | HISTORY_ASSETS:
            path = assets/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        files, bundles = archive_snapshot(runs, root=assets)
        budget = sum(len(body) for path, (body, _) in files.items() if not path.startswith('/data/')) + 64
        self.interrupt_promotion('next')
        _, visible = archive_snapshot(runs, root=assets, max_preview_bytes=budget)
        self.assertEqual(set(bundles), set(visible))

    def test_first_receipt_must_match_the_actual_download_time(self):
        from local.tests.test_official_collection import Response
        snapshots = self.online_financial_sources()
        rows = json.loads((snapshots/'retrieval_manifest.json').read_bytes())['datasets']
        original = os.replace

        def change(src, dest):
            result = original(src, dest)
            path = Path(dest)
            if path.name == 'retrieval_manifest.json' and path.parent.name == 'twse_monthly_revenue':
                data = json.loads(path.read_bytes())
                data['datasets'][0]['retrieved_at'] = '2020-01-02T08:00:00Z'
                save(path, data)
            return result

        with patch('local.collect_official.build_opener') as client, \
             patch('local.collect_official.now', return_value='2020-01-02T09:03:00Z'), \
             patch.object(os, 'replace', change):
            client.return_value.open.side_effect = [
                Response((snapshots/row['path']).read_bytes(), row['resource_url']) for row in rows]
            code, report = self.invoke(through='acquire')
            self.assertEqual(code, 2)
            self.assertEqual(report['stages']['acquire']['failed_source'], 'twse_monthly_revenue')

    def test_previous_run_on_pointer_must_match_latest_manual_report(self):
        from local.bundle_audit import catalog
        self.replay_sources()
        self.assertEqual(self.invoke('prior')[0], 0)
        self.assertEqual(self.invoke('next')[0], 0)
        runs = self.market/'runs'
        pointer = runs/'latest.json'
        save(pointer, {**json.loads(pointer.read_bytes()), 'previous_run': None})
        with self.assertRaisesRegex(ValueError, 'predecessor'):
            catalog(runs)

    def test_other_pending_job_reports_the_verifiable_last_success(self):
        self.replay_sources()
        code, prior = self.invoke('prior')
        self.assertEqual(code, 0)
        self.interrupt_promotion('next')
        code, report = self.invoke('other')
        self.assertEqual(code, 2)
        self.assertEqual(report['last_success'], prior['last_success'])
