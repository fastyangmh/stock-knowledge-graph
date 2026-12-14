"""Synthetic saved receipt through private import, SQLite research and bundle audit."""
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

DAY = '2020-01-02'
RECEIVED = '2020-01-03T08:10:00+00:00'
CATALOG = 'https://data.gov.tw/dataset/11856'
RESOURCE = 'https://www.tpex.org.tw/web/stock/3insti/DAILY_TradE/3itrade_hedge_result.php?l=zh-tw&se=EW&t=D&o=data'
GROUPS = ('外資及陸資不含外資自營商', '外資自營商', '外資及陸資', '投信', '自營商自行買賣', '自營商避險', '自營商')
FIELDS = ['資料日期', '代號', '名稱', *(g+s for g in GROUPS for s in ('買進股數', '賣出股數', '買賣超股數')), '三大法人買賣超股數合計']
# The published total excludes foreign dealers already counted under dealers.
ROW = ['1090102', '1000', '合成公司', '1,100', 1102, -2, 4, 5, -1, 1104, 1107, -3,
       0, 2, -2, 6, 4, 2, 0, 1, -1, 6, 5, 1, -3]


REVISED = [*ROW[:13], 3, -3, *ROW[15:-1], -4]


class InstitutionalImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.raw = self.root/'raw'
        self.raw.mkdir()
        self.manifest = self.raw/'manifest.json'
        self.output = self.root/'normalized.json'
        self.runs = self.root/'runs'

    def capture(self, rows=(ROW,), fields=FIELDS, received=RECEIVED):
        stream = io.StringIO(newline='')
        writer = csv.writer(stream)
        writer.writerows([fields, *rows])
        body = stream.getvalue().encode('utf-8-sig')
        (self.raw/'11856.response').write_bytes(body)
        entry = dict(id=11856, url=RESOURCE, catalog=CATALOG, started_at=received, received_at=received,
                     status='200', exit=0, error='', mime='application/csv;charset=utf-8',
                     bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
        self.manifest.write_text(json.dumps([entry]))
        return entry['sha256']

    def normalize(self, symbol='1000'):
        from local.institutional_import import main
        main(['--manifest', str(self.manifest), '--trade-date', DAY, '--symbols', symbol,
              '--output', str(self.output)])

    def research(self, **kwargs):
        report = run(self.output, ['1000'], history_db=self.root/'ledger.db',
                     output_root=self.runs, **kwargs)
        return audit_bundle(self.runs, report['run'])

    def test_class_and_source_total_remain_separate_locatable_numeric_facts(self):
        checksum = self.capture()
        self.normalize()
        bundle = self.research()
        facts = {f['source_column']: f for f in bundle.facts['facts']}
        self.assertEqual(len(facts), 22)
        for column, value in [('外資及陸資不含外資自營商買進股數', 1100), ('外資自營商買賣超股數', -1),
                              ('投信買進股數', 0), ('三大法人買賣超股數合計', -3)]:
            fact = facts[column]
            self.assertEqual((fact['value'], fact['unit'], fact['kind']), (value, 'shares', 'chip_metric'))
            self.assertEqual((fact['trade_date'], fact['raw_sha256'], fact['row_number']), (DAY, checksum, 2))
            self.assertEqual((fact['source_available_at'], fact['stock_id']), (RECEIVED, 'TW:1000'))
            self.assertEqual(fact['available_at'], fact['recorded_at'])
            self.assertEqual(fact['source']['url'], CATALOG)
        with sqlite3.connect(self.runs/bundle.report['run']/'graph.db') as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM chip_metrics').fetchone(), (22,))
            self.assertEqual(conn.execute('SELECT stock_id FROM document_stocks').fetchall(), [('TW:1000',)])

    def test_full_file_inconsistencies_are_located_before_replacing_success(self):
        self.capture()
        self.normalize()
        before = self.output.read_bytes()
        for position, replacement, cause in [(5, -3, '買賣超'), (9, 1105, '外資及陸資'),
                                             (21, 7, '自營商'), (13, '--', '投信賣出股數'),
                                             (12, -2, '投信買進股數'), (24, -4, '三大法人')]:
            with self.subTest(position=position):
                other = list(ROW)
                other[1], other[position] = '1001', replacement
                if position in (9, 21):  # Both sides shift, so the group net still balances.
                    other[position+1] += 1
                self.capture([ROW, other])
                with self.assertRaisesRegex(ValueError, 'row 3.*'+cause):
                    self.normalize()
                self.assertEqual(self.output.read_bytes(), before)

    def test_bad_receipts_schema_date_or_coverage_preserve_verified_output(self):
        self.capture()
        self.normalize()
        before = self.output.read_bytes()
        for case in ('checksum', 'mime', 'duplicate receipt', 'URL', 'timestamp', 'duplicate row',
                     'renamed column', 'missing column', 'other day', 'missing selection'):
            with self.subTest(case=case):
                self.capture()
                entries = json.loads(self.manifest.read_text())
                if case == 'checksum':
                    (self.raw/'11856.response').write_bytes(b'tampered')
                elif case == 'mime':
                    entries[0]['mime'] = 'text/html'
                elif case == 'duplicate receipt':
                    entries *= 2
                elif case == 'URL':
                    entries[0]['url'] = 'https://example.invalid'
                elif case == 'timestamp':
                    entries[0]['started_at'] = '2020-01-04T00:00:00+00:00'
                elif case == 'duplicate row':
                    self.capture([ROW, ROW])
                elif case == 'renamed column':
                    self.capture(fields=[*FIELDS[:-1], 'changed'])
                elif case == 'missing column':
                    self.capture([ROW[:-1]])
                elif case == 'other day':
                    self.capture([['1090101', *ROW[1:]]])
                else:
                    self.capture([[ROW[0], '1001', *ROW[2:]]])
                if case in ('mime', 'duplicate receipt', 'URL', 'timestamp'):
                    self.manifest.write_text(json.dumps(entries))
                with self.assertRaises(ValueError):
                    self.normalize()
                self.assertEqual(self.output.read_bytes(), before)

    def test_revisions_are_as_recorded_and_a_same_time_conflict_rolls_back(self):
        self.capture()
        self.normalize()
        first = self.research()
        self.normalize()
        repeated = self.research()
        self.assertFalse(repeated.report['registered_snapshot']['inserted'])
        self.assertEqual(repeated.facts['facts'], first.facts['facts'])

        pointer = (self.runs/'latest.json').read_bytes()
        self.output = self.root/'conflicting.json'
        self.capture([REVISED])
        self.normalize()
        with self.assertRaisesRegex(ValueError, 'conflicting same-time'):
            self.research()
        self.assertEqual((self.runs/'latest.json').read_bytes(), pointer)
        with sqlite3.connect(self.root/'ledger.db') as db:
            self.assertEqual(db.execute('SELECT count(*) FROM research_snapshots').fetchone(), (1,))

        self.output = self.root/'later.json'
        self.capture([REVISED], received='2020-01-03T09:00:00+00:00')
        self.normalize()
        later = self.research()
        earlier = self.research(known_at=first.report['known_at'])
        def reported_total(bundle):
            return next(f for f in bundle.facts['facts'] if f['source_column'] == '三大法人買賣超股數合計')
        self.assertEqual((reported_total(earlier)['value'], reported_total(later)['value']), (-3, -4))
        self.assertEqual(earlier.facts, first.facts)
        self.assertEqual(reported_total(later)['id'], reported_total(first)['id'])
        self.assertNotEqual(reported_total(later)['raw_sha256'], reported_total(first)['raw_sha256'])
        with self.assertRaisesRegex(ValueError, 'no as-recorded stock coverage'):
            self.research(known_at=RECEIVED)

    def test_changed_capture_requires_its_own_normalized_file(self):
        self.capture()
        self.normalize()
        before = self.output.read_bytes()
        self.capture([REVISED], received='2020-01-03T09:00:00+00:00')
        with self.assertRaisesRegex(ValueError, 'new output'):
            self.normalize()
        self.assertEqual(self.output.read_bytes(), before)

    def test_full_receipt_conflict_rejected_even_on_disjoint_selection_and_old_cutoff(self):
        other = [ROW[0], '1001', *ROW[2:]]
        self.capture([ROW, other])
        self.normalize()
        first = self.research()
        self.output = self.root/'other.json'
        self.normalize(symbol='1001')
        self.research(known_at=first.report['known_at'])
        self.output = self.root/'different.json'
        self.capture([other])
        self.normalize(symbol='1001')
        with self.assertRaisesRegex(ValueError, 'conflicting same-time'):
            self.research(known_at=first.report['known_at'])

    def test_research_and_immutable_audit_check_chip_cells_against_receipt(self):
        from local.research_history import canonical
        self.capture()
        self.normalize()
        original = json.loads(self.output.read_bytes())
        bundle = self.research()
        for changes in [dict(value=987654, raw_sha256='0'*64), dict(value=987654),
                        dict(unit='lots'), dict(row_number=3), dict(source_column='unknown')]:
            with self.subTest(changes=changes):
                payload = json.loads(canonical(original))
                payload['chip_metrics'][-1].update(changes)
                self.output.write_bytes(canonical(payload))
                with self.assertRaises(ValueError):
                    self.research()
        folder = self.runs/bundle.report['run']
        facts_path = folder/'research-facts.json'
        facts = json.loads(facts_path.read_bytes())
        facts['facts'][-1]['value'] = 987654
        body = canonical(facts)
        facts_path.write_bytes(body)
        report = json.loads((folder/'report.json').read_bytes())
        report['research_facts'].update(sha256=hashlib.sha256(body).hexdigest(), size_bytes=len(body))
        (folder/'report.json').write_bytes(canonical(report))
        with self.assertRaisesRegex(ValueError, 'chip'):
            audit_bundle(self.runs, bundle.report['run'])

    def test_initial_projection_and_its_acquisition_must_derive_from_the_capture(self):
        self.capture()
        self.normalize()
        original = json.loads(self.output.read_bytes())
        for field in ('metric', 'company', 'original', 'version', 'receipt'):
            with self.subTest(field=field):
                data = json.loads(json.dumps(original))
                if field == 'metric':
                    data['chip_metrics'][0]['value'] += 1
                elif field == 'company':
                    data['stocks'][0]['name'] = '另一公司'
                elif field == 'original':
                    data['source_csv_b64'] = 'dGVzdA=='
                elif field == 'version':
                    del data['metadata']['adapter_version']
                else:
                    data['metadata']['source_snapshots'][0]['resource_url'] = 'https://example.org/other'
                self.output.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, 'chip'):
                    self.research()
                self.assertFalse((self.runs/'latest.json').exists())

    def test_portable_restore_replays_archived_chip_snapshot(self):
        from local.portable_backup import main
        self.capture()
        self.normalize()
        original = self.research()
        archive = self.root/'archive'
        restored = self.root/'restored'
        with self.assertRaises(SystemExit):
            main(['create', '--ledger', str(self.root/'ledger.db'), '--runs', str(self.runs),
                  '--input', str(self.output), '--raw', str(self.raw/'11856.response'), '--output', str(archive)])
        main(['create', '--ledger', str(self.root/'ledger.db'), '--runs', str(self.runs),
              '--input', str(self.output), '--raw', str(self.raw), '--output', str(archive)])
        main(['restore', '--bundle', str(archive), '--destination', str(restored)])
        self.assertEqual(audit_bundle(restored/'runs', original.report['run']).facts, original.facts)

    def test_later_source_row_keeps_master_stock_identity_and_attribution(self):
        master = dict(stock_id='TW:1000', ticker='1000', market='TW', name='甲公司全名', industry='01',
                      source_id='master', source_url='https://example.invalid/master', attribution='主檔署名')
        self.output.write_text(json.dumps(dict(stocks=[master], sources=[], documents=[], chip_metrics=[],
                                       financial_metrics=[], metadata=dict(observed_at='2019-12-31T00:00:00Z'))))
        first = self.research()
        self.output = self.root/'latest-input.json'
        self.capture([ROW])
        self.normalize()
        for bundle in (self.research(), self.research(known_at=first.report['known_at'])):
            node, = [n for n in bundle.graphs['TW:1000']['nodes'] if n['type'] == 'stock']
            self.assertEqual((node['label'], node['industry'], node['source_url'], node['attribution']),
                             ('甲公司全名', '01', master['source_url'], '主檔署名'))

    def test_semantic_input_contains_only_the_linked_document(self):
        class Encoder:
            def __init__(self):
                self.seen = []

            def get_sentence_embedding_dimension(self):
                return 2

            def encode(self, texts, **options):
                self.seen.extend(texts)
                return [[0.5, 0.1] for text in texts]

        self.capture()
        self.normalize()
        encoder = Encoder()
        bundle = self.research(analysis='semantic', encoder=encoder, model='test/synthetic', revision='fixture')
        document, = json.loads(self.output.read_bytes())['documents']
        self.assertEqual(encoder.seen, [document['title']+'\n'+document['content']])
        self.assertNotIn('1102', encoder.seen[0])
        self.assertEqual(len(bundle.facts['facts']), 22)

    def test_invalid_csv_quoting_is_a_located_input_error(self):
        self.capture()
        body = (self.raw/'11856.response').read_bytes() + b'"unfinished'
        (self.raw/'11856.response').write_bytes(body)
        receipts = json.loads(self.manifest.read_bytes())
        receipts[0].update(bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
        self.manifest.write_text(json.dumps(receipts))
        with self.assertRaisesRegex(ValueError, '11856.*3'):
            self.normalize()
        self.assertFalse(self.output.exists())

    def test_other_sources_cannot_claim_chip_identity_with_an_earlier_cutoff(self):
        self.capture()
        self.normalize()
        first = self.research()
        original = json.loads(self.output.read_bytes())
        for field in ('stock', 'metric', 'document', 'receipt'):
            with self.subTest(field=field):
                stock = original['stocks'][0]
                data = dict(stocks=[{k: stock[k] for k in ('stock_id', 'market', 'name', 'ticker')}],
                            metadata=dict(observed_at='2020-01-04T11:00:00Z'),
                            sources=[dict(source_id='other', provider='test')])
                if field == 'stock':
                    data['stocks'] = [stock]
                elif field == 'metric':
                    data['financial_metrics'] = [dict(original['chip_metrics'][0], source_id='other',
                                                       period_end=DAY, period_type='day')]
                elif field == 'document':
                    data['documents'] = [dict(original['documents'][0], source_id='other')]
                else:
                    data['metadata']['source_snapshots'] = original['metadata']['source_snapshots']
                self.output.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, 'chip'):
                    self.research(known_at=first.report['known_at'])

    def test_deleted_chip_evidence_cannot_turn_a_bundle_into_an_empty_version(self):
        from local.research_history import canonical
        self.capture()
        self.normalize()
        original = self.research()
        folder = self.runs/original.report['run']
        next((folder/'chips').iterdir()).unlink()
        with self.assertRaisesRegex(ValueError, 'chip'):
            audit_bundle(self.runs, original.report['run'])
        facts = original.facts
        facts.update(facts=[], normalized_snapshots=[])
        facts['coverage']['TW:1000']['chip_metric'] = 0
        body = canonical(facts)
        (folder/'research-facts.json').write_bytes(body)
        report = original.report
        report['quality']['snapshots'] = []
        report['quality']['counts']['chip_metrics'] = 0
        report['research_facts'].update(sha256=hashlib.sha256(body).hexdigest(), size_bytes=len(body), count=0)
        (folder/'report.json').write_bytes(canonical(report))
        with self.assertRaisesRegex(ValueError, 'chip'):
            audit_bundle(self.runs, original.report['run'])

    def test_equivalent_retrieval_time_offsets_do_not_conflict(self):
        self.capture()
        self.normalize()
        first = self.research()
        self.output = self.root/'taipei.json'
        self.capture(received='2020-01-03T16:10:00+08:00')
        self.normalize()
        repeated = self.research()
        self.assertEqual(first.facts['facts'], repeated.facts['facts'])

    def test_invalid_date_on_unselected_row_reports_its_location(self):
        self.capture([ROW, ['1090230', '1001', *ROW[2:]]])
        with self.assertRaisesRegex(ValueError, '11856 row 3'):
            self.normalize()

    def test_foreign_dealers_cannot_exceed_dealer_total_on_either_side(self):
        for buy, sell in ((7, 5), (4, 6)):
            with self.subTest(buy=buy, sell=sell):
                row = list(ROW)
                row[6:12] = [buy, sell, buy-sell, 1100+buy, 1102+sell, buy-sell-2]
                self.capture([row])
                with self.assertRaisesRegex(ValueError, 'row 2.*外資自營商'):
                    self.normalize()
                self.assertFalse(self.output.exists())

    def test_restore_requires_each_receipt_next_to_the_correct_response(self):
        from local.portable_backup import main
        self.capture()
        self.normalize()
        self.research()
        first_raw, first_input = self.raw, self.output
        self.raw = self.root/'other'
        self.raw.mkdir()
        self.manifest = self.raw/'manifest.json'
        self.output = self.root/'other.json'
        self.capture([REVISED], received='2020-01-03T09:00:00+00:00')
        self.normalize()
        self.research()
        left, right = first_raw/'11856.response', self.raw/'11856.response'
        a, b = left.read_bytes(), right.read_bytes()
        archive = self.root/'archive'
        args = ['create', '--ledger', str(self.root/'ledger.db'), '--runs', str(self.runs),
                '--input', str(first_input), '--input', str(self.output), '--raw', str(first_raw),
                '--raw', str(self.raw), '--output', str(archive)]
        left.write_bytes(b)
        right.write_bytes(a)
        with self.assertRaises(SystemExit):
            main(args)
        self.assertFalse(archive.exists())
        left.write_bytes(a)
        right.write_bytes(b)
        main(args)
        restored = self.root/'restored'
        main(['restore', '--bundle', str(archive), '--destination', str(restored)])
        self.manifest = restored/'raw/other/manifest.json'
        self.normalize()

    def test_another_writer_can_claim_the_output_during_flush(self):
        import os
        from unittest.mock import patch
        self.capture()
        original_fsync = os.fsync

        def concurrent_write(fd):
            original_fsync(fd)
            with self.output.open('xb') as handle:
                handle.write(b'other completed capture')

        with patch('os.fsync', side_effect=concurrent_write), self.assertRaisesRegex(ValueError, 'new output'):
            self.normalize()
        self.assertEqual(self.output.read_bytes(), b'other completed capture')
        self.assertEqual(set(self.root.iterdir()), {self.output, self.raw})

    def test_visible_chip_document_cannot_lose_one_of_two_issuer_captures(self):
        from local.research_history import canonical
        self.capture([ROW, [ROW[0], '1001', *ROW[2:]]])
        self.normalize()
        first = self.research()
        sha = first.report['registered_snapshot']['sha256']
        self.output = self.root/'other.json'
        self.normalize(symbol='1001')
        report = run(self.output, ['1000', '1001'], history_db=self.root/'ledger.db', output_root=self.runs)
        bundle = audit_bundle(self.runs, report['run'])
        nodes = bundle.graphs['TW:1000']['nodes']
        self.assertTrue(any(n.get('input_snapshot_sha256') == sha for n in nodes))
        folder = self.runs/report['run']
        (folder/'chips'/f'{sha}.json').unlink()
        facts = bundle.facts
        facts['normalized_snapshots'] = [s for s in facts['normalized_snapshots'] if s['sha256'] != sha]
        facts['facts'] = [f for f in facts['facts'] if f['input_snapshot_sha256'] != sha]
        facts['coverage']['TW:1000']['chip_metric'] = 0
        report['quality']['snapshots'] = facts['normalized_snapshots']
        report['quality']['counts']['chip_metrics'] = 22
        report['quality']['counts']['documents'] = 1
        body = canonical(facts)
        (folder/'research-facts.json').write_bytes(body)
        report['research_facts'].update(sha256=hashlib.sha256(body).hexdigest(), size_bytes=len(body), count=22)
        (folder/'report.json').write_bytes(canonical(report))
        with self.assertRaisesRegex(ValueError, 'chip'):
            audit_bundle(self.runs, report['run'])

    def test_custom_metric_and_extra_fields_still_replay(self):
        source = dict(source_id='synthetic', provider='test')
        stock = dict(stock_id='TW:1000', name='合成公司', ticker='1000', market='TW')
        metric = dict(stock_id='TW:1000', source_id='synthetic', metric='tpex_institutional_net',
                      trade_date=DAY, unit='shares', value=100, available_at=RECEIVED)
        data = dict(stocks=[stock], sources=[source], chip_metrics=[metric], metadata=dict(observed_at=RECEIVED),
                    source_csv_b64='dGVzdA==', acquisition_b64='dGVzdA==')
        self.output.write_text(json.dumps(data))
        bundle = self.research()
        self.assertEqual(bundle.facts['facts'][0]['metric'], metric['metric'])
        self.assertEqual(self.research().facts['facts'], bundle.facts['facts'])

    def test_manifest_source_matches_the_visible_chip_observations(self):
        from local.research_history import canonical
        self.capture()
        self.normalize()
        bundle = self.research()
        folder = self.runs/bundle.report['run']
        source, = bundle.manifest['sources']
        for rows in ([], [source, source], [dict(source, provider='other')],
                     [dict(source, license_type='other')], [dict(source, url='https://example.org')]):
            with self.subTest(rows=rows):
                body = canonical(dict(bundle.manifest, sources=rows))
                (folder/'data/manifest.json').write_bytes(body)
                report = dict(bundle.report, manifest_sha256=hashlib.sha256(body).hexdigest())
                (folder/'report.json').write_bytes(canonical(report))
                with self.assertRaisesRegex(ValueError, 'chip'):
                    audit_bundle(self.runs, report['run'])
