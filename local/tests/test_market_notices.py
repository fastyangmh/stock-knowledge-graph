"""Synthetic explicit price notices, using private CLI, raw bytes and SQLite."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from local.market_graph import read_prices
from local.market_prices import ingest, main, normalize
from local.research_history import canonical
from test_market_graph import CSV, DAY
from test_research_history import T1, T2, T3

T4 = '2020-01-05T08:00:00+00:00'
T5 = '2020-01-06T08:00:00+00:00'
FIXED = CSV.replace(b'11.00,1000', b'11.50,1000')


def sha(body):
    return hashlib.sha256(body).hexdigest()


class MarketNoticeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.db, self.raw = self.root/'prices.db', self.root/'prices'
        ingest(CSV, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
               observed_at=T1, acquisition='local_file_unverified')

    def notice(self, action='correct', *, published=T2, target=CSV, replacement=FIXED, parent=None, symbol='1000'):
        evidence = f'Synthetic exchange notice {action} {symbol} {DAY} {published}'.encode()
        (self.root/'notice.txt').write_bytes(evidence)
        return dict(schema_version='market-notice-1.0', action=action, market='twse',
                    source_id='twse_daily_11549', symbol=symbol, trade_date=DAY,
                    published_at=published, effective_at=published, observed_at=published,
                    target_raw_sha256=sha(target), parent_notice_sha256=parent,
                    target_record_sha256=sha(canonical(normalize(target, 'twse', [symbol], DAY, T1)['records'][0])),
                    replacement_raw_sha256=sha(replacement) if replacement else None,
                    evidence_url='https://www.twse.com.tw/zh/notice/example',
                    evidence_sha256=sha(evidence), locator='Synthetic notice, line 1')

    def register(self, notice, *, recorded=T3, replacement=FIXED, symbol='1000'):
        path = self.root/'notice.json'
        path.write_text(json.dumps(notice))
        args = ['--market', 'twse', '--symbols', symbol, '--expected-date', DAY,
                '--notice', str(path), '--notice-evidence', str(self.root/'notice.txt'),
                '--db', str(self.db), '--output', str(self.raw)]
        if replacement is not None:
            path = self.root/'replacement.csv'
            path.write_bytes(replacement)
            args.extend(['--input', str(path)])
        with patch('local.market_notices.utc_now', side_effect=recorded if callable(recorded) else lambda: recorded):
            main(args)

    def read(self, cutoff):
        return read_prices(self.db, 'twse', ['1000'], DAY, cutoff, self.raw)

    def test_alert_quality_distinguishes_pending_and_effective_withdrawal(self):
        from local.alert_quality import build

        notice = self.notice('withdraw', replacement=None)
        notice['effective_at'] = T5
        self.register(notice, replacement=None)
        pending = self.audited(T4)
        effective = self.audited(T5)
        report = build(self.root/'runs', T5)
        for bundle, state in ((pending, 'pending_effective'), (effective, 'withdrawn')):
            entry, = report['inputs'][bundle.report['run']]['revision_notices']
            self.assertEqual(entry['notice_sha256'], sha(canonical(notice)))
            self.assertEqual(entry['status'], state)
        counts = report['rules']['price_change']['saved']
        self.assertEqual(counts['reasons']['target_price_missing_at_cutoff'], 1)
        self.assertEqual(counts['unavailable'], 2)

    def test_alert_quality_separates_legacy_runs_without_price_basis(self):
        from local.alert_quality import build

        prior = CSV.replace(b'20200102', b'20200101')
        ingest(prior, 'twse', ['1000'], '2020-01-01', db=self.db, output=self.raw,
               observed_at=T1, acquisition='local_file_unverified')
        markers = [None, "", "unknown", "unspecified", " UNKNOWN ", "no_period", "no_config", "no_market"] * 2
        older = [self.audited(T1) for _ in markers]
        self.audited(T5)
        for marker, bundle in zip(markers, older):
            report, manifest = bundle.report, bundle.manifest
            path = self.root/'runs'/report['run']
            report.pop('research_facts')
            report['quality'].pop('market_observation_policy')
            (path/'research-facts.json').unlink()
            stock = bundle.alerts['stocks']['TW:1000']
            price = stock['categories']['price_volume'][0]
            if marker == "no_market":
                for row in price["evidence"]:
                    row.pop("market")
            elif marker == "no_period":
                price.pop("target_period")
            elif marker == "no_config":
                stock["config"].pop("price_change_pct")
                report["research_alerts"]["config"].pop("price_change_pct")
            else:
                for row in price['evidence']:
                    if marker is None:
                        row.pop('price_basis')
                    else:
                        row['price_basis'] = marker
            for checks in stock['categories'].values():
                for check in checks:
                    check.pop('id')
                    check['id'] = sha(canonical([stock['schema_version'], stock['stock_id'], stock['known_at'],
                                                 stock['config'], check]))
            graph = bundle.graphs['TW:1000']
            graph['research_alerts'] = stock
            (path/'alerts.json').write_bytes(canonical(bundle.alerts))
            report['research_alerts']['sha256'] = sha(canonical(bundle.alerts))
            entry, = manifest['stocks']
            (path/entry['path']).write_bytes(canonical(graph))
            entry['sha256'] = sha(canonical(graph))
            (path/'data/manifest.json').write_bytes(canonical(manifest))
            report['manifest_sha256'] = sha(canonical(manifest))
            (path/'report.json').write_bytes(canonical(report))
        report = build(self.root/'runs', T4)
        self.assertEqual(report['rules']['price_change']['first_saved']['evaluable'], len(markers))
        self.assertEqual(report['rules']['volume_ratio']['first_saved']['total'], 1)
        prices = [row for row in report['cases'] if row['rule_id'] == 'price_change']
        self.assertTrue(all(len(row['captures']) == 1 for row in prices))
        windows = [row['captures'][0]['price_context'] for row in prices
                   if row['definition']['sources'][0]['market'] is None]
        self.assertEqual(len(windows), 2)
        for window in windows:
            self.assertIn("price_window_or_market_unavailable", window["warnings"])
            self.assertEqual(window["calendar_status_counts"], {"unknown": 2})

    def test_correction_visible_only_after_actual_local_registration(self):
        notice = self.notice()
        self.register(notice)
        self.register(notice, recorded=T4)
        self.assertEqual(self.read(T2)[0]['record']['close'], '11.00')
        current = self.read(T3)[0]
        self.assertEqual((current['record']['close'], current['recorded_at']), ('11.50', T3))
        self.assertEqual(current['raw_sha256'], sha(FIXED))

    def test_cutoff_cli_shows_pending_withdrawal_then_its_activation(self):
        from contextlib import redirect_stdout
        from io import StringIO
        notice = self.notice('withdraw', replacement=None)
        notice['effective_at'] = T5
        self.register(notice, replacement=None)
        def inspect(known):
            stream = StringIO()
            with redirect_stdout(stream):
                main(['--market', 'twse', '--symbols', '1000', '--expected-date', DAY,
                      '--known-at', known, '--db', str(self.db), '--output', str(self.raw)])
            return json.loads(stream.getvalue())
        early = inspect(T2)
        self.assertEqual(early['notices'], [])
        pending = inspect(T4)
        self.assertEqual(pending['notices'][0]['status'], 'pending_effective')
        self.assertEqual(pending['observations'][0]['record']['close'], '11.00')
        late = inspect(T5)
        self.assertEqual(late['notices'][0]['status'], 'withdrawn')
        self.assertEqual(late['observations'], [])

    def test_withdrawal_and_republication_audited_without_rewriting_first_saved_event(self):
        from local.bundle_audit import audit_bundle
        from local.event_study import analyze
        prior_day = '2020-01-01'
        prior = CSV.replace(b'20200102', b'20200101').replace(b'11.00,1000', b'9.00,1000')
        ingest(prior, 'twse', ['1000'], prior_day, db=self.db, output=self.raw,
               observed_at=T1, acquisition='local_file_unverified')
        first = self.audited(T1)
        correction = self.notice()
        self.register(correction, recorded=T2)
        second = self.audited(T2)
        ck = sha(canonical(correction))
        price = next(f for f in second.facts['facts'] if f.get('trade_date') == DAY)
        self.assertEqual((price['notice_sha256'], price['recorded_at'], price['recorded_at_status']), (ck, T2, 'known'))
        withdrawal = self.notice('withdraw', target=FIXED, replacement=None, parent=ck, published=T3)
        self.register(withdrawal, recorded=T3, replacement=None)
        third = self.audited(T3)
        self.assertFalse(any(f.get('trade_date') == DAY for f in third.facts['facts']))
        self.assertEqual(third.report['counts']['market_nodes'], 0)
        for result in third.alerts['stocks']['TW:1000']['categories']['price_volume']:
            self.assertEqual(result['reason'], 'target_price_missing_at_cutoff')
        self.assertEqual(third.report['quality']['market_notices'][-1]['notice']['action'], 'withdraw')
        # An ordinary later retrieval of the old file cannot restore a withdrawn quote.
        ingest(CSV, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
               observed_at=T4, acquisition='local_file_unverified')
        self.assertEqual(self.read(T4), [])
        republish = self.notice('republish', target=FIXED, parent=sha(canonical(withdrawal)), published=T4)
        self.register(republish, recorded=T5)
        fourth = self.audited(T5)
        self.assertEqual(next(f for f in fourth.facts['facts'] if f.get('trade_date') == DAY)['close'], '11.50')
        old = audit_bundle(self.root/'runs', first.report['run'])
        self.assertEqual(old.report_sha256, first.report_sha256)
        report = analyze([first, second, third, fourth], T5)
        notices = [entry['market_notices'] for entry in report['inputs']]
        self.assertEqual([len(row) for row in notices], [0, 1, 2, 3])
        self.assertEqual([n['action'] for n in notices[-1]], ['correct', 'withdraw', 'republish'])
        self.assertTrue(all(n['effective_by_run_cutoff'] for n in notices[-1]))
        self.assertEqual(notices[1][0]['notice_sha256'], ck)
        events = report['categories']['price_volume']['events']
        self.assertEqual([(e['baseline']['market']['close'], e['baseline']['market']['raw_sha256']) for e in events],
                         [('11.00', sha(CSV))])

    def audited(self, cutoff, symbols=('1000',)):
        from local.bundle_audit import audit_bundle
        from local.research import run
        from test_research_history import payload
        (self.root/'input.json').write_bytes(canonical(payload()))
        with patch('local.research.utc_now', return_value=cutoff), patch('local.research_history.utc_now', return_value=cutoff):
            report = run(self.root/'input.json', list(symbols), history_db=self.root/'history.db',
                         output_root=self.root/'runs', known_at=cutoff, alerts=True,
                         prices_db=self.db, price_snapshots=self.raw, trade_date=DAY)
        return audit_bundle(self.root/'runs', report['run'])

    def test_rehashed_graph_alert_and_acquisition_must_match_replacement_evidence(self):
        from copy import deepcopy
        from local.bundle_audit import audit_bundle
        self.register(self.notice())
        original = self.audited(T3)
        sid = 'TW:1000'
        path = self.root/'runs'/original.report['run']
        for part, field, value in [
                ('graph', 'high', '11.99'), ('graph', 'price_unit', 'invented'),
                ('graph', 'recorded_at', T1), ('check', 'reason', 'target_price_missing_at_cutoff'), ('alert', 'volume_unit', 'invented'),
                ('alert', 'available_at', T1), ('fact', 'acquisition', 'https_download')]:
            with self.subTest(part=part, field=field):
                report, manifest = deepcopy(original.report), deepcopy(original.manifest)
                facts, alerts, graph = deepcopy(original.facts), deepcopy(original.alerts), deepcopy(original.graphs[sid])
                ref = alerts['stocks'][sid]['categories']['price_volume'][0]
                node = next(n for n in graph['nodes'] if n['type'] == 'market_price')
                fact = next(f for f in facts['facts'] if f['kind'] == 'market_price')
                if part == 'graph':
                    node[field] = value
                elif part == 'check':
                    ref[field] = value
                elif part == 'alert':
                    ref['evidence'][0][field] = value
                else:
                    fact[field] = node[field] = report['market_observations'][0][field] = value
                    for check in alerts['stocks'][sid]['categories']['price_volume']:
                        check['evidence'][0][field] = value
                for check in alerts['stocks'][sid]['categories']['price_volume']:
                    check.pop('id')
                    check['id'] = sha(canonical([alerts['schema_version'], sid, report['known_at'],
                                                 alerts['stocks'][sid]['config'], check]))
                graph['research_alerts'] = alerts['stocks'][sid]
                for filename, obj in [('alerts.json', alerts), ('research-facts.json', facts),
                                      (manifest['stocks'][0]['path'], graph)]:
                    (path/filename).write_bytes(canonical(obj))
                report['research_facts'].update(sha256=sha(canonical(facts)), size_bytes=len(canonical(facts)))
                report['research_alerts']['sha256'] = sha(canonical(alerts))
                manifest['stocks'][0]['sha256'] = sha(canonical(graph))
                (path/'data/manifest.json').write_bytes(canonical(manifest))
                report['manifest_sha256'] = sha(canonical(manifest))
                (path/'report.json').write_bytes(canonical(report))
                with self.assertRaisesRegex(ValueError, 'market notice'):
                    audit_bundle(self.root/'runs', report['run'])

    def test_standalone_alert_history_uses_previous_eligible_dates_after_withdrawal(self):
        from local.alert_inputs import load_price_history
        for day in ('2019-12-31', '2020-01-01', '2020-01-03'):
            row = CSV.replace(b'20200102', day.replace('-', '').encode())
            ingest(row, 'twse', ['1000'], day, db=self.db, output=self.raw,
                   observed_at=T2, acquisition='local_file_unverified')
        self.register(self.notice('withdraw', replacement=None), replacement=None)
        history = load_price_history(self.db, 'twse', ['1000'], '2020-01-03', T4,
                                     self.raw, {'volume_window': 2})
        self.assertEqual([row['record']['trade_date'] for row in history['TW:1000']],
                         ['2019-12-31', '2020-01-01', '2020-01-03'])

    def test_late_duplicate_leaves_distinct_revision_eligible_for_its_notice(self):
        for body, when in [(FIXED, T2), (CSV, T3)]:
            ingest(body, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
                   observed_at=when, acquisition='local_file_unverified')
        self.assertEqual([self.read(t)[0]['raw_sha256'] for t in (T1, T2, T3)],
                         [sha(CSV), sha(FIXED), sha(FIXED)])
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.register(self.notice(published=T3, target=CSV), recorded=T4)
        self.register(self.notice('withdraw', published=T3, target=FIXED, replacement=None),
                      recorded=T4, replacement=None)
        self.assertEqual(self.read(T4), [])

    def test_same_raw_retrieved_after_notice_observation_can_still_be_targeted(self):
        ingest(CSV, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
               observed_at=T3, acquisition='local_file_unverified')
        self.register(self.notice(published=T2), recorded=T4)
        self.assertEqual(self.read(T4)[0]['raw_sha256'], sha(FIXED))

    def test_pending_notice_keeps_ordinary_update_until_activation_in_audited_research(self):
        notice = self.notice()
        notice['effective_at'] = T5
        self.register(notice)
        update = CSV.replace(b'11.00,1000', b'11.25,1000')
        ingest(update, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
               observed_at=T4, acquisition='https_download')
        for when, close in [(T3, '11.00'), (T4, '11.25'), (T5, '11.50')]:
            with self.subTest(when=when):
                self.assertEqual(self.read(when)[0]['record']['close'], close)
                bundle = self.audited(when)
                fact, = (f for f in bundle.facts['facts'] if f['kind'] == 'market_price')
                self.assertEqual(fact['close'], close)

    def rehash(self, bundle):
        path = self.root/'runs'/bundle.report['run']
        body = canonical(bundle.facts)
        (path/'research-facts.json').write_bytes(body)
        bundle.report['research_facts'].update(sha256=sha(body), size_bytes=len(body))
        (path/'report.json').write_bytes(canonical(bundle.report))

    def test_pending_observation_must_match_ordinary_record_even_after_rehash(self):
        from local.bundle_audit import audit_bundle
        notice = self.notice('withdraw', replacement=None)
        notice['effective_at'] = T5
        self.register(notice, replacement=None)
        update = CSV.replace(b'11.00,1000', b'11.25,1000')
        ingest(update, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
               observed_at=T4, acquisition='https_download')
        bundle = self.audited(T4)
        fact = next(f for f in bundle.facts['facts'] if f['kind'] == 'market_price')
        fact['high'] = '11.99'
        self.rehash(bundle)
        with self.assertRaisesRegex(ValueError, 'pending market notice'):
            audit_bundle(self.root/'runs', bundle.report['run'])

    def test_each_selected_quote_needs_a_fact_or_its_own_effective_withdrawal(self):
        from local.bundle_audit import audit_bundle
        self.register(self.notice())
        other = CSV.replace(b'1000,Synthetic', b'1001,Synthetic')
        ingest(other, 'twse', ['1001'], DAY, db=self.db, output=self.raw,
               observed_at=T1, acquisition='local_file_unverified')
        withdrawal = self.notice('withdraw', symbol='1001', target=other, replacement=None)
        self.register(withdrawal, replacement=None, symbol='1001')
        bundle = self.audited(T3, ['1000', '1001'])
        notices = [n for n in bundle.facts['market_notices'] if n['notice']['symbol'] == '1000']
        bundle.facts['market_notices'] = bundle.report['quality']['market_notices'] = notices
        self.rehash(bundle)
        with self.assertRaisesRegex(ValueError, 'coverage'):
            audit_bundle(self.root/'runs', bundle.report['run'])

    def test_rehashed_bundle_cannot_change_a_replacement_ohlc(self):
        from local.bundle_audit import audit_bundle
        self.register(self.notice())
        bundle = self.audited(T3)
        next(f for f in bundle.facts['facts'] if f['kind'] == 'market_price')['close'] = '10.50'
        self.rehash(bundle)
        with self.assertRaisesRegex(ValueError, 'market notice'):
            audit_bundle(self.root/'runs', bundle.report['run'])

    def test_relocated_backup_preserves_withdrawal_and_ordinary_latest_view(self):
        import shutil
        import sqlite3
        from contextlib import closing
        self.register(self.notice('withdraw', replacement=None), replacement=None)
        restored_db, restored_raw = self.root/'restored.db', self.root/'restored-raw'
        with closing(sqlite3.connect(self.db)) as source, closing(sqlite3.connect(restored_db)) as copy:
            source.backup(copy)
            saved, = copy.execute("SELECT raw_sha256 FROM market_prices_latest").fetchone()
            self.assertEqual(saved, sha(CSV))
        shutil.copytree(self.raw, restored_raw)
        self.assertEqual(read_prices(restored_db, 'twse', ['1000'], DAY, T2, restored_raw)[0]['raw_sha256'], sha(CSV))
        self.assertEqual(read_prices(restored_db, 'twse', ['1000'], DAY, T4, restored_raw), [])

    def test_registration_counts_new_row_record_and_replacement_toward_replay(self):
        notice = self.notice()
        evidence_path = self.raw/notice['source_id']/'notices'/(notice['evidence_sha256']+'.bin')
        raw_without_replacement = len(CSV) + (self.root/'notice.txt').stat().st_size
        for policy, limit in [('MAX_HISTORY_ROWS', 1), ('MAX_HISTORY_RECORD_BYTES', 1500),
                              ('MAX_HISTORY_RAW_BYTES', raw_without_replacement)]:
            with self.subTest(policy=policy), patch('local.market_graph.' + policy, limit):
                with self.assertRaisesRegex(ValueError, 'work budget'):
                    self.register(notice)
                self.assertFalse(evidence_path.exists())
                self.assertEqual(self.read(T3)[0]['record']['close'], '11.00')
        self.register(notice)
        self.register(notice, recorded=T4)
        self.assertEqual(self.read(T4)[0]['notice_sha256'], sha(canonical(notice)))

    def test_default_replay_budget_is_checked_before_saving_seventh_large_notice(self):
        from datetime import datetime, timedelta
        from contextlib import redirect_stdout
        import io
        parent, target = None, CSV
        bulletin = b'X' * 19_400_000
        with redirect_stdout(io.StringIO()):
            for index in range(7):
                when = (datetime.fromisoformat(T2) + timedelta(days=index)).isoformat()
                evidence = bytes([65 + index]) + bulletin
                notice = self.notice(published=when, parent=parent, target=target)
                notice['evidence_sha256'] = sha(evidence)
                (self.root/'notice.txt').write_bytes(evidence)
                if index < 6:
                    self.register(notice, recorded=when)
                    parent, target = sha(canonical(notice)), FIXED
                    last = notice
                else:
                    for _ in range(2):
                        with self.assertRaisesRegex(ValueError, 'raw_bytes'):
                            self.register(notice, recorded=when)
                    self.assertFalse((self.raw/notice['source_id']/'notices'/(sha(evidence)+'.bin')).exists())
            (self.root/'notice.txt').write_bytes(b'F' + bulletin)
            self.register(last, recorded=when)
            self.assertEqual(self.read(when)[0]['notice_sha256'], parent)

    def test_original_notice_cannot_be_the_ordinary_csv_even_if_its_hash_matches(self):
        notice = self.notice('withdraw', replacement=None)
        notice['evidence_sha256'] = sha(CSV)
        (self.root/'notice.txt').write_bytes(CSV)
        with self.assertRaisesRegex(ValueError, 'notice evidence'):
            self.register(notice, replacement=None)
        self.assertEqual(self.read(T4)[0]['record']['close'], '11.00')

    def test_scope_evidence_and_same_publication_conflicts_leave_previous_success(self):
        first = self.notice()
        self.register(first)
        parent = sha(canonical(first))
        previous = (self.raw/'latest-twse.json').read_bytes()
        for field, value in [('market', 'tpex'), ('source_id', 'tpex_daily_11371'), ('symbol', '2000'),
                             ('trade_date', '2020-01-01'), ('target_raw_sha256', sha(CSV)),
                             ('target_record_sha256', 'a'*64), ('parent_notice_sha256', None),
                             ('evidence_sha256', 'f'*64), ('evidence_url', 'https://www.tpex.org.tw/notice'),
                             ('published_at', T2)]:
            with self.subTest(field=field):
                notice = self.notice('withdraw', target=FIXED, replacement=None, published=T3, parent=parent)
                notice[field] = value
                with self.assertRaises(ValueError):
                    self.register(notice, recorded=T4, replacement=None)
        new = self.notice(published=T4, parent=parent, target=FIXED, replacement=CSV)
        with self.assertRaisesRegex(ValueError, 'replacement checksum'):
            self.register(new, recorded=T5, replacement=FIXED)
        self.assertEqual(self.read(T5)[0]['raw_sha256'], sha(FIXED))
        self.assertEqual((self.raw/'latest-twse.json').read_bytes(), previous)
        late = CSV.replace(b'1000,Synthetic', b'1001,Synthetic')
        ingest(late, 'twse', ['1001'], DAY, db=self.db, output=self.raw,
               observed_at=T5, acquisition='local_file_unverified')
        self.assertEqual(self.read(T5)[0]['raw_sha256'], sha(FIXED))

    def test_corrected_report_cannot_identify_the_original_as_the_selected_quote(self):
        from local.bundle_audit import audit_bundle
        self.register(self.notice())
        report = self.audited(T3).report
        report['market_observations'][0]['raw_sha256'] = sha(CSV)
        path = self.root/'runs'/report['run']
        (path/'report.json').write_bytes(canonical(report))
        with self.assertRaisesRegex(ValueError, 'market notice'):
            audit_bundle(self.root/'runs', report['run'])

    def test_tpex_uses_its_own_columns_origin_and_key(self):
        from local.market_prices import FEEDS
        from contextlib import redirect_stdout
        import io
        feed = 'tpex'
        row = CSV.splitlines(keepends=True)[1]
        original = (','.join(FEEDS[feed]['columns'])+'\n').encode()+row
        fixed = original.replace(b'11.00,1000', b'11.50,1000')
        ingest(original, feed, ['1000'], DAY, db=self.db, output=self.raw,
               observed_at=T1, acquisition='local_file_unverified')
        notice = self.notice()
        notice.update(source_id='tpex_daily_11371', market=feed, evidence_url='https://www.tpex.org.tw/notice/example',
                      target_raw_sha256=sha(original), replacement_raw_sha256=sha(fixed),
                      target_record_sha256=sha(canonical(normalize(original, feed, ['1000'], DAY, T1)['records'][0])))
        manifest = self.root/'tpex.json'
        manifest.write_bytes(canonical(notice))
        raw = self.root/'tpex.csv'
        raw.write_bytes(fixed)
        with patch('local.market_notices.utc_now', return_value=T3), redirect_stdout(io.StringIO()):
            main(['--market', feed, '--symbols', '1000', '--expected-date', DAY, '--notice', str(manifest),
                  '--notice-evidence', str(self.root/'notice.txt'), '--input', str(raw),
                  '--db', str(self.db), '--output', str(self.raw)])
        item = read_prices(self.db, feed, ['1000'], DAY, T3, self.raw)[0]
        self.assertEqual((item['source']['source_id'], item['record']['close']), ('tpex_daily_11371', '11.50'))
        self.assertEqual(self.read(T3)[0]['record']['close'], '11.00')
        (self.raw/'tpex_daily_11371'/'notices'/(notice['evidence_sha256']+'.bin')).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'evidence checksum'):
            read_prices(self.db, feed, ['1000'], DAY, T3, self.raw)
        self.assertEqual(read_prices(self.db, feed, ['1000'], DAY, T1, self.raw)[0]['record']['close'], '11.00')

    def archive(self):
        from local.portable_backup import main as backup
        return backup(['create', '--ledger', str(self.root/'history.db'),
                       '--runs', str(self.root/'runs'), '--input', str(self.root/'input.json'),
                       '--prices-db', str(self.db), '--price-snapshots', str(self.raw),
                       '--output', str(self.root/'archive')])

    def test_backup_requires_notice_originals_even_after_the_last_run(self):
        self.audited(T1)
        notice = self.notice()
        self.register(notice)
        evidence = self.raw/notice['source_id']/'notices'/(notice['evidence_sha256']+'.bin')
        evidence.write_bytes(b'corrupt')
        with self.assertRaises(SystemExit):
            self.archive()
        self.assertFalse((self.root/'archive').exists())

    def test_backup_rejects_lost_withdrawal_even_with_no_remaining_price_facts(self):
        import sqlite3
        from contextlib import closing
        self.register(self.notice('withdraw', replacement=None), replacement=None)
        self.audited(T3)
        # A different source history could also select no quote. Its evidence must agree.
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute('DELETE FROM market_price_notices')
            conn.execute('DELETE FROM market_price_observations')
        with self.assertRaises(SystemExit):
            self.archive()
        self.assertFalse((self.root/'archive').exists())

    def test_portable_archive_restores_all_quote_states(self):
        from local.portable_backup import main as backup
        from local.bundle_audit import catalog
        self.audited(T1)
        correction = self.notice()
        self.register(correction)
        self.audited(T3)
        self.register(self.notice('withdraw', target=FIXED, replacement=None, published=T4,
                                  parent=sha(canonical(correction))), recorded=T4, replacement=None)
        self.audited(T4)
        self.assertEqual(self.archive(), 0)
        restored = self.root/'restored'
        backup(['restore', '--bundle', str(self.root/'archive'), '--destination', str(restored)])
        _, runs = catalog(restored/'runs')
        self.assertEqual(len(runs), 3)
        for when, expected in [(T1, ['11.00']), (T3, ['11.50']), (T4, [])]:
            prices = read_prices(restored/'prices.db', 'twse', ['1000'], DAY, when, restored/'prices')
            self.assertEqual([item['record']['close'] for item in prices], expected)

    def test_news_index_cannot_serve_as_an_exchange_notice(self):
        notice = self.notice()
        notice['evidence_url'] = 'https://www.twse.com.tw/news/newsList?response=open_data'
        with self.assertRaisesRegex(ValueError, 'news'):
            self.register(notice)
        self.assertEqual(self.read(T3)[0]['raw_sha256'], sha(CSV))

    def register_news(self):
        from local.research import run
        from local.news_index import project
        self.audited(T1)
        body = ('標題,連結,日期\n合成,https://www.twse.com.tw/zh/about/news/news/content.html?'
                + 'a'*32 + ',1090102\n').encode()
        receipt = dict(id=11546, catalog='https://data.gov.tw/dataset/11546',
                       url='https://www.twse.com.tw/news/newsList?response=open_data',
                       status='200', exit=0, error='', mime='text/csv', started_at=T2, received_at=T2,
                       bytes=len(body), sha256=sha(body))
        index = self.root/'news.json'
        index.write_bytes(canonical(project(canonical([receipt]), body, 11546)))
        run(index, ['1000'], history_db=self.root/'history.db', output_root=self.root/'runs')
        return body

    def test_withdrawn_quote_cannot_use_a_registered_news_file_as_its_notice(self):
        body = self.register_news()
        notice = self.notice('withdraw', replacement=None)
        notice['evidence_sha256'] = sha(body)
        (self.root/'notice.txt').write_bytes(body)
        self.register(notice, replacement=None)
        with self.assertRaisesRegex(ValueError, 'news'):
            self.audited(T3)

    def test_replacement_cannot_change_one_fields_trading_scope(self):
        from test_market_unit_review import definition
        self.db = self.root/'reviewed.db'
        self.raw = self.root/'reviewed'
        reviewed = ingest(CSV, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
                          observed_at='2020-01-02T10:00:00Z', acquisition='local_file_unverified',
                          unit_review=definition(CSV))
        notice = self.notice()
        notice['target_record_sha256'] = sha(canonical(reviewed['records'][0]))
        notice['replacement_unit_review'] = dict(definition(FIXED), field_scopes={'volume_shares': 'regular_oddlot_afterhours'})
        with self.assertRaisesRegex(ValueError, 'definition'):
            self.register(notice)
        notice['replacement_unit_review'] = definition(FIXED)
        notice['replacement_unit_review']['evidence'][0]['sha256'] = int('1' * 64)
        with self.assertRaisesRegex(ValueError, 'evidence hash'):
            self.register(notice)
        notice['replacement_unit_review'] = definition(FIXED)
        self.register(notice)
        self.assertEqual(self.read(T3)[0]['record']['close'], '11.50')

    def test_registration_rejects_null_unit_review_before_it_can_break_research(self):
        notice = dict(self.notice(), replacement_unit_review=None)
        with self.assertRaisesRegex(ValueError, 'unit review'):
            self.register(notice)
        self.assertEqual(self.read(T3)[0]['raw_sha256'], sha(CSV))

    def save_legacy_report(self, report):
        runs = self.root/'runs'
        (runs/report['run']/'report.json').write_bytes(canonical(report))
        pointer = json.loads((runs/'latest.json').read_bytes())
        pointer['report_sha256'] = sha(canonical(report))
        (runs/'latest.json').write_bytes(canonical(pointer))

    def test_portable_backup_preserves_pre_notice_latest_retrieval_beside_new_replay(self):
        ingest(CSV, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
               observed_at=T3, acquisition='local_file_unverified')
        # Legacy 1.0 always picked the last retrieval, even after A -> B -> A.
        legacy = self.audited(T3)
        report = legacy.report
        report['quality'].pop('market_observation_policy', None)
        self.save_legacy_report(report)
        ingest(FIXED, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
               observed_at=T2, acquisition='local_file_unverified')
        current = self.audited(T3)
        self.assertEqual(current.report['market_observations'][0]['raw_sha256'], sha(FIXED))
        self.assertEqual(report['market_observations'][0]['raw_sha256'], sha(CSV))
        self.assertEqual(self.archive(), 0)

    def test_notice_report_cannot_be_downgraded_to_graph_only(self):
        from local.bundle_audit import audit_bundle
        self.register(self.notice())
        bundle = self.audited(T3)
        path = self.root/'runs'/bundle.report['run']
        (path/'research-facts.json').unlink()
        bundle.report.pop('research_facts')
        (path/'report.json').write_bytes(canonical(bundle.report))
        with self.assertRaisesRegex(ValueError, 'market_notice_facts_missing'):
            audit_bundle(self.root/'runs', bundle.report['run'])

    def test_research_during_registration_cannot_publish_a_conflicting_cutoff(self):
        first = self.audited(T1)

        def register_at_t3():
            with self.assertRaisesRegex(RuntimeError, 'another process'):
                self.audited(T4)
            return T3

        self.register(self.notice(), recorded=register_at_t3)
        self.assertEqual(self.read(T4)[0]['raw_sha256'], sha(FIXED))
        self.assertEqual(json.loads((self.root/'runs/latest.json').read_bytes())['run'], first.report['run'])

    def test_backfill_cannot_change_the_target_at_observation_or_registration(self):
        self.register(self.notice('withdraw', published=T2, replacement=None),
                      recorded=T3, replacement=None)
        before = (self.raw/'latest-twse.json').read_bytes()
        for when in ('2020-01-02T11:00:00Z', '2020-01-03T10:00:00Z'):
            with self.subTest(when=when), self.assertRaisesRegex(ValueError, 'target'):
                ingest(FIXED, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
                       observed_at=when, acquisition='local_file_unverified')
        self.assertEqual((self.raw/'latest-twse.json').read_bytes(), before)
        self.assertEqual(self.read(T2)[0]['raw_sha256'], sha(CSV))
        self.assertEqual(self.read(T3), [])

    def test_daily_revision_cap_includes_existing_and_next_notice(self):
        notice = self.notice()
        with patch('local.market_graph.MAX_DAILY_REVISIONS', 1):
            with self.assertRaisesRegex(ValueError, 'revision budget'):
                self.register(notice)
            self.assertEqual(self.read(T3)[0]['raw_sha256'], sha(CSV))
        self.register(notice)
        with patch('local.market_graph.MAX_DAILY_REVISIONS', 1):
            with self.assertRaisesRegex(ValueError, 'revision budget'):
                self.read(T3)

    def test_standalone_window_shares_its_row_limit_with_notices(self):
        from local.alert_inputs import load_price_history
        self.register(self.notice())
        with patch('local.market_graph.MAX_HISTORY_ROWS', 1), self.assertRaisesRegex(ValueError, 'rows'):
            load_price_history(self.db, 'twse', ['1000'], DAY, T3, self.raw)

    def test_recaptured_target_recheck_uses_one_raw_read_budget(self):
        ingest(CSV, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
               observed_at=T3, acquisition='local_file_unverified')
        notice = self.notice()
        one_pass = 2*len(CSV) + (self.root/'notice.txt').stat().st_size + len(FIXED)
        with patch('local.market_graph.MAX_HISTORY_RAW_BYTES', one_pass):
            with self.assertRaisesRegex(ValueError, 'raw_bytes'):
                self.register(notice, recorded=T4)
        self.assertEqual(self.read(T4)[0]['raw_sha256'], sha(CSV))

    def test_cli_cannot_read_an_uncommitted_notice_cutoff(self):
        def register_at_t3():
            with self.assertRaisesRegex(RuntimeError, 'another process'):
                main(['--market', 'twse', '--symbols', '1000', '--expected-date', DAY,
                      '--db', str(self.db), '--output', str(self.raw), '--known-at', T4])
            return T3

        self.register(self.notice(), recorded=register_at_t3)
        self.assertEqual(self.read(T4)[0]['raw_sha256'], sha(FIXED))

    def test_later_ordinary_import_cannot_exhaust_notice_replay(self):
        self.register(self.notice('withdraw', replacement=None), replacement=None)
        for constraint, limit in [('MAX_DAILY_REVISIONS', 2), ('MAX_HISTORY_RAW_BYTES', len(CSV) + (self.root/'notice.txt').stat().st_size)]:
            with self.subTest(constraint=constraint), patch('local.market_graph.'+constraint, limit):
                with self.assertRaisesRegex(ValueError, 'budget'):
                    ingest(CSV, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
                           observed_at=T4, acquisition='local_file_unverified')
                self.assertEqual(self.read(T2)[0]['raw_sha256'], sha(CSV))
                self.assertEqual(self.read(T4), [])

    def test_replacement_already_in_store_counts_the_immutable_file_check(self):
        ingest(FIXED, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
               observed_at=T2, acquisition='local_file_unverified')
        notice = self.notice(target=FIXED, replacement=CSV, published=T3)
        limit = len(FIXED) + 2*len(CSV) + (self.root/'notice.txt').stat().st_size
        with patch('local.market_graph.MAX_HISTORY_RAW_BYTES', limit):
            with self.assertRaisesRegex(ValueError, 'raw_bytes'):
                self.register(notice, recorded=T4, replacement=CSV)
        self.assertEqual(self.read(T4)[0]['raw_sha256'], sha(FIXED))

    def test_withdrawal_without_its_facts_and_notice_index_is_not_legacy(self):
        from local.bundle_audit import audit_bundle
        self.register(self.notice('withdraw', replacement=None), replacement=None)
        report = self.audited(T3).report
        path = self.root/'runs'/report['run']
        (path/'research-facts.json').unlink()
        report.pop('research_facts')
        report['quality'].pop('market_notices')
        (path/'report.json').write_bytes(canonical(report))
        with self.assertRaisesRegex(ValueError, 'market_notice_facts_missing'):
            audit_bundle(self.root/'runs', report['run'])

    def test_a_second_quote_for_one_symbol_and_date_cannot_hide_under_metric(self):
        from local.bundle_audit import audit_bundle
        from local.research_facts import fact_id
        self.register(self.notice())
        bundle = self.audited(T3)
        source = next(f for f in bundle.facts['facts'] if f['kind'] == 'market_price')
        duplicate = dict(source, metric='other', close='10.25')
        duplicate['id'] = fact_id(duplicate)
        bundle.facts['facts'].append(duplicate)
        bundle.facts['coverage']['TW:1000']['market_price'] += 1
        bundle.report['research_facts']['count'] += 1
        self.rehash(bundle)
        with self.assertRaisesRegex(ValueError, 'duplicate_market'):
            audit_bundle(self.root/'runs', bundle.report['run'])

    def test_backfill_budget_includes_later_retrievals(self):
        self.register(self.notice('withdraw', replacement=None), recorded=T2, replacement=None)
        ingest(CSV, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
               observed_at=T4, acquisition='local_file_unverified')
        limit = 2*len(CSV) + (self.root/'notice.txt').stat().st_size
        with patch('local.market_graph.MAX_HISTORY_RAW_BYTES', limit):
            with self.assertRaisesRegex(ValueError, 'raw_bytes'):
                ingest(CSV, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
                       observed_at=T3, acquisition='local_file_unverified')
            self.assertEqual(self.audited(T4).report['market_observations'], [])

    def test_lost_earlier_original_cannot_hide_a_registered_correction(self):
        import sqlite3
        from contextlib import closing
        from local.alert_inputs import load_price_history
        from local.research import run
        self.register(self.notice())
        day = '2020-01-03'
        ingest(CSV.replace(b'20200102', b'20200103'), 'twse', ['1000'], day, db=self.db,
               output=self.raw, observed_at=T2, acquisition='local_file_unverified')
        self.audited(T1)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute('DELETE FROM market_price_observations WHERE trade_date=?', (DAY,))
        early = load_price_history(self.db, 'twse', ['1000'], day, T2, self.raw)
        self.assertEqual(len(early['TW:1000']), 1)
        with self.subTest('standalone'), self.assertRaisesRegex(ValueError, 'original observation'):
            load_price_history(self.db, 'twse', ['1000'], day, T4, self.raw)
        with self.subTest('research'), self.assertRaisesRegex(ValueError, 'original observation'):
            run(self.root/'input.json', ['1000'], history_db=self.root/'history.db',
                output_root=self.root/'runs', known_at=T4, prices_db=self.db,
                price_snapshots=self.raw, trade_date=day, alerts=True)

    def test_alert_reader_must_apply_registration_cutoff_even_with_early_availability(self):
        from local.alerts import evaluate
        self.register(self.notice())
        current, = self.read(T4)
        current['available_at'] = T2
        prices = {'TW:1000': [current]}
        alerts = evaluate({'financial_metrics': []}, prices, set(prices), T2, trade_date=DAY)
        self.assertTrue(all(check['reason'] == 'target_price_missing_at_cutoff'
                            for check in alerts['TW:1000']['categories']['price_volume']))

    def test_quote_identity_cannot_be_redirected_by_a_financial_period(self):
        from local.bundle_audit import audit_bundle
        from local.research_facts import fact_id
        self.register(self.notice())
        bundle = self.audited(T3)
        fact = next(f for f in bundle.facts['facts'] if f['kind'] == 'market_price')
        fact['period_end'] = '2019-12-31'
        fact['id'] = fact_id(fact)
        self.rehash(bundle)
        with self.assertRaisesRegex(ValueError, 'market_identity'):
            audit_bundle(self.root/'runs', bundle.report['run'])

    def test_backup_preserves_pending_original_after_late_repeat_of_same_version(self):
        notice = dict(self.notice('withdraw', replacement=None), effective_at=T5)
        self.register(notice, replacement=None)
        self.audited(T2)  # The same quote was already archived before local notice registration.
        first = self.audited(T3)
        ingest(CSV, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
               observed_at=T2, acquisition='https_download')
        second = self.audited(T3)
        from local.dates import timestamp
        self.assertEqual([timestamp(b.report['market_observations'][0]['observed_at']) for b in (first, second)],
                         [timestamp(T1), timestamp(T2)])
        self.assertEqual(self.archive(), 0)

    def test_withdrawal_cannot_leave_a_false_missing_ohlc_count(self):
        from local.bundle_audit import audit_bundle
        self.register(self.notice('withdraw', replacement=None), replacement=None)
        bundle = self.audited(T3)
        self.assertEqual(bundle.report['counts']['market_missing_OHLC'], 0)
        bundle.report['counts']['market_missing_OHLC'] = 1
        self.rehash(bundle)
        with self.assertRaisesRegex(ValueError, 'market notice'):
            audit_bundle(self.root/'runs', bundle.report['run'])

    def test_ordinary_fact_bundle_rejects_unlisted_graph_notice(self):
        from local.bundle_audit import audit_bundle
        bundle = self.audited(T1)
        graph, = bundle.graphs.values()
        next(n for n in graph['nodes'] if n['type'] == 'market_price')['notice_sha256'] = 'b' * 64
        path = self.root/'runs'/bundle.report['run']
        stock, = bundle.manifest['stocks']
        (path/stock['path']).write_bytes(canonical(graph))
        stock['sha256'] = sha(canonical(graph))
        (path/'data/manifest.json').write_bytes(canonical(bundle.manifest))
        bundle.report['manifest_sha256'] = sha(canonical(bundle.manifest))
        self.rehash(bundle)
        with self.assertRaisesRegex(ValueError, 'market_notice_facts_missing'):
            audit_bundle(self.root/'runs', bundle.report['run'])

    def test_replacement_fact_and_notice_must_name_the_same_review(self):
        from local.research_facts import validate_facts
        from test_market_unit_review import definition
        self.register(self.notice())
        bundle = self.audited(T3)
        entry, = bundle.facts['market_notices']
        entry['notice']['replacement_unit_review'] = definition(FIXED)
        entry['notice_sha256'] = sha(canonical(entry['notice']))
        bundle.report['quality']['market_notices'] = [entry]
        fact = next(f for f in bundle.facts['facts'] if f['kind'] == 'market_price')
        fact['notice_sha256'] = entry['notice_sha256']
        with self.assertRaisesRegex(ValueError, 'market notice'):
            validate_facts(bundle.facts, bundle.report, archived_snapshots=bundle.report['quality']['snapshots'],
                           graphs=bundle.graphs)

    def test_pending_replacement_review_must_be_bound_to_the_replacement(self):
        from local.bundle_audit import audit_bundle
        from test_market_unit_review import definition
        self.register(dict(self.notice(), effective_at=T5))
        bundle = self.audited(T3)
        entry, = bundle.facts['market_notices']
        entry['notice']['replacement_unit_review'] = definition(CSV)
        entry['notice_sha256'] = sha(canonical(entry['notice']))
        bundle.report['quality']['market_notices'] = [entry]
        self.rehash(bundle)
        with self.assertRaisesRegex(ValueError, 'market notice'):
            audit_bundle(self.root/'runs', bundle.report['run'])

    def test_replay_stops_before_reading_an_over_budget_notice_original(self):
        from local.market_graph import HistoryBudget
        notice = self.notice()
        self.register(notice)
        budget = HistoryBudget()
        budget.limits['raw_bytes'] = len(CSV)
        original_open = Path.open

        def check_open(path, *args, **kwargs):
            if path.name == notice['evidence_sha256'] + '.bin':
                self.fail('opened notice after exhausting raw read budget')
            return original_open(path, *args, **kwargs)

        with patch.object(Path, 'open', check_open):
            with self.assertRaisesRegex(ValueError, 'raw_bytes'):
                read_prices(self.db, 'twse', ['1000'], DAY, T3, self.raw, budget=budget)
            next_notice = self.notice('withdraw', published=T4, target=FIXED,
                                      replacement=None, parent=sha(canonical(notice)))
            limit = len(CSV) + (self.root/'notice.txt').stat().st_size
            with patch('local.market_graph.MAX_HISTORY_RAW_BYTES', limit), self.assertRaisesRegex(ValueError, 'raw_bytes'):
                self.register(next_notice, replacement=None, recorded=T4)

    def test_backup_of_pre_notice_display_graph_survives_same_version_backfill(self):
        bundle = self.audited(T2)
        path = self.root/'runs'/bundle.report['run']
        (path/'research-facts.json').unlink()
        bundle.report.pop('research_facts')
        bundle.report['quality'].pop('market_observation_policy')
        self.save_legacy_report(bundle.report)
        self.register(dict(self.notice(), effective_at=T5))
        self.audited(T3)
        ingest(CSV, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
               observed_at=T2, acquisition='https_download')
        self.assertEqual(self.archive(), 0)

    def test_same_version_recapture_with_a_pending_notice_for_only_one_stock(self):
        self.db = self.root / 'two.db'
        self.raw = self.root / 'two'
        symbols = ['1000', '1001']
        both = CSV + CSV.splitlines(keepends=True)[1].replace(b'1000,Synthetic', b'1001,Synthetic')
        def capture(when):
            ingest(both, 'twse', symbols, DAY, db=self.db, output=self.raw,
                   observed_at=when, acquisition='https_download')
        capture(T1)
        self.audited(T2, symbols)
        self.register(dict(self.notice('withdraw', target=both, replacement=None), effective_at=T5), replacement=None)
        self.audited(T3, symbols)
        capture(T2)
        self.assertEqual(self.archive(), 0)

    def test_daily_budget_counts_later_observations_and_notices_across_symbols(self):
        from local.alert_inputs import load_price_history
        from local.research import run
        symbols = ['1000', '1001']
        self.register(self.notice('withdraw', replacement=None), replacement=None)
        other = CSV.replace(b'1000,Synthetic', b'1001,Synthetic')
        ingest(other, 'twse', ['1001'], DAY, db=self.db, output=self.raw,
               observed_at=T5, acquisition='local_file_unverified')
        day = '2020-01-03'
        for symbol, body in zip(symbols, (CSV, other)):
            ingest(body.replace(b'20200102', b'20200103'), 'twse', [symbol], day, db=self.db,
                   output=self.raw, observed_at=T2, acquisition='local_file_unverified')
        self.audited(T1)
        with patch('local.market_graph.MAX_DAILY_REVISIONS', 2):
            with self.subTest('standalone'), self.assertRaisesRegex(ValueError, 'revision budget'):
                load_price_history(self.db, 'twse', symbols, day, T4, self.raw)
            with self.subTest('research'), self.assertRaisesRegex(ValueError, 'revision budget'):
                run(self.root/'input.json', symbols, history_db=self.root/'history.db',
                    output_root=self.root/'runs', known_at=T4, prices_db=self.db,
                    price_snapshots=self.raw, trade_date=day, alerts=True)

    def test_earlier_quote_in_chain_cannot_serve_as_a_later_notice(self):
        first = self.notice()
        self.register(first)
        withdrawal = self.notice('withdraw', published=T4, target=FIXED, replacement=None,
                                 parent=sha(canonical(first)))
        withdrawal['evidence_sha256'] = sha(CSV)
        (self.root/'notice.txt').write_bytes(CSV)
        with self.assertRaisesRegex(ValueError, 'distinct source notice'):
            self.register(withdrawal, replacement=None, recorded=T4)
        self.assertEqual(self.read(T4)[0]['raw_sha256'], sha(FIXED))

    def test_news_unit_proof_on_original_invalidates_even_withdrawn_and_corrected_prices(self):
        from test_market_unit_review import definition
        news = self.register_news()
        pointer = (self.root/'runs/latest.json').read_bytes()
        for action in ('withdraw', 'correct'):
            with self.subTest(action=action):
                self.db = self.root/(action+'.db')
                self.raw = self.root/action
                proof = definition(CSV)
                proof['evidence'][0]['sha256'] = sha(news)
                original = ingest(CSV, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
                                  observed_at=T2, acquisition='local_file_unverified', unit_review=proof)
                replacement = FIXED if action == 'correct' else None
                notice = self.notice(action, replacement=replacement)
                notice['target_record_sha256'] = sha(canonical(original['records'][0]))
                if replacement:
                    notice['replacement_unit_review'] = definition(replacement)
                self.register(notice, replacement=replacement)
                with self.assertRaisesRegex(ValueError, 'news'):
                    self.audited(T3)
                self.assertEqual((self.root/'runs/latest.json').read_bytes(), pointer)

    def test_seven_field_cli_excludes_the_notice_file_url_and_prior_csv(self):
        from local.market_review import main as reconcile
        from test_market_unit_review import definition
        self.db, self.raw = self.root/'units.db', self.root/'units'
        reviewed = ingest(CSV, 'twse', ['1000'], DAY, db=self.db, output=self.raw,
                          observed_at=T1, acquisition='local_file_unverified', unit_review=definition(CSV))
        notice = dict(self.notice(), replacement_unit_review=definition(FIXED),
                      target_record_sha256=sha(canonical(reviewed['records'][0])))
        self.register(notice)
        record = dict(self.read(T3)[0]['record'], evidence_id='worksheet', locator='synthetic seven columns')
        path, report = self.root/'reference.json', self.root/'review.json'
        args = ['--db', str(self.db), '--snapshots', str(self.raw), '--market', 'twse', '--symbols', '1000',
                '--trade-date', DAY, '--known-at', T3, '--reference', str(path), '--output', str(report)]
        url = 'https://example.org/independent'
        for raw, endpoint, expected in [
                ((self.root/'notice.txt').read_bytes(), url, 2),
                (b'independent', notice['evidence_url']+'?copy=1', 2),
                (CSV, url, 2), (b'independent', url, 0)]:
            with self.subTest(endpoint=endpoint, digest=sha(raw)):
                (self.root/'worksheet.txt').write_bytes(raw)
                evidence = dict(id='worksheet', path='worksheet.txt', url=endpoint, sha256=sha(raw), retrieved_at=T3)
                path.write_bytes(canonical(dict(schema_version='market-reference-1.0', records=[record], evidence=[evidence])))
                self.assertEqual(reconcile(args), expected)
                status = 'not_independent_reference' if expected else 'equal'
                self.assertEqual(json.loads(report.read_bytes())['counts'], {status: 7})

    def test_invalid_scope_failure_retains_last_success(self):
        from test_market_unit_review import definition
        latest = (self.raw/'latest-twse.json').read_bytes()
        for scope in ([], {}, 'invalid'):
            with self.subTest(scope=scope):
                prior = set(self.raw.glob('retrieval-failure-*.json'))
                review = dict(definition(FIXED), trading_scope=scope)
                notice = dict(self.notice(), replacement_unit_review=review, locator='private scope locator')
                with self.assertRaisesRegex(ValueError, 'trading scope'):
                    self.register(notice)
                self.assert_private_notice_failure(b'private scope locator', latest, prior)
        self.register(self.notice())
        self.assertEqual(self.read(T3)[0]['raw_sha256'], sha(FIXED))

    def assert_private_notice_failure(self, marker, latest, prior=frozenset()):
        summary, = set(self.raw.glob('retrieval-failure-*.json')) - prior
        body = summary.read_bytes()
        failure = json.loads(body)['failure']
        self.assertEqual(failure['stage'], 'notice_validation')
        self.assertIsNone(failure['path'])
        self.assertNotIn(marker, body)
        self.assertFalse((self.raw/'failures').exists())
        self.assertEqual((self.raw/'latest-twse.json').read_bytes(), latest)
        self.assertEqual(self.read(T3)[0]['raw_sha256'], sha(CSV))

    def test_nested_notice_failure_is_private_and_retains_last_success(self):
        latest = (self.raw/'latest-twse.json').read_bytes()
        (self.root/'notice.txt').write_bytes(b'synthetic notice')
        path = self.root/'nested.json'
        path.write_bytes(b'{"locator":' + b'[' * 2000 + b'"private text"' + b']' * 2000 + b'}')
        with self.assertRaises(ValueError):
            main(['--market', 'twse', '--symbols', '1000', '--expected-date', DAY, '--notice', str(path),
                  '--notice-evidence', str(self.root/'notice.txt'), '--db', str(self.db), '--output', str(self.raw)])
        self.assert_private_notice_failure(b'private text', latest)

    def test_rejected_news_review_writes_a_private_notice_failure_without_source_files(self):
        from test_market_unit_review import definition
        latest = (self.raw/'latest-twse.json').read_bytes()
        review = definition(FIXED)
        review['evidence'][0]['url'] = 'https://www.twse.com.tw/news/newsList?response=open_data'
        notice = dict(self.notice(), replacement_unit_review=review, locator='private notice locator')
        with self.assertRaisesRegex(ValueError, 'news'):
            self.register(notice)
        self.assert_private_notice_failure(b'private notice locator', latest)

    def test_notice_url_must_be_usable_by_the_seven_field_reader(self):
        notice = dict(self.notice(), evidence_url='https://www.twse.com.tw/' + 'x'*4096)
        with self.assertRaisesRegex(ValueError, 'evidence URL'):
            self.register(notice)
