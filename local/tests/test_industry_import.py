"""Quarterly issuer classifications through the private CLI and archived research."""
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

HEADER = ('出表日期 年度 季別 公司代號 公司名稱 產業別 基本每股盈餘(元) 普通股每股面額 '
          '營業收入 營業利益 營業外收入及支出 稅後淨利').split()
ROW = ['1091014', '109', '3', '1000', '甲公司', '服務,合成', '99', '10', '100', '50', '3', '25']
OBSERVED = '2020-10-15T00:00:00Z'


def industry_csv(*rows, header=HEADER):
    data = io.StringIO(newline='')
    csv.writer(data).writerows([header, *rows])
    return data.getvalue()


class IndustryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifest = self.root/'raw/manifest.json'
        self.manifest.parent.mkdir()
        self.output = self.root/'normalized.json'
        self.db = self.root/'history.db'
        self.runs = self.root/'runs'
        self.dataset = 20756

    def capture(self, *rows, observed=OBSERVED, header=HEADER):
        body = industry_csv(*rows, header=header).encode('utf-8-sig')
        dataset = self.dataset
        filename = {20756: 't187ap14_L', 20757: 't187ap14_O', 18415: 't187ap04_L'}[dataset]
        self.response = self.manifest.parent/f'{dataset}.response'
        self.response.write_bytes(body)
        entry = dict(id=dataset, catalog=f'https://data.gov.tw/dataset/{dataset}',
                     url=f'https://mopsfin.twse.com.tw/opendata/{filename}.csv',
                     status='200', exit=0, error='', mime='text/csv', started_at=observed, received_at=observed,
                     bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
        self.manifest.write_text(json.dumps([entry]))
        return entry['sha256']

    def normalize(self):
        from local.industry_import import main
        main(['--dataset', str(self.dataset), '--manifest', str(self.manifest), '--output', str(self.output)])
        return json.loads(self.output.read_bytes())

    def research(self, symbols=('1000',), **kwargs):
        report = run(self.output, list(symbols), history_db=self.db, output_root=self.runs, **kwargs)
        return audit_bundle(self.runs, report['run'])

    def test_two_markets_preserve_explicit_classification_and_logical_row_without_metrics(self):
        for self.dataset, market in [(20756, 'twse'), (20757, 'tpex')]:
            with self.subTest(dataset=self.dataset):
                self.output = self.root/f'{market}.json'
                sha = self.capture(ROW, [*ROW[:3], '2000', '乙公司', '<script>文字</script>', *ROW[6:]])
                result = self.normalize()
                self.assertEqual(self.normalize(), result)
                self.assertEqual(result['metadata']['raw_row_count'], 2)
                self.assertEqual(len(result['stocks']), 2)
                self.assertFalse(result['financial_metrics'] or result['chip_metrics'])
                first, second = result['documents']
                self.assertEqual(first['industry'], '服務,合成')
                self.assertEqual(second['document_id'], f'{market}-industry-{self.dataset}:2000:2020-09-30')
                self.assertEqual(second['industry'], '<script>文字</script>')
                self.assertEqual(second['stock_ids'], ['TW:2000'])
                self.assertEqual(second['relation_basis'], 'source_reported_industry')
                self.assertEqual((second['raw_sha256'], second['source_column'], second['row_number']),
                                 (sha, '產業別', 3))
                self.assertEqual(second['source_report_date'], '2020-10-14')
                self.assertEqual(second['availability_basis'], 'observed_at_retrieval_not_original_publication')
                self.assertNotIn('99', second['content'])

    def test_full_capture_validation_stops_at_the_bad_row_without_overwriting(self):
        self.capture(ROW)
        self.normalize()
        old = self.output.read_bytes()
        for col, bad in [(0, '1091016'), (0, '1090929'), (1, '108'), (2, '2'), (2, '0'),
                         (3, '1000'), (3, 'A123'), (4, '--'), (5, 'N/A'), (5, ''), (5, '甲\x00')]:
            with self.subTest(col=col, bad=bad):
                other = [*ROW[:3], '3000', *ROW[4:]]
                other[col] = bad
                self.capture(ROW, other)
                with self.assertRaisesRegex(ValueError, '20756 row 3'):
                    self.normalize()
                self.assertEqual(self.output.read_bytes(), old)
        for header, rows, reason in [(HEADER[::-1], [ROW], 'header'), (HEADER, [], 'empty'),
                                     (HEADER, [ROW[:-1]], 'row 2')]:
            with self.subTest(reason=reason):
                self.capture(*rows, header=header)
                with self.assertRaisesRegex(ValueError, reason):
                    self.normalize()
        self.capture(ROW)
        self.response.write_bytes(b'damaged')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.normalize()
        self.assertEqual(self.output.read_bytes(), old)

    def test_visible_classification_and_stock_have_auditable_locations(self):
        sha = self.capture(ROW)
        payload = self.normalize()
        first = self.research()
        self.assertFalse(first.facts['facts'])
        graph = first.graphs['TW:1000']
        doc, = [n for n in graph['nodes'] if n['type'] == 'industry_report']
        stock, = [n for n in graph['nodes'] if n['type'] == 'stock']
        for node, column in ((stock, '公司代號'), (doc, '產業別')):
            self.assertEqual((node['row_number'], node['source_column'], node['raw_sha256']), (2, column, sha))
        for field in ('industry', 'relation_basis', 'source_report_date', 'period_end', 'availability_basis',
                      'published_at', 'source_url', 'license_url', 'attribution'):
            self.assertEqual(doc[field], payload['documents'][0][field])
        record = first.report['registered_snapshot']
        self.assertEqual(doc['input_snapshot_sha256'], record['sha256'])
        self.assertEqual(doc['registered_at'], record['recorded_at'])
        folder = self.runs/first.report['run']
        with sqlite3.connect(folder/'graph.db') as db:
            self.assertEqual(db.execute('SELECT content FROM documents').fetchall(), [(doc['description'],)])
        self.assertEqual((folder/'industry'/(record['sha256']+'.json')).read_bytes(), self.output.read_bytes())
        self.assertFalse(self.research().report['registered_snapshot']['inserted'])

    def test_rewritten_normalized_classification_and_conflicting_same_time_are_rejected(self):
        self.capture(ROW)
        data = self.normalize()
        original = self.research()
        latest = (self.runs/'latest.json').read_bytes()
        self.output = self.root/'tamper.json'
        data['documents'][0].update(industry='自行推測', content='自行推測')
        self.output.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'industry'):
            self.research(known_at=original.report['known_at'])
        self.output = self.root/'conflict.json'
        self.capture([*ROW[:5], '同時矛盾', *ROW[6:]])
        self.normalize()
        with self.assertRaisesRegex(ValueError, 'conflicting same-time'):
            self.research(known_at=original.report['known_at'])
        self.assertEqual((self.runs/'latest.json').read_bytes(), latest)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM research_snapshots').fetchone()[0], 1)
        audit_bundle(self.runs, original.report['run'])

    def test_master_identity_is_separate_from_replayed_quarter_and_later_revision(self):
        master = dict(stock_id='TW:1000', ticker='1000', market='TW', name='主檔全名', industry='01',
                      source_id='master', source_url='https://example.invalid/master', attribution='公司主檔')
        self.output.write_text(json.dumps(dict(stocks=[master], sources=[], documents=[], chip_metrics=[],
                                      financial_metrics=[], metadata=dict(observed_at='2020-07-01T00:00:00Z'))))
        self.research()
        def register(name, row, observed):
            self.output = self.root/name
            self.capture(row, observed=observed)
            self.normalize()
            return self.research()
        def sectors(bundle):
            nodes = bundle.graphs['TW:1000']['nodes']
            stock, = [node for node in nodes if node['type'] == 'stock']
            self.assertEqual((stock['label'], stock['industry'], stock['source_id']), ('主檔全名', '01', 'master'))
            return {n['period_end']: n['industry'] for n in nodes if n['type'] == 'industry_report'}
        first = register('first.json', ROW, OBSERVED)
        self.assertEqual(sectors(first), {'2020-09-30': ROW[5]})
        revised = register('next.json', [*ROW[:5], '新版', *ROW[6:]], '2020-10-16T00:00:00Z')
        self.assertEqual(sectors(revised), {'2020-09-30': '新版'})
        late = register('late.json', [*ROW[:5], '較早版本', *ROW[6:]], '2020-10-14T00:00:00Z')
        self.assertEqual(sectors(late), sectors(revised))
        q2 = register('q2.json', ['1090714', '109', '2', *ROW[3:]], '2020-07-15T00:00:00Z')
        self.assertEqual(sectors(q2), {'2020-06-30': ROW[5], '2020-09-30': '新版'})
        self.assertEqual(sectors(self.research(known_at=first.report['known_at'])), sectors(first))

    def test_portable_archive_requires_receipt_and_response_in_the_same_directory(self):
        from local.portable_backup import main
        self.capture(ROW)
        self.normalize()
        first = self.research()
        archive = self.root/'backup'
        args = ['create', '--ledger', str(self.db), '--runs', str(self.runs),
                '--input', str(self.output), '--output', str(archive)]
        with self.assertRaises(SystemExit):
            main([*args, '--raw', str(self.response)])
        main([*args, '--raw', str(self.manifest.parent)])
        destination = self.root/'restored'
        main(['restore', '--bundle', str(archive), '--destination', str(destination)])
        restored = audit_bundle(destination/'runs', first.report['run'])
        self.assertEqual(restored.report_sha256, first.report_sha256)

    def test_rehashed_graph_must_match_the_archived_industry_evidence(self):
        from local.research_history import canonical
        self.capture(ROW)
        self.normalize()
        self.research()
        from local.announcement_import import FIELDS, main
        self.dataset = 18415
        self.capture(['1091015', '1091014', '103000', '1000', '甲公司', '合成主旨', '條款', '1091014', '公告'],
                     header=FIELDS, observed='2020-10-16T00:00:00Z')
        self.output = self.root/'announcement.json'
        main(['--dataset', str(self.dataset), '--manifest', str(self.manifest), '--output', str(self.output)])
        result = self.research()
        folder = self.runs/result.report['run']
        graph = result.graphs['TW:1000']
        doc, = [n for n in graph['nodes'] if n['type'] == 'industry_report']
        entry, = result.manifest['stocks']
        stock, = [n for n in graph['nodes'] if n['type'] == 'stock']
        changes = [dict(relation_basis='hypothesis'), dict(industry='推測'), dict(raw_sha256='0'*64),
                   dict(period_end='2020-06-30'), dict(source_column='公司代號'), dict(row_number=2.0)]
        cases = [(doc, change) for change in changes]
        cases.extend([(stock, dict(industry='推測')), (stock, dict(relation_basis='source_reported_industry'))])
        news, = [n for n in graph['nodes'] if n['type'] == 'news']
        cases.append((news, dict(industry='推測', relation_basis='source_reported_industry')))
        for target, change in cases:
            with self.subTest(node=target['type'], change=change):
                nodes = [dict(n, **change) if n is target else n for n in graph['nodes']]
                body = canonical(dict(graph, nodes=nodes))
                (folder/entry['path']).write_bytes(body)
                entry['sha256'] = hashlib.sha256(body).hexdigest()
                manifest = canonical(result.manifest)
                (folder/'data/manifest.json').write_bytes(manifest)
                result.report['manifest_sha256'] = hashlib.sha256(manifest).hexdigest()
                (folder/'report.json').write_bytes(canonical(result.report))
                with self.assertRaisesRegex(ValueError, 'archived observation'):
                    audit_bundle(self.runs, result.report['run'])

    def test_an_industry_source_cannot_bypass_review_with_only_a_document_id(self):
        self.capture(ROW)
        payload = self.normalize()
        data = dict(stocks=[dict(stock_id='TW:1000', ticker='1000', market='TW', name='甲公司')],
                    metadata=dict(observed_at=OBSERVED), sources=[dict(source_id='other', provider='合成')],
                    documents=[dict(document_id=payload['documents'][0]['document_id'], source_id='other',
                                    title='自行推測', stock_ids=['TW:1000'], doc_type='news', published_at=OBSERVED)])
        self.output.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'industry'):
            self.research()

    def test_later_file_missing_an_issuer_preserves_its_previous_observation(self):
        second = [*ROW[:3], '2000', '乙公司', *ROW[5:]]
        self.capture(ROW, second)
        self.normalize()
        previous = self.research(['1000', '2000'])
        self.output = self.root/'latest.json'
        self.capture(ROW, observed='2020-10-17T00:00:00Z')
        self.normalize()
        latest = self.research(['1000', '2000'])
        self.assertEqual(latest.graphs['TW:2000']['nodes'], previous.graphs['TW:2000']['nodes'])
        self.assertEqual(len(latest.report['quality']['snapshots']), 2)
