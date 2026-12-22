"""The private news list is market context and cannot add issuer evidence."""
import csv
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from local.bundle_audit import audit_bundle
from local.research import run
from local.research_history import canonical

BASE = 'https://www.twse.com.tw/zh/about/news/news/content.html?'
A = BASE + 'a'*32
B = BASE + 'b'*32
HEADER = ['標題', '連結', '日期']
TITLE = 'TW:1000 公司,合成同名\r\n<script>測試</script>'
ROW = [TITLE, A, '1091104']
OBSERVED = '2020-11-05T00:00:00Z'


class NewsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifest = self.root/'news/manifest.json'
        self.manifest.parent.mkdir()
        self.output = self.root/'index.json'
        self.db = self.root/'history.db'
        self.runs = self.root/'runs'
        self.seed = self.root/'stock.json'
        stock = dict(stock_id='TW:1000', ticker='1000', market='TW', name='甲公司')
        self.seed.write_text(json.dumps(dict(stocks=[stock], metadata=dict(observed_at='2020-11-01T00:00:00Z'))))

    def capture(self, *rows, observed=OBSERVED, header=HEADER):
        stream = io.StringIO(newline='')
        csv.writer(stream).writerows([header, *rows])
        body = stream.getvalue().encode('utf-8-sig')
        self.response = self.manifest.parent/'11546.response'
        self.response.write_bytes(body)
        entry = dict(id=11546, catalog='https://data.gov.tw/dataset/11546',
                     url='https://www.twse.com.tw/news/newsList?response=open_data',
                     status='200', exit=0, error='', mime='text/csv', started_at=observed, received_at=observed,
                     bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
        self.manifest.write_text(json.dumps([entry]))
        return entry['sha256']

    def normalize(self):
        from local.news_import import main
        main(['--dataset', '11546', '--manifest', str(self.manifest), '--output', str(self.output)])
        return json.loads(self.output.read_bytes())

    def research(self, source=None, **kwargs):
        report = run(source or self.output, ['1000'], history_db=self.db, output_root=self.runs, **kwargs)
        return audit_bundle(self.runs, report['run'])

    def test_same_title_is_not_an_identity_and_does_not_link_a_stock(self):
        digest = self.capture(ROW, [TITLE, B, '1091105'])
        payload = self.normalize()
        self.assertEqual(payload, self.normalize())
        self.assertFalse(any(payload[key] for key in ('stocks', 'documents', 'chip_metrics', 'financial_metrics')))
        self.assertEqual(payload['articles'], [
            dict(external_id=A, link=A, title=TITLE, published_date='2020-11-04', row_number=2),
            dict(external_id=B, link=B, title=TITLE, published_date='2020-11-05', row_number=3)])
        self.assertEqual(payload['metadata']['source_snapshots'][0]['sha256'], digest)
        source, = payload['sources']
        self.assertTrue(source['attribution'] and source['license_url'])
        self.assertEqual(source['permitted_use'], 'private_metadata_index_only')

    def test_ambiguous_keys_drift_and_unsafe_urls_do_not_replace_a_good_index(self):
        self.capture(ROW)
        self.normalize()
        original = self.output.read_bytes()
        for bad in [[ROW, ROW], [], [ROW[:-1]], [[' ', A, ROW[2]]], [['x', A, '1091106']],
                    [['x', A, '0001231']], [['x', A, '20201104']], [['x', A+'#extra', ROW[2]]],
                    [['x', A.replace('www.twse.com.tw', 'www.twse.com.tw@other.invalid'), ROW[2]]],
                    [['x', 'javascript:fake()', ROW[2]]]]:
            self.capture(*bad)
            with self.assertRaisesRegex(ValueError, '11546'):
                self.normalize()
            self.assertEqual(self.output.read_bytes(), original)
        self.capture(ROW, header=HEADER[::-1])
        with self.assertRaisesRegex(ValueError, 'header'):
            self.normalize()
        self.capture(ROW)
        self.response.write_bytes(b'damaged')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.normalize()
        self.assertEqual(self.output.read_bytes(), original)

        self.response.unlink()
        with self.assertRaisesRegex(ValueError, 'missing'):
            self.normalize()
        self.assertEqual(self.output.read_bytes(), original)

    def test_market_index_requires_stock_history_but_never_enters_its_graph_or_text_model(self):
        sha = self.capture(ROW)
        data = self.normalize()
        with self.assertRaisesRegex(ValueError, 'no as-recorded stock'):
            self.research()
        first = self.research(self.seed)
        bundle = self.research(analysis='lexical')
        quality = bundle.report['quality']
        index, = quality['news_indexes']
        self.assertEqual(index, dict(source_id='twse_news_11546', articles=data['articles'], raw_sha256=sha,
                                     snapshot_sha256=bundle.report['registered_snapshot']['sha256']))
        self.assertEqual(quality['counts']['documents'], 0)
        self.assertEqual(bundle.graphs['TW:1000']['nodes'], first.graphs['TW:1000']['nodes'])
        self.assertEqual(bundle.facts['facts'], [])
        self.assertNotIn('twse_news_11546', json.dumps(bundle.manifest))
        with sqlite3.connect(self.runs/bundle.report['run']/'graph.db') as db:
            self.assertEqual(db.execute('SELECT count(*) FROM documents').fetchone(), (0,))
        again = self.research()
        self.assertFalse(again.report['registered_snapshot']['inserted'])
        self.assertEqual(again.report['quality']['news_indexes'], [index])
        early = self.research(known_at=first.report['known_at'])
        self.assertNotIn('news_indexes', early.report['quality'])

    def test_older_cutoff_cannot_hide_same_time_conflict_and_late_feed_cannot_erase_newer_list(self):
        saved = self.research(self.seed)
        self.capture(ROW, ['第二篇', B, '1091105'])
        first = self.normalize()
        at_first = self.research()
        latest = (self.runs/'latest.json').read_bytes()
        self.output = self.root/'conflicting.json'
        self.capture(['另一版本', A, '1091104'])
        self.normalize()
        with self.assertRaisesRegex(ValueError, 'conflicting same-time news'):
            self.research(known_at=saved.report['known_at'])
        self.assertEqual((self.runs/'latest.json').read_bytes(), latest)
        self.output = self.root/'newer.json'
        self.capture(['新版', A, '1091104'], observed='2020-11-07T00:00:00Z')
        newer = self.normalize()
        def articles(bundle):
            index, = bundle.report['quality']['news_indexes']
            return index['articles']
        self.assertEqual(articles(self.research()), newer['articles'])
        self.output = self.root/'late.json'
        self.capture(['更早', A, '1091104'], observed='2020-11-06T00:00:00Z')
        self.normalize()
        self.assertEqual(articles(self.research()), newer['articles'])
        self.assertEqual(articles(self.research(known_at=at_first.report['known_at'])), first['articles'])
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM research_snapshots').fetchone(), (4,))

    def indexed_bundle(self, **options):
        self.research(self.seed)
        self.capture(ROW)
        self.normalize()
        return self.research(**options)

    def test_report_audit_refuses_missing_or_changed_index_and_requires_its_archive(self):
        bundle = self.indexed_bundle()
        report = bundle.report
        folder = self.runs/report['run']
        quality = report['quality']
        index, = quality.pop('news_indexes')
        (folder/'report.json').write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, 'news'):
            audit_bundle(self.runs, report['run'])
        for change in [dict(articles=[dict(index['articles'][0], title='改寫')]),
                       dict(articles=[dict(index['articles'][0], row_number=2.0)]),
                       dict(snapshot_sha256='0'*64), dict(extra='unreviewed')]:
            with self.subTest(change=change):
                quality['news_indexes'] = [dict(index, **change)]
                (folder/'report.json').write_text(json.dumps(report))
                with self.assertRaisesRegex(ValueError, 'news'):
                    audit_bundle(self.runs, report['run'])
        quality['news_indexes'] = [index]
        (folder/'report.json').write_text(json.dumps(report))
        capture = folder/'news'/(index['snapshot_sha256']+'.json')
        self.assertEqual(capture.read_bytes(), self.output.read_bytes())
        capture.write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'news'):
            audit_bundle(self.runs, report['run'])

    def backup_args(self):
        return ['create', '--ledger', str(self.db), '--runs', str(self.runs),
                '--input', str(self.seed), '--input', str(self.output)]

    def test_portable_archive_requires_news_receipt_and_replays_the_index(self):
        from local.portable_backup import main
        bundle = self.indexed_bundle()
        archive = self.root/'backup'
        args = [*self.backup_args(), '--output', str(archive)]
        with self.assertRaises(SystemExit):
            main([*args, '--raw', str(self.response)])
        main([*args, '--raw', str(self.manifest.parent)])
        destination = self.root/'restored'
        main(['restore', '--bundle', str(archive), '--destination', str(destination)])
        restored = audit_bundle(destination/'runs', bundle.report['run'])
        self.assertEqual(restored.report_sha256, bundle.report_sha256)

    def test_stock_cannot_claim_a_news_capture_as_its_source(self):
        bundle = self.indexed_bundle()
        graph = bundle.graphs['TW:1000']
        stock, = graph['nodes']
        stock['input_snapshot_sha256'] = bundle.report['registered_snapshot']['sha256']
        self.assert_graph_rejected(bundle)

    def assert_graph_rejected(self, bundle):
        self.write_graph(bundle)
        with self.assertRaisesRegex(ValueError, 'news'):
            audit_bundle(self.runs, bundle.report['run'])

    def write_graph(self, bundle):
        folder = self.runs/bundle.report['run']
        graph = bundle.graphs['TW:1000']
        entry, = bundle.manifest['stocks']
        body = canonical(graph)
        (folder/entry['path']).write_bytes(body)
        entry['sha256'] = hashlib.sha256(body).hexdigest()
        manifest = canonical(bundle.manifest)
        (folder/'data/manifest.json').write_bytes(manifest)
        bundle.report['manifest_sha256'] = hashlib.sha256(manifest).hexdigest()
        (folder/'report.json').write_bytes(canonical(bundle.report))

    def test_news_input_cannot_claim_stocks_or_hide_unverified_fields(self):
        seed = self.research(self.seed)
        self.capture(ROW)
        payload = self.normalize()
        original = (self.runs/'latest.json').read_bytes()
        for change in (dict(stocks=json.loads(self.seed.read_bytes())['stocks']),
                       dict(articles=[dict(payload['articles'][0], content='unreviewed text')]),
                       dict(articles=[]), dict(source_b64=''), dict(acquisition_b64='%%%'),
                       dict(sources=[dict(payload['sources'][0], permitted_use='publish')])):
            with self.subTest(fields=list(change)):
                self.output.write_text(json.dumps(dict(payload, **change)))
                with self.assertRaisesRegex(ValueError, 'news'):
                    self.research(known_at=seed.report['known_at'])
        self.assertEqual((self.runs/'latest.json').read_bytes(), original)

    def test_application_day_uses_taipei_and_the_original_feed_must_remain_separate(self):
        self.capture(['跨日', A, '1091105'], observed='2020-11-04T16:01:00Z')
        self.assertEqual(self.normalize()['articles'][0]['published_date'], '2020-11-05')
        self.output = self.manifest.parent/'other.json'
        with self.assertRaisesRegex(ValueError, 'outside'):
            self.normalize()

    def test_direct_ledger_admission_requires_existing_stock_history(self):
        from local.research_history import record_snapshot
        self.capture(ROW)
        data = self.normalize()
        with sqlite3.connect(self.db) as db:
            with self.assertRaisesRegex(ValueError, 'no as-recorded stock'):
                record_snapshot(db, data)
            record_snapshot(db, json.loads(self.seed.read_bytes()))
            self.assertTrue(record_snapshot(db, data)['inserted'])
            self.assertEqual(db.execute('SELECT count(*) FROM research_snapshots').fetchone(), (2,))

    def test_alert_evidence_cannot_cite_news_even_with_matching_graph_and_hashes(self):
        bundle = self.indexed_bundle(alerts=True)
        folder = self.runs/bundle.report['run']
        alerts = json.loads((folder/'alerts.json').read_bytes())
        sid = 'TW:1000'
        item = alerts['stocks'][sid]
        check = item['categories']['monthly_revenue'][0]
        index, = bundle.report['quality']['news_indexes']
        fields_to_check = [('source_id', index['source_id']), ('source_url', 'https://data.gov.tw/dataset/11546')]
        for digest in (index['snapshot_sha256'], index['raw_sha256']):
            fields_to_check.extend([('input_snapshot_sha256', digest), ('raw_sha256', digest)])
        for key, value in fields_to_check:
            with self.subTest(key=key):
                del check['id']
                check['evidence'] = [{key: value}]
                fields = [item['schema_version'], sid, item['known_at'], item['config'], check]
                check['id'] = hashlib.sha256(canonical(fields)).hexdigest()
                body = canonical(alerts)
                (folder/'alerts.json').write_bytes(body)
                bundle.report['research_alerts']['sha256'] = hashlib.sha256(body).hexdigest()
                bundle.graphs[sid]['research_alerts'] = item
                self.assert_graph_rejected(bundle)

    def issuer_document(self, source='other'):
        data = json.loads(self.seed.read_bytes())
        data['sources'] = [dict(source_id=source, provider='合成')]
        data['documents'] = [dict(document_id='sample', title='測試', published_at=OBSERVED,
                                  doc_type='news', source_id=source, stock_ids=['TW:1000'])]
        return data

    def test_news_url_alone_cannot_supply_stock_or_document_evidence(self):
        for url in ('https://data.gov.tw/dataset//../11546',
                    'https://data.gov.tw/dataset/11546\x01', 'https://%64ata.gov.tw/dataset/11546', 'https://data.gov.tw/dataset/./11546', 'https://data.gov.tw/a/%2e%2e/dataset/11546',
                    'https://data.gov.tw/dataset/11546', 'https://www.twse.com.tw/news/newsList?response=open_data',
                    'https://openapi.twse.com.tw/v1/news/newsList', A):
            for group in ('stocks', 'documents', 'sources'):
                with self.subTest(url=url, group=group):
                    data = self.issuer_document()
                    data[group][0]['url' if group == 'sources' else 'source_url'] = url
                    self.output.write_text(json.dumps(data))
                    with self.assertRaisesRegex(ValueError, 'news'):
                        self.research()

    def test_news_locator_cannot_masquerade_as_a_company_receipt(self):
        payload = json.loads(self.seed.read_bytes())
        payload['metadata']['source_snapshots'] = [
            dict(dataset_id='other', sha256='a'*64, resource_url='https://www.twse.com.tw/news/newsList?response=open_data')]
        self.output.write_text(json.dumps(payload))
        with self.assertRaisesRegex(ValueError, 'news'):
            self.research()

    def test_news_article_identity_cannot_be_reused_as_an_issuer_document_reference(self):
        for key in ('external_id', 'source_id', 'link'):
            with self.subTest(key=key):
                data = self.issuer_document(A if key == 'source_id' else 'other')
                data['documents'][0][key] = A
                self.db = self.root/(key+'.db')
                self.output.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, 'news'):
                    self.research()

    def test_news_only_snapshot_history_is_not_a_valid_stock_bundle(self):
        bundle = self.indexed_bundle()
        report = bundle.report
        snapshots = report['quality']['snapshots']
        news, = [s for s in snapshots if s['sha256'] == report['registered_snapshot']['sha256']]
        report['quality']['snapshots'] = [news]
        bundle.facts['normalized_snapshots'] = [news]
        self.assert_history_rejected(bundle)

    def test_company_receipts_cannot_reuse_a_news_original_in_either_order(self):
        before = self.research(self.seed)
        digest = self.capture(ROW)
        self.normalize()
        company = json.loads(self.seed.read_bytes())
        company['metadata'].update(observed_at='2020-11-06T00:00:00Z',
                                   source_snapshots=[dict(dataset_id='other', sha256=digest)])
        path = self.root/'claim.json'
        path.write_bytes(canonical(company))
        self.research()
        with self.assertRaisesRegex(ValueError, 'news'):
            self.research(path, known_at=before.report['known_at'])
        self.db = self.root/'reverse.db'
        self.research(path)
        with self.assertRaisesRegex(ValueError, 'news'):
            self.research()

    def test_company_receipt_cannot_reuse_a_news_original_in_a_saved_bundle(self):
        bundle = self.indexed_bundle()
        report = bundle.report
        index, = report['quality']['news_indexes']
        for snapshots in (report['quality']['snapshots'], bundle.facts['normalized_snapshots']):
            stock, = [s for s in snapshots if s['sha256'] != index['snapshot_sha256']]
            stock['metadata']['source_snapshots'] = [dict(dataset_id='other', sha256=index['raw_sha256'])]
        self.assert_history_rejected(bundle)

    def assert_history_rejected(self, bundle):
        report = bundle.report
        folder = self.runs/report['run']
        body = canonical(bundle.facts)
        (folder/'research-facts.json').write_bytes(body)
        report['research_facts'].update(sha256=hashlib.sha256(body).hexdigest(), size_bytes=len(body))
        (folder/'report.json').write_bytes(canonical(report))
        with self.assertRaisesRegex(ValueError, 'news'):
            audit_bundle(self.runs, report['run'])

    def test_backup_rejects_a_conflicting_receipt_after_the_last_report(self):
        from local.portable_backup import main
        from local.research_history import utc_now
        bundle = self.indexed_bundle()
        index, = bundle.report['quality']['news_indexes']
        company = json.loads(self.seed.read_bytes())
        company['metadata'].update(observed_at='2020-11-06T00:00:00.000000+00:00',
                                   source_snapshots=[dict(dataset_id='other', sha256=index['raw_sha256'])])
        body = canonical(company)
        path = self.root/'claim.json'
        path.write_bytes(body)
        with sqlite3.connect(self.db) as db:
            db.execute('INSERT INTO research_snapshots VALUES (?,?,?,?)',
                       (hashlib.sha256(body).hexdigest(), company['metadata']['observed_at'], utc_now(), body.decode()))
        archive = self.root/'backup'
        with self.assertRaises(SystemExit):
            main([*self.backup_args(), '--input', str(path), '--output', str(archive),
                  '--raw', str(self.manifest.parent)])
        self.assertFalse(archive.exists())

    def test_market_news_cannot_identify_a_company_receipt_or_a_universe(self):
        from local.tests.test_view_metadata import properties
        for dataset in [11546, '11546']:
            with self.subTest(dataset=dataset):
                payload = json.loads(self.seed.read_bytes())
                payload['metadata']['source_snapshots'] = [dict(dataset_id=dataset, sha256='a'*64)]
                self.output.write_bytes(canonical(payload))
                with self.assertRaisesRegex(ValueError, 'news'):
                    self.research()
        payload = json.loads(self.seed.read_bytes())
        membership = properties(['TW50'])
        membership['universe_memberships'][0]['source_url'] = 'https://data.gov.tw/dataset/11546'
        payload['stocks'][0].update(membership)
        self.output.write_bytes(canonical(payload))
        with self.assertRaisesRegex(ValueError, 'news'):
            self.research()

    def test_unpublished_news_ledger_times_must_match_at_backup(self):
        from local.portable_backup import main
        from local.research_history import record_snapshot
        self.research(self.seed)
        self.capture(ROW)
        payload = self.normalize()
        with sqlite3.connect(self.db) as db:
            entry = record_snapshot(db, payload)
        args = [*self.backup_args(), '--raw', str(self.manifest.parent)]
        main([*args, '--output', str(self.root/'original')])
        for field in ('observed_at', 'recorded_at'):
            with self.subTest(field=field):
                wrong = dict(entry, **{field: '2020-11-04T00:00:00.000000+00:00'})
                with sqlite3.connect(self.db) as db:
                    db.execute('UPDATE research_snapshots SET observed_at=?, recorded_at=? WHERE sha256=?',
                               (wrong['observed_at'], wrong['recorded_at'], entry['sha256']))
                with self.assertRaises(SystemExit):
                    main([*args, '--output', str(self.root/field)])

    def test_backup_checks_earlier_graphs_against_all_known_news_hashes(self):
        from local.portable_backup import main
        stock_run = self.research(self.seed)
        digest = self.capture(ROW)
        self.normalize()
        self.research()
        stock, = stock_run.graphs['TW:1000']['nodes']
        stock['raw_sha256'] = digest
        self.write_graph(stock_run)
        audit_bundle(self.runs, stock_run.report['run'])
        with self.assertRaises(SystemExit):
            main([*self.backup_args(), '--raw', str(self.manifest.parent), '--output', str(self.root/'backup')])

    def test_backup_requires_the_initial_stock_even_when_only_a_later_symbol_is_selected(self):
        from local.portable_backup import main
        from local.research_history import record_snapshot
        prior = json.loads(self.seed.read_bytes())
        prior['stocks'][0].update(stock_id='TW:1001', ticker='1001')
        self.capture(ROW)
        news = self.normalize()
        with sqlite3.connect(self.db) as db:
            initial = record_snapshot(db, prior)
            record_snapshot(db, news)
        self.research(self.seed)
        args = [*self.backup_args(), '--raw', str(self.manifest.parent)]
        main([*args, '--output', str(self.root/'valid')])
        with sqlite3.connect(self.db) as db:
            db.execute('DELETE FROM research_snapshots WHERE sha256=?', (initial['sha256'],))
        with self.assertRaises(SystemExit):
            main([*args, '--output', str(self.root/'invalid')])

    def test_invalid_legacy_snapshot_does_not_break_other_catalog_rows(self):
        from local.bundle_audit import catalog
        old = self.research(self.seed).report
        self.research(self.seed)
        folder = self.runs/old['run']
        old.pop('research_facts')
        old['quality']['snapshots'] = [[]]
        (folder/'research-facts.json').unlink()
        (folder/'report.json').write_bytes(canonical(old))
        summary, valid = catalog(self.runs)
        self.assertEqual(summary['counts']['invalid'], 1)
        self.assertEqual(len(valid), 1)

    def test_universe_original_cannot_be_a_news_capture(self):
        for news_first in (True, False):
            with self.subTest(news_first=news_first):
                self.db = self.root/f'{news_first}.db'
                self.research(self.seed)
                digest = self.capture(ROW)
                self.normalize()
                data = json.loads(self.seed.read_bytes())
                data['metadata'].update(observed_at='2020-11-03T00:00:00Z',
                                        research_universe={'input_sha256': {'TW50': digest}})
                universe = self.root/'stock-with-list.json'
                universe.write_bytes(canonical(data))
                first, second = (self.output, universe) if news_first else (universe, self.output)
                self.research(first)
                with self.assertRaisesRegex(ValueError, 'news'):
                    self.research(second)

    def test_market_unit_evidence_cannot_point_to_news(self):
        from local.market_prices import ingest
        from local.tests.test_market_unit_review import CSV, DAY, OBS, definition
        review = definition()
        review['evidence'][0]['url'] = 'https://data.gov.tw/dataset/11546'
        prices, raw = self.root/'prices.db', self.root/'prices'
        with self.assertRaisesRegex(ValueError, 'news'):
            ingest(CSV, 'twse', ['1000'], DAY, db=prices, output=raw, observed_at=OBS,
                   acquisition='local_file_unverified', unit_review=review)
        self.assertFalse(prices.exists())
        self.assertFalse(raw.exists())

    def test_news_hash_cannot_be_the_original_for_a_private_review(self):
        self.indexed_bundle()
        company = json.loads(self.seed.read_bytes())
        company['metadata'].update(observed_at='2020-11-06T00:00:00Z',
                                   review_sha256=hashlib.sha256(self.response.read_bytes()).hexdigest())
        self.seed.write_bytes(canonical(company))
        with self.assertRaisesRegex(ValueError, 'news'):
            self.research(self.seed)

    def test_unselected_market_review_cannot_borrow_news_during_backup(self):
        from local.market_prices import ingest
        from local.portable_backup import main
        from local.tests.test_market_unit_review import CSV, DAY, OBS, definition
        bundle = self.indexed_bundle()
        index, = bundle.report['quality']['news_indexes']
        for field, proof in [('raw_sha256', self.response), ('snapshot_sha256', self.output)]:
            with self.subTest(field=field):
                prices, raw = self.root/(field+'.db'), self.root/field
                review = definition()
                review['evidence'][0]['sha256'] = index[field]
                ingest(CSV, 'twse', ['1000'], DAY, db=prices, output=raw, observed_at=OBS,
                       acquisition='local_file_unverified', unit_review=review)
                extras = ['--raw', str(proof)] if proof == self.output else []
                with self.assertRaises(SystemExit):
                    main([*self.backup_args(), '--raw', str(self.manifest.parent), *extras,
                          '--prices-db', str(prices), '--price-snapshots', str(raw),
                          '--output', str(self.root/('backup-'+field))])

    def test_market_evidence_is_checked_before_appending_a_normalized_payload(self):
        from local.market_prices import normalize, store
        from local.tests.test_market_unit_review import CSV, DAY, OBS, definition
        batch = normalize(CSV, 'twse', ['1000'], DAY, OBS, unit_review=definition())
        batch['records'][0]['unit_review']['evidence'][0]['url'] = A
        with sqlite3.connect(':memory:') as db:
            with self.assertRaisesRegex(ValueError, 'news'):
                store(db, batch, 'local_file_unverified')

    def test_early_cutoff_does_not_authorize_a_market_review_using_later_news(self):
        from local.market_prices import ingest
        from local.tests.test_market_unit_review import CSV, DAY, OBS, definition
        cutoff = self.research(self.seed).report['known_at']
        self.capture(ROW)
        self.normalize()
        index, = self.research().report['quality']['news_indexes']
        pending = json.loads(self.seed.read_bytes())
        pending['metadata']['observed_at'] = '2020-11-10T00:00:00Z'
        self.seed.write_bytes(canonical(pending))
        previous = (self.runs/'latest.json').read_bytes()
        versions = set(self.runs.iterdir())
        for field in ('raw_sha256', 'snapshot_sha256', 'independent'):
            with self.subTest(field=field):
                prices, raw = self.root/(field+'.db'), self.root/field
                review = definition()
                if field != 'independent':
                    review['evidence'][0]['sha256'] = index[field]
                ingest(CSV, 'twse', ['1000'], DAY, db=prices, output=raw, observed_at=OBS,
                       acquisition='local_file_unverified', unit_review=review)
                args = dict(prices_db=prices, price_snapshots=raw, trade_date=DAY, known_at=cutoff)
                if field == 'independent':
                    bundle = self.research(self.seed, **args)
                    self.assertNotIn('news_indexes', bundle.report['quality'])
                    self.assertEqual(len(bundle.facts['facts']), 1)
                    self.assertNotIn(index['raw_sha256'], json.dumps(bundle.report))
                    continue
                with self.assertRaisesRegex(ValueError, 'news'):
                    self.research(self.seed, **args)
                self.assertEqual(previous, (self.runs/'latest.json').read_bytes())
                self.assertEqual(versions, set(self.runs.iterdir()))
                with sqlite3.connect(self.db) as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM research_snapshots').fetchone(), (2,))
