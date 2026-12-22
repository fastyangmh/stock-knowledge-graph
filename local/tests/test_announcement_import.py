"""Official announcement rows through the private import, research and bundle audit interfaces."""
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

FIELDS = ['出表日期', '發言日期', '發言時間', '公司代號', '公司名稱', '主旨', '符合條款', '事實發生日', '說明']
BODY = '第一行,「合成」\r\n<script>fake()</script> javascript:test() 乙公司(2000)'
ROW = ['1090103', '1090102', '70501', '1000', '甲公司', '<img src=x>合成公告', '第20款', '1090201', BODY]
RECEIVED = '2020-01-03T01:00:00+00:00'


def announcement_csv(*rows, header=FIELDS):
    stream = io.StringIO(newline='')
    csv.writer(stream).writerows([header, *rows])
    return stream.getvalue()


class AnnouncementTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.raw = self.root/'raw'
        self.raw.mkdir()
        self.manifest = self.raw/'manifest.json'
        self.output = self.root/'out.json'
        self.runs = self.root/'runs'
        self.dataset = 18418

    def capture(self, rows, header=FIELDS, received=RECEIVED):
        body = announcement_csv(*rows, header=header).encode('utf-8-sig')
        sha = hashlib.sha256(body).hexdigest()
        filename = 't187ap04_' + ('O' if self.dataset == 18418 else 'L') + '.csv'
        (self.raw/f'{self.dataset}.response').write_bytes(body)
        entry = dict(id=self.dataset, catalog=f'https://data.gov.tw/dataset/{self.dataset}',
                     url='https://mopsfin.twse.com.tw/opendata/'+filename, status='200', exit=0, error='',
                     mime='text/csv', started_at=received, received_at=received, bytes=len(body), sha256=sha)
        self.manifest.write_text(json.dumps([entry]))
        return sha

    def normalize(self, *extra):
        from local.announcement_import import main
        main(['--dataset', str(self.dataset), '--manifest', str(self.manifest), '--output', str(self.output), *extra])
        return json.loads(self.output.read_bytes())

    def research(self, symbols=('1000',), **kwargs):
        result = run(self.output, list(symbols), history_db=self.root/'ledger.db', output_root=self.runs, **kwargs)
        return audit_bundle(self.runs, result['run'])

    def test_duplicate_quoted_plain_text_has_one_source_scoped_identity_and_no_numeric_facts(self):
        sha = self.capture([ROW, ROW])
        payload = self.normalize()
        doc, = payload['documents']
        self.assertEqual(doc['content'], BODY)
        self.assertEqual(doc['stock_ids'], ['TW:1000'])
        self.assertEqual(doc['published_at'], '2020-01-02T07:05:01+08:00')
        self.assertEqual(doc['available_at'], RECEIVED)
        locator, = payload['metadata']['records']
        self.assertEqual((locator['csv_records'], locator['event_date'], locator['clause']),
                         ([2, 3], '2020-02-01', '第20款'))
        self.assertEqual(payload['metadata']['source_snapshots'][0]['sha256'], sha)
        bundle = self.research()
        self.assertFalse(bundle.facts['facts'])
        with sqlite3.connect(self.runs/bundle.report['run']/'graph.db') as db:
            self.assertEqual(db.execute('SELECT document_id, title, content FROM documents').fetchall(),
                             [(doc['document_id'], ROW[5], BODY)])
        self.assertEqual(self.normalize(), payload)
        self.assertFalse(self.research().report['registered_snapshot']['inserted'])
        with self.assertRaisesRegex(ValueError, 'no as-recorded stock coverage'):
            self.research(known_at=RECEIVED)

    def review(self, sha, record, **fields):
        p = self.root/'review.json'
        p.write_text(json.dumps(dict(raw_sha256=sha, record=record, **fields)))
        return ['--record', str(record), '--review', str(p)]

    def test_only_explicit_evidenced_company_links_share_a_single_document(self):
        sha = self.capture([ROW, [*ROW[:2], '123400', *ROW[3:]]])
        link = dict(ticker='2000', name='乙公司', evidence='乙公司(2000)')
        payload = self.normalize(*self.review(sha, 2, links=[link]))
        self.assertEqual([d['stock_ids'] for d in payload['documents']], [['TW:1000', 'TW:2000']])
        self.assertEqual(payload['metadata']['records'][0]['reviewed_links'], [link])
        bundle = self.research(['1000', '2000'])
        did = payload['documents'][0]['document_id']
        for graph in bundle.graphs.values():
            self.assertIn('doc:'+did, [node['id'] for node in graph['nodes']])
        before = self.output.read_bytes()
        for invalid in [dict(link, evidence='不存在'), dict(link, ticker='2001'), dict(link, name='別家公司')]:
            with self.assertRaisesRegex(ValueError, 'link'):
                self.normalize(*self.review(sha, 2, links=[invalid]))
            self.assertEqual(self.output.read_bytes(), before)
        with self.assertRaisesRegex(ValueError, 'review'):
            self.normalize(*self.review('0'*64, 2, links=[link]))

    def test_company_name_in_announcement_can_be_resolved_by_explicit_company_record(self):
        named_only = [*ROW[:-1], '1.證券名稱:\r\n乙公司 普通股']
        corroborating = [*ROW[:3], '2000', '乙公司', *ROW[5:]]
        sha = self.capture([named_only, corroborating])
        link = dict(ticker='2000', name='乙公司', evidence='乙公司 普通股', company_record=3)
        payload = self.normalize(*self.review(sha, 2, links=[link]))
        self.assertEqual(payload['documents'][0]['stock_ids'], ['TW:1000', 'TW:2000'])
        audited = self.research(['1000', '2000'])
        for ticker, row in [('1000', 2), ('2000', 3)]:
            stock = next(n for n in audited.graphs['TW:'+ticker]['nodes'] if n['id'] == 'stock:TW:'+ticker)
            self.assertEqual((stock['source_id'], stock['raw_sha256'], stock['row_number'], stock['source_column']),
                             ('tpex-mops-18418', sha, row, '公司代號'))
            self.assertEqual(stock['source_url'], 'https://data.gov.tw/dataset/18418')
            self.assertTrue(stock['attribution'] and stock['license_url'])
        with self.assertRaisesRegex(ValueError, 'company record'):
            self.normalize(*self.review(sha, 2, links=[dict(link, company_record=2)]))

    def test_schema_drift_receipt_damage_and_collisions_leave_the_last_success_replayable(self):
        self.capture([ROW])
        self.normalize()
        original = self.research()
        before, latest = self.output.read_bytes(), (self.runs/'latest.json').read_bytes()
        for label, fields, rows in [
            ('column change', [*FIELDS[:-1], 'other'], [ROW]), ('missing value', FIELDS, [[*ROW[:-1], '']]),
            ('bad day', FIELDS, [[*ROW[:7], '1090231', ROW[8]]]), ('bad time', FIELDS, [[*ROW[:2], '297501', *ROW[3:]]]),
            ('future publication', FIELDS, [[ROW[0], '1090104', *ROW[2:]]]),
            ('unselected same-time conflict', FIELDS, [ROW, [*ROW[:-1], 'another text']]),
            ('bytes mismatch', FIELDS, [ROW]), ('changed normalized output', FIELDS, [[*ROW[:-1], 'changed']])]:
            with self.subTest(label=label):
                self.capture(rows, fields)
                if label == 'bytes mismatch':
                    (self.raw/'18418.response').write_bytes(b'tampered')
                with self.assertRaises(ValueError):
                    self.normalize('--record', '2')
                self.assertEqual(self.output.read_bytes(), before)
        self.output = self.root/'conflict.json'
        self.capture([[*ROW[:-1], 'different same timestamp']])
        self.normalize()
        with self.assertRaisesRegex(ValueError, 'conflicting same-time'):
            self.research()
        self.assertEqual((self.runs/'latest.json').read_bytes(), latest)
        self.assertEqual(audit_bundle(self.runs, original.report['run']).report_sha256, original.report_sha256)

    def test_two_publishers_repeating_the_same_text_have_two_traceable_documents(self):
        for dataset in (18418, 18415):
            self.dataset = dataset
            self.capture([ROW])
            self.output = self.root/f'{dataset}.json'
            self.normalize()
            self.research()
        repeated = self.research()
        self.assertFalse(repeated.report['registered_snapshot']['inserted'])
        nodes = [n for n in repeated.graphs['TW:1000']['nodes'] if n['id'].startswith('doc:')]
        self.assertEqual({n['id'] for n in nodes}, {'doc:tpex:18418:1000:1090102:070501',
                                                    'doc:twse:18415:1000:1090102:070501'})

    def test_disjoint_announcement_selections_conflict_by_full_receipt(self):
        other = [*ROW[:3], '2000', '乙公司', *ROW[5:]]
        self.capture([ROW, other])
        self.normalize('--record', '2')
        first = self.research()
        self.output = self.root/'other.json'
        self.normalize('--record', '3')
        self.research(known_at=first.report['known_at'])
        self.output = self.root/'changed.json'
        self.capture([other])
        self.normalize()
        with self.assertRaisesRegex(ValueError, 'conflicting same-time'):
            self.research(known_at=first.report['known_at'])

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

    def test_company_mentioned_by_name_without_review_cannot_gain_a_link_during_research(self):
        other = [*ROW[:3], '2000', '乙公司', *ROW[5:]]
        self.capture([[*ROW[:-1], '乙公司 普通股'], other])
        payload = self.normalize()
        payload['documents'][0]['stock_ids'].append('TW:2000')
        self.output.write_text(json.dumps(payload))
        with self.assertRaisesRegex(ValueError, 'reviewed links'):
            self.research(['2000'])

    def test_reviewed_correction_and_withdrawal_follow_original_id_and_replay_cutoffs(self):
        rows = [ROW, [*ROW[:2], '121000', *ROW[3:5], '更正原公告', *ROW[6:]],
                [*ROW[:2], '160000', *ROW[3:5], '撤回同日公告', *ROW[6:]],
                [*ROW[:2], '190000', *ROW[3:5], '重新發布公告', *ROW[6:]]]
        sha = self.capture(rows)
        original = self.normalize(*self.review(sha, 2, links=[dict(ticker='2000', name='乙公司', evidence='乙公司(2000)')]))
        first = self.research()
        did = original['documents'][0]['document_id']
        previous, parent = first, self.output
        for index, action, title in [(3, 'correct', '更正原公告'), (4, 'withdraw', '撤回同日公告'),
                                     (5, 'republish', '重新發布公告')]:
            self.output = self.root/f'{action}.json'
            revision = dict(action=action, target_document_id=did, evidence=title,
                            target_snapshot_sha256=previous.report['registered_snapshot']['sha256'])
            self.normalize(*self.review(sha, index, revision=revision), '--parent', str(parent))
            previous = self.research(['2000'], enable_source_revisions=True)
            parent = self.output
            docs = [n for n in previous.graphs['TW:2000']['nodes'] if n['id'].startswith('doc:')]
            self.assertEqual([(n['id'], n['label']) for n in docs], [('doc:'+did, title)] if action != 'withdraw' else [])
            self.assertEqual(previous.report['quality']['source_revisions'][-1]['notice']['action'], action)
            self.assertFalse(self.research().report['registered_snapshot']['inserted'])
        early = self.research(known_at=first.report['known_at'])
        self.assertIn(ROW[5], [n['label'] for n in early.graphs['TW:1000']['nodes']])
        self.assertEqual(audit_bundle(self.runs, first.report['run']).report_sha256, first.report_sha256)

    def test_unreviewed_refresh_preserves_reviewed_links_and_parent_for_withdrawal(self):
        rows = [ROW, [*ROW[:2], '121000', *ROW[3:5], '撤回原公告', *ROW[6:]]]
        sha = self.capture(rows)
        link = dict(ticker='2000', name='乙公司', evidence='乙公司(2000)')
        parent = self.output
        payload = self.normalize(*self.review(sha, 2, links=[link]))
        first = self.research(['2000'])
        self.output = self.root/'batch.json'
        self.capture(rows, received='2020-01-04T01:00:00+00:00')
        self.normalize()
        refreshed = self.research(['2000'])
        did = 'doc:'+payload['documents'][0]['document_id']
        def node(bundle):
            return next(n for n in bundle.graphs['TW:2000']['nodes'] if n['id'] == did)
        self.assertEqual(node(refreshed), node(first))
        self.output = self.root/'withdraw.json'
        revision = dict(action='withdraw', target_document_id=did[4:], evidence='撤回原公告',
                        target_snapshot_sha256=first.report['registered_snapshot']['sha256'])
        self.normalize(*self.review(sha, 3, revision=revision), '--parent', str(parent))
        withdrawn = self.research(['2000'], enable_source_revisions=True)
        self.assertNotIn(did, [n['id'] for n in withdrawn.graphs['TW:2000']['nodes']])
        self.assertEqual(node(self.research(['2000'], known_at=first.report['known_at'])), node(first))

    def test_archive_requires_both_capture_files_and_review(self):
        from local.portable_backup import main
        sha = self.capture([ROW])
        self.normalize(*self.review(sha, 2, links=[dict(name='乙公司', ticker='2000', evidence='乙公司(2000)')]))
        first = self.research(['1000', '2000'])
        archive = self.root/'backup'
        args = ['create', '--ledger', str(self.root/'ledger.db'), '--runs', str(self.runs),
                '--input', str(self.output), '--output', str(archive)]
        with self.assertRaises(SystemExit):
            main([*args, '--raw', str(self.raw)])
        review = ['--raw', str(self.root/'review.json')]
        with self.assertRaises(SystemExit):
            main([*args, '--raw', str(self.raw/'18418.response'), *review])
        main([*args, '--raw', str(self.raw), *review])
        main(['restore', '--bundle', str(archive), '--destination', str(self.root/'restored')])
        restored = audit_bundle(self.root/'restored/runs', first.report['run'])
        self.assertEqual(restored.report_sha256, first.report_sha256)

    def test_conflicting_later_capture_cannot_poison_ledger_behind_old_cutoff(self):
        self.capture([ROW])
        self.normalize()
        first = self.research()
        self.capture([[*ROW[:-1], 'changed text']], received='2020-01-04T04:00:00Z')
        self.output = self.root/'different.json'
        self.normalize()
        with self.assertRaisesRegex(ValueError, 'conflicting announcement'):
            self.research(known_at=first.report['known_at'])
        with sqlite3.connect(self.root/'ledger.db') as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM research_snapshots').fetchone(), (1,))

    def test_malformed_quoted_text_is_a_located_error_before_output(self):
        self.capture([ROW])
        response = self.raw/'18418.response'
        body = response.read_bytes() + b'"incomplete'
        response.write_bytes(body)
        entry, = json.loads(self.manifest.read_bytes())
        entry.update(bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
        self.manifest.write_text(json.dumps([entry]))
        with self.assertRaisesRegex(ValueError, '18418.*line'):
            self.normalize()
        self.assertFalse(self.output.exists())

    def assert_rehashed_graph_rejected(self, bundle, graph):
        from local.research_history import canonical
        folder = self.runs/bundle.report['run']
        entry, = [s for s in bundle.manifest['stocks'] if s['stock_id'] == graph['stock_id']]
        body = canonical(graph)
        (folder/entry['path']).write_bytes(body)
        entry['sha256'] = hashlib.sha256(body).hexdigest()
        (folder/'data/manifest.json').write_bytes(canonical(bundle.manifest))
        bundle.report['manifest_sha256'] = hashlib.sha256(canonical(bundle.manifest)).hexdigest()
        (folder/'report.json').write_bytes(canonical(bundle.report))
        with self.assertRaisesRegex(ValueError, 'announcement|daily'):
            audit_bundle(self.runs, bundle.report['run'])

    def test_visible_announcement_must_match_the_archived_original_even_after_rehash(self):
        self.capture([ROW])
        self.normalize()
        bundle = self.research()
        graph = bundle.graphs['TW:1000']
        doc, = [n for n in graph['nodes'] if n['id'].startswith('doc:')]
        doc.update(label='改寫的公告主旨')
        self.assert_rehashed_graph_rejected(bundle, graph)

    def test_stock_locator_cannot_be_hidden_by_removing_source_identity(self):
        self.capture([ROW])
        self.normalize()
        bundle = self.research()
        graph = bundle.graphs['TW:1000']
        stock, = [n for n in graph['nodes'] if n['type'] == 'stock']
        del stock['source_id']
        stock['row_number'] = 42
        self.assert_rehashed_graph_rejected(bundle, graph)

    def test_two_posts_for_one_issuer_can_be_reviewed_separately_in_the_same_capture(self):
        self.capture([ROW, [*ROW[:2], '123400', *ROW[3:]]])
        for record in ('3', '2'):
            self.output = self.root/f'post-{record}.json'
            self.normalize('--record', record)
            bundle = self.research()
        docs = [n for n in bundle.graphs['TW:1000']['nodes'] if n['id'].startswith('doc:')]
        self.assertEqual(len(docs), 2)
        stock, = [n for n in bundle.graphs['TW:1000']['nodes'] if n['type'] == 'stock']
        self.assertEqual(stock['row_number'], 2)

    def test_link_and_direct_company_row_agree_with_a_full_day_refresh(self):
        other = [*ROW[:3], '2000', '乙公司', *ROW[5:]]
        sha = self.capture([ROW, other])
        self.normalize()
        first = self.research(['1000', '2000'])
        self.output = self.root/'links.json'
        self.normalize(*self.review(sha, 2, links=[dict(name='乙公司', ticker='2000', evidence='乙公司(2000)')]))
        linked = self.research(['1000', '2000'])
        for bundle, count in [(first, 1), (linked, 2)]:
            nodes = bundle.graphs['TW:2000']['nodes']
            self.assertEqual(sum(n['id'].startswith('doc:') for n in nodes), count)
            stock, = [n for n in nodes if n['id'] == 'stock:TW:2000']
            self.assertEqual((stock['row_number'], stock['source_column']), (3, '公司代號'))

    def test_multiple_reviewed_mentions_keep_the_first_corroborating_location(self):
        sha = self.capture([ROW, [*ROW[:2], '123400', *ROW[3:]]])
        link = dict(name='乙公司', ticker='2000', evidence='乙公司(2000)')
        for i in (3, 2):
            self.output = self.root/f'link-{i}.json'
            self.normalize(*self.review(sha, i, links=[link]))
            bundle = self.research(['2000'])
        stock, = [n for n in bundle.graphs['TW:2000']['nodes'] if n['id'] == 'stock:TW:2000']
        self.assertEqual((stock['row_number'], stock['source_column']), (2, '說明'))

    def test_revision_requires_later_matching_issuer_receipt_and_a_verbatim_quote(self):
        rows = [ROW, [*ROW[:2], '121000', *ROW[3:5], '更正公告', *ROW[6:]],
                [*ROW[:2], '130000', '2000', '乙公司', '更正公告', *ROW[6:]]]
        sha = self.capture(rows)
        original = self.normalize('--record', '2')
        first = self.research()
        did = original['documents'][0]['document_id']
        parent = self.output
        self.output = self.root/'revised.json'
        revision = dict(action='correct', target_document_id=did, evidence='更正公告',
                        target_snapshot_sha256=first.report['registered_snapshot']['sha256'])
        for index, changes in [(2, {'evidence': ROW[5]}), (3, {'evidence': '不存在的原文'}),
                               (3, {'target_snapshot_sha256': '0'*64}), (3, {'action': 'republish'}), (4, {})]:
            with self.subTest(index=index, changes=changes):
                with self.assertRaises(ValueError):
                    self.normalize(*self.review(sha, index, revision={**revision, **changes}), '--parent', str(parent))
                self.assertFalse(self.output.exists())

    def test_changed_title_cannot_be_submitted_as_a_reviewed_correction(self):
        rows = [ROW, [*ROW[:2], '110000', *ROW[3:5], '更正原公告', *ROW[6:]]]
        sha = self.capture(rows)
        original = self.normalize('--record', '2')
        first = self.research()
        did = original['documents'][0]['document_id']
        parent = self.output
        self.output = self.root/'revised.json'
        revision = dict(action='correct', target_document_id=did, evidence='更正原公告',
                        target_snapshot_sha256=first.report['registered_snapshot']['sha256'])
        payload = self.normalize(*self.review(sha, 3, revision=revision), '--parent', str(parent))
        payload['documents'][0]['title'] = '改寫的公告'
        self.output.write_text(json.dumps(payload))
        with self.assertRaisesRegex(ValueError, 'announcement'):
            self.research(enable_source_revisions=True)
        self.assertEqual(audit_bundle(self.runs, first.report['run']).report_sha256, first.report_sha256)

    def test_recaptured_correction_and_withdrawal_reuse_registration_and_keep_each_receipt(self):
        from local.portable_backup import main
        for action in ('correct', 'withdraw'):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as folder:
                self.root = Path(folder)
                self.runs = self.root/'runs'
                self.raw = self.root/'raw'
                self.raw.mkdir()
                self.manifest = self.raw/'manifest.json'
                rows = [ROW, [*ROW[:2], '121000', *ROW[3:5], '更正或撤回公告', *ROW[6:]]]
                sha = self.capture(rows)
                parent = self.output = self.root/'original.json'
                original = self.normalize('--record', '2')
                first = self.research()
                did = original['documents'][0]['document_id']
                revision = dict(action=action, target_document_id=did, evidence=rows[1][5],
                                target_snapshot_sha256=first.report['registered_snapshot']['sha256'])
                options = [*self.review(sha, 3, revision=revision), '--parent', str(parent)]
                self.output = self.root/'notice.json'
                self.normalize(*options)
                seen = self.research(enable_source_revisions=True)
                raw = self.raw
                self.raw = self.root/'refreshed'
                self.raw.mkdir()
                self.manifest = self.raw/'manifest.json'
                self.capture(rows, received='2020-01-04T04:00:00Z')
                self.output = self.root/'repeat.json'
                self.normalize(*options)
                again = self.research()
                registered = seen.report['registered_snapshot']
                self.assertEqual(again.report['registered_snapshot'], dict(registered, inserted=False))
                self.assertEqual(again.facts, dict(seen.facts, scope=again.facts['scope']))
                args = ['create', '--ledger', str(self.root/'ledger.db'), '--runs', str(self.runs),
                        '--input', str(parent), '--input', str(self.root/'notice.json'), '--input', str(self.output),
                        '--raw', str(raw), '--raw', str(self.root/'review.json'), '--output', str(self.root/'archive')]
                with self.assertRaises(SystemExit):
                    main(args)
                main([*args, '--raw', str(self.raw)])
                main(['restore', '--bundle', str(self.root/'archive'), '--destination', str(self.root/'restore')])
                restored = audit_bundle(self.root/'restore/runs', again.report['run'])
                self.assertEqual(restored.report_sha256, again.report_sha256)

    def test_visible_announcement_links_require_the_reviewed_stock_and_evidence(self):
        sha = self.capture([ROW, [*ROW[:2], '120000', *ROW[3:]]])
        self.normalize()
        self.research()
        self.output = self.root/'link.json'
        opts = self.review(sha, 2, links=[dict(ticker='2000', name='乙公司', evidence='乙公司(2000)')])
        self.normalize(*opts)
        bundle = self.research(['1000', '2000'])
        graph = bundle.graphs['TW:1000']
        link, = [e for e in graph['edges'] if e['source'] == 'stock:TW:2000']
        other, = [n['id'] for n in graph['nodes'] if n['id'].endswith('120000')]
        for changes in (dict(evidence_ids=[]), dict(target=other, evidence_ids=[other[4:]]),
                        dict(method='inferred'), dict(relation='semantic_similarity')):
            with self.subTest(changes=changes):
                edges = [dict(e, **changes) if e is link else e for e in graph['edges']]
                self.assert_rehashed_graph_rejected(bundle, dict(graph, edges=edges))

    def test_notice_posting_identity_cannot_diverge_or_duplicate_a_replacement(self):
        rows = [ROW, [*ROW[:2], '121000', *ROW[3:5], '更正公告', *ROW[6:]]]
        sha = self.capture(rows)
        parent = self.output
        original = self.normalize('--record', '2')
        first = self.research()
        did = original['documents'][0]['document_id']
        revision = dict(action='correct', target_document_id=did, evidence='更正公告',
                        target_snapshot_sha256=first.report['registered_snapshot']['sha256'])
        self.output = self.root/'batch.json'
        self.normalize()
        batch = self.research()
        changed = [ROW, [*rows[1][:-1], '另一段說明']]
        changed_sha = self.capture(changed, received='2020-01-04T01:00:00Z')
        self.output = self.root/'conflict.json'
        self.normalize(*self.review(changed_sha, 3, revision=revision), '--parent', str(parent))
        with self.assertRaisesRegex(ValueError, 'conflicting announcement'):
            self.research(enable_source_revisions=True, known_at=first.report['known_at'])
        self.capture(rows)
        self.output = self.root/'correction.json'
        self.normalize(*self.review(sha, 3, revision=revision), '--parent', str(parent))
        corrected = self.research(enable_source_revisions=True)
        for b, count in [(batch, 2), (corrected, 1), (self.research(known_at=batch.report['known_at']), 2)]:
            nodes = b.graphs['TW:1000']['nodes']
            self.assertEqual(sum(n['id'].startswith('doc:') for n in nodes), count)
        with sqlite3.connect(self.runs/corrected.report['run']/'graph.db') as db:
            self.assertEqual(db.execute('SELECT document_id,title FROM documents').fetchall(), [(did, '更正公告')])

    def test_withdrawal_posting_conflicts_with_a_later_inconsistent_batch(self):
        rows = [ROW, [*ROW[:2], '121000', *ROW[3:5], '撤回公告', *ROW[6:]]]
        sha = self.capture(rows)
        parent = self.output
        original = self.normalize('--record', '2')
        first = self.research()
        revision = dict(action='withdraw', target_document_id=original['documents'][0]['document_id'],
                        evidence='撤回公告', target_snapshot_sha256=first.report['registered_snapshot']['sha256'])
        self.output = self.root/'withdrawal.json'
        self.normalize(*self.review(sha, 3, revision=revision), '--parent', str(parent))
        self.research(enable_source_revisions=True)
        self.output = self.root/'batch.json'
        self.capture([ROW, [*rows[1][:-1], '另一段說明']], received='2020-01-04T01:00:00Z')
        self.normalize()
        with self.assertRaisesRegex(ValueError, 'conflicting announcement'):
            self.research(known_at=first.report['known_at'])

    def test_backfilled_capture_preserves_the_first_registered_parent(self):
        rows = [ROW, [*ROW[:2], '121000', *ROW[3:5], '更正公告', *ROW[6:]]]
        sha = self.capture(rows, received='2020-01-04T01:00:00Z')
        parent = self.output
        original = self.normalize('--record', '2')
        first = self.research()
        self.output = self.root/'earlier.json'
        self.capture(rows)
        self.normalize('--record', '2')
        refreshed = self.research()
        before, after = (bundle.graphs['TW:1000'] for bundle in (first, refreshed))
        # Each export has its own generated_at and each rebuilt edge its own as_of.
        self.assertEqual(after['nodes'], before['nodes'])
        self.assertEqual([dict(edge, as_of=None) for edge in after['edges']],
                         [dict(edge, as_of=None) for edge in before['edges']])
        self.output = self.root/'notice.json'
        self.capture(rows, received='2020-01-05T01:00:00Z')
        revision = dict(action='correct', target_document_id=original['documents'][0]['document_id'],
                        evidence='更正公告', target_snapshot_sha256=first.report['registered_snapshot']['sha256'])
        self.normalize(*self.review(sha, 3, revision=revision), '--parent', str(parent))
        self.research(enable_source_revisions=True)

    def test_reviewed_scope_cannot_conflict_with_a_notice_in_either_order(self):
        rows = [ROW, [*ROW[:2], '121000', *ROW[3:5], '更正公告', *ROW[6:]]]
        sha = self.capture(rows)
        parent = self.output
        original = self.normalize('--record', '2')
        first = self.research()
        revision = dict(action='correct', target_document_id=original['documents'][0]['document_id'],
                        evidence='更正公告', target_snapshot_sha256=first.report['registered_snapshot']['sha256'])
        self.output = notice = self.root/'notice.json'
        self.normalize(*self.review(sha, 3, revision=revision), '--parent', str(parent))
        self.output = linked = self.root/'linked.json'
        link = dict(ticker='2000', name='乙公司', evidence='乙公司(2000)')
        self.normalize(*self.review(sha, 3, links=[link]))
        self.research(['2000'])
        self.output = notice
        with self.assertRaisesRegex(ValueError, 'conflicting announcement'):
            self.research(['2000'], enable_source_revisions=True)
        self.root = self.root/'reverse'
        self.root.mkdir()
        self.runs = self.root/'runs'
        self.output = parent
        self.research()
        self.output = notice
        self.research(enable_source_revisions=True)
        self.output = linked
        with self.assertRaisesRegex(ValueError, 'conflicting announcement'):
            self.research(['2000'])

    def test_ticker_boundaries_use_the_original_text_and_matching_column(self):
        link = dict(ticker='2000', name='乙公司', evidence='乙公司 2000')
        for body, quote in [('乙公司 20001', '乙公司 2000'), ('12000 乙公司', '2000 乙公司'),
                            ('乙公司 2000２', '乙公司 2000')]:
            with self.subTest(body=body):
                sha = self.capture([[*ROW[:-1], body]])
                with self.assertRaisesRegex(ValueError, 'link'):
                    self.normalize(*self.review(sha, 2, links=[dict(link, evidence=quote)]))
        sha = self.capture([[*ROW[:5], '乙公司 20001', *ROW[6:-1], '乙公司 2000']])
        doc = self.normalize(*self.review(sha, 2, links=[link]))
        self.assertEqual(doc['stocks'][1]['source_column'], '說明')

    def test_one_posting_cannot_revise_two_targets_or_be_its_own_chain(self):
        rows = [ROW, [*ROW[:2], '110000', *ROW[3:5], '更正乙', *ROW[6:]],
                [*ROW[:2], '121000', *ROW[3:5], '更正丙', *ROW[6:]]]
        sha = self.capture(rows)
        parents = {}
        for number in (2, 3):
            self.output = self.root/f'parent{number}.json'
            original = self.normalize('--record', str(number))
            first = self.research()
            parents[number] = (self.output, original['documents'][0]['document_id'],
                               first.report['registered_snapshot']['sha256'])

        def correct(number, target):
            parent, did, digest = parents[target]
            revision = dict(action='correct', target_document_id=did, evidence='更正',
                            target_snapshot_sha256=digest)
            self.output = self.root/f'correct-{number}-{target}.json'
            self.normalize(*self.review(sha, number, revision=revision), '--parent', str(parent))
            return self.research(enable_source_revisions=True, known_at=first.report['known_at'])

        correct(4, 3)
        for number, target in [(4, 2), (3, 2)]:
            with self.subTest(number=number):
                with self.assertRaisesRegex(ValueError, 'conflicting announcement'):
                    correct(number, target)
        self.output = parents[2][0]
        self.research()

    def test_manifest_and_primary_stock_remain_bound_to_daily_identity(self):
        self.capture([ROW])
        self.normalize()
        bundle = self.research()
        graph = bundle.graphs['TW:1000']
        entry, = bundle.manifest['stocks']
        original = entry.copy()
        for field in ('ticker', 'label'):
            with self.subTest(field=field):
                entry[field] = '9999'
                self.assert_rehashed_graph_rejected(bundle, graph)
            entry.update(original)
        remaining = [n for n in graph['nodes'] if n['id'] != 'stock:TW:1000']
        entry.update(node_count=len(remaining), edge_count=0)
        self.assert_rehashed_graph_rejected(bundle, dict(graph, nodes=remaining, edges=[]))

    def test_daily_document_cannot_be_disguised_by_rewriting_id_and_source(self):
        self.capture([ROW])
        self.normalize()
        bundle = self.research()
        graph = bundle.graphs['TW:1000']
        doc, = [n for n in graph['nodes'] if n['id'].startswith('doc:')]
        doc.update(id='doc:other', label='偽裝的文件')
        del doc['source_id']
        edge, = graph['edges']
        edge.update(target='doc:other', evidence_ids=['other'])
        self.assert_rehashed_graph_rejected(bundle, graph)
        del doc['input_snapshot_sha256']
        self.assert_rehashed_graph_rejected(bundle, graph)

    def test_notice_stops_at_the_ledger_budget_before_parsing_a_damaged_parent(self):
        from local.research_history import MAX_INPUT_BYTES
        sha = self.capture([ROW, [*ROW[:2], '121000', *ROW[3:5], '更正公告', *ROW[6:]]])
        parent = self.output
        original = self.normalize('--record', '2')
        first = self.research()
        revision = dict(action='correct', target_document_id=original['documents'][0]['document_id'],
                        evidence='更正公告', target_snapshot_sha256=first.report['registered_snapshot']['sha256'])
        self.output = self.root/'notice.json'
        self.normalize(*self.review(sha, 3, revision=revision), '--parent', str(parent))
        with sqlite3.connect(self.root/'ledger.db') as db:
            db.execute('UPDATE research_snapshots SET payload_json=CAST(zeroblob(?) AS TEXT)', (MAX_INPUT_BYTES+1,))
        with self.assertRaisesRegex(ValueError, 'inspection budget'):
            self.research(enable_source_revisions=True)
