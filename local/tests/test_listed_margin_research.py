"""Public CLI and ledger boundary with private dated reference receipts."""
import csv
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from local.bundle_audit import audit_bundle
from local.margin_import import main
from local.research import run

DAY = '2020-01-02'
URL = 'https://www.twse.com.tw/exchangeReport/MI_MARGN?response='
FIELDS = '股票代號 股票名稱 融資買進 融資賣出 融資現金償還 融資前日餘額 融資今日餘額 融資限額 融券買進 融券賣出 融券現券償還 融券前日餘額 融券今日餘額 融券限額 資券互抵 註記'.split()
ROW = ['1000', '甲公司', 42, 12, 4, 100, 126, 1000, 3, 7, 0, 25, 29, 1000, '', 'X']


class ListedResearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifest = self.root/'raw/manifest.json'
        self.manifest.parent.mkdir()
        self.out = self.root/'input.json'
        self.capture()
        self.reference()

    def capture(self, offset='', received='2020-01-03T01:00:00Z'):
        stream = io.StringIO(newline='')
        csv.writer(stream).writerows([FIELDS, [*ROW[:-2], offset, 'X'], ['1001', *ROW[1:]]])
        body = stream.getvalue().encode('utf-8-sig')
        (self.manifest.parent/'11680.response').write_bytes(body)
        self.manifest.write_text(json.dumps([dict(id=11680, catalog='https://data.gov.tw/dataset/11680',
            url=URL+'open_data&selectType=ALL', mime='text/csv', started_at=received, received_at=received,
            status='200', exit=0, error='', bytes=len(body), sha256=hashlib.sha256(body).hexdigest())]))

    def reference(self, *, same=False, **changes):
        self.history = self.root/'history'
        self.history.mkdir(exist_ok=True)
        self.report = self.history/'report.json'
        row = dict(stock_id='1000', date=DAY, MarginPurchaseBuy=42, MarginPurchaseSell=12,
                   MarginPurchaseCashRepayment=4, MarginPurchaseYesterdayBalance=100, MarginPurchaseTodayBalance=126,
                   MarginPurchaseLimit=1000, ShortSaleBuy=3, ShortSaleSell=7, ShortSaleCashRepayment=0,
                   ShortSaleYesterdayBalance=25, ShortSaleTodayBalance=29, ShortSaleLimit=1000, OffsetLoanAndShort=0,
                   Note='X')
        row.update(changes)
        second = dict(row, date='2020-01-03', MarginPurchaseBuy=43, MarginPurchaseTodayBalance=127)
        if same:
            second = dict(row, date='2020-01-03')
        raw = json.dumps(dict(status=200, msg='success', data=[row, second])).encode()
        path = self.history/'1000-margin.response'
        path.write_bytes(raw)
        dataset = 'TaiwanStockMarginPurchaseShortSale'
        url = 'https://api.finmindtrade.com/api/v4/data?dataset='+dataset+'&data_id=1000&start_date='+DAY+'&end_date=2020-01-03'
        received = '2020-01-04T03:00:00+00:00'
        self.receipt = dict(provider='FinMind', dataset=dataset, url=url, symbol='1000', start=DAY, end='2020-01-03',
                            table='margin', license_url='https://finmind.github.io/Disclaimer/', rows=2, first_date=DAY,
                            last_date='2020-01-03', status='saved', path=path.name, bytes=len(raw), http_status=200,
                            received_at=received, started_at=received, mime='application/json',
                            sha256=hashlib.sha256(raw).hexdigest())
        self.report.write_text(json.dumps([self.receipt]))

    def normalize(self, day=DAY):
        with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError):
            main(['--market', 'TWSE', '--history-report', str(self.report), '--trade-date', day, '--symbols', '1000',
                  '--manifest', str(self.manifest), '--output', str(self.out)])

    def research(self, **kwargs):
        runs = self.root/'runs'
        result = run(self.out, ['1000'], history_db=self.root/'ledger.db', output_root=runs, **kwargs)
        return audit_bundle(runs, result['run'])

    def test_selected_reference_verification_and_offline_replay(self):
        self.normalize()
        data = json.loads(self.out.read_bytes())
        self.assertEqual(data['metadata']['raw_row_count'], 2)
        self.assertEqual(data['metadata']['reviewed_at'], self.receipt['received_at'])
        with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError):
            facts = {f['source_column']: f for f in self.research().facts['facts']}
        self.assertEqual(len(facts), 12)
        self.assertNotIn('資券互抵', facts)
        self.assertEqual(facts['融券現券償還']['value'], 0)
        f = facts['融資限額']
        self.assertEqual((f['metric'], f['unit'], f['value'], f['trade_date'], f['row_number']),
                         ('twse_margin_financing_next_limit', 'source_reported', 1000, DAY, 2))
        self.assertEqual(f['source']['market'], 'TWSE')

    def test_later_blank_supersedes_explicit_zero_only_after_registration(self):
        self.capture(offset=0)
        self.normalize()
        first = self.research()
        self.assertEqual(len(first.facts['facts']), 13)
        self.out = self.root/'later.json'
        self.capture(received='2020-01-03T04:00:00Z')
        self.normalize()
        new = self.research()
        self.assertEqual(len(new.facts['facts']), 12)
        self.assertEqual(self.research(known_at=first.report['known_at']).facts, first.facts)

    def test_inconsistent_ambiguous_or_missing_reference_leaves_success_untouched(self):
        self.normalize()
        prior = self.out.read_bytes()
        for changes in [dict(MarginPurchaseLimit=999), dict(ShortSaleBuy=0), dict(OffsetLoanAndShort=1),
                        dict(MarginPurchaseBuy=43, MarginPurchaseTodayBalance=127), dict(Note='Y'),
                        dict(stock_id='1001'), dict(date='2020-01-03')]:
            self.reference(**changes)
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, '11680|security|duplicate'):
                self.normalize()
            self.assertEqual(prior, self.out.read_bytes())

    def test_reject_inexact_receipts_and_missing_coverage(self):
        for key, value in [('sha256', '0'*64), ('http_status', 206), ('symbol', '1001'), ('status', 'failed'),
                           ('received_at', '2019-01-04T05:00:00Z'), ('bytes', False), ('path', '../other.json'),
                           ('url', 'https://example.invalid'), ('mime', 'text/html'), ('rows', 42)]:
            self.report.write_text(json.dumps([{**self.receipt, key: value}]))
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.normalize()
        self.assertFalse(self.out.exists())

    def test_offline_admission_rechecks_reference_and_rejects_bad_structure(self):
        self.normalize()
        original = self.out.read_bytes()
        for field, value in [('body', 'YWJj'), ('receipt', None), ('body', '********'), ('receipt', [])]:
            payload = json.loads(original)
            payload['date_references']['1000'][field] = value
            self.out.write_text(json.dumps(payload))
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.research()
        self.assertFalse((self.root/'runs/latest.json').exists())

    def reseal(self, path, raw):
        path.write_bytes(raw)
        receipt, = json.loads(self.manifest.read_bytes())
        receipt['sha256'] = hashlib.sha256(raw).hexdigest()
        self.manifest.write_text(json.dumps([receipt]))

    def test_tampering_unselected_stock_still_breaks_the_whole_csv(self):
        path = self.manifest.parent/'11680.response'
        raw = path.read_bytes().replace(b'1001,', b'1000,')
        self.reseal(path, raw)
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            self.normalize()

    def test_wrong_balance_in_unselected_stock_preserves_previous_output(self):
        self.normalize()
        before = self.out.read_bytes()
        self.out = self.root/'bad.json'
        path = self.manifest.parent/'11680.response'
        raw = path.read_bytes().replace(b'126,1000', b'125,1000')
        raw = raw.replace(b'125,1000', b'126,1000', 1)
        self.reseal(path, raw)
        with self.assertRaisesRegex(ValueError, 'balance'):
            self.normalize()
        self.assertFalse(self.out.exists())
        self.assertEqual((self.root/'input.json').read_bytes(), before)

    def second_receipt(self):
        original = (self.history/'1000-margin.response').read_bytes()
        other = original.replace(b'"1000"', b'"1001"')
        (self.history/'1001-margin.response').write_bytes(other)
        second = dict(self.receipt, symbol='1001', path='1001-margin.response',
                      sha256=hashlib.sha256(other).hexdigest(), url=self.receipt['url'].replace('1000', '1001'))
        return second

    def normalize_pair(self):
        self.report.write_text(json.dumps([self.receipt, self.second_receipt()]))
        main(['--market', 'TWSE', '--history-report', str(self.report), '--trade-date', DAY,
              '--symbols', '1000', '1001', '--manifest', str(self.manifest), '--output', str(self.out)])

    def test_mixed_periods_rejected_on_admission_and_replay(self):
        from local.research_history import canonical, replay
        self.normalize_pair()
        data = json.loads(self.out.read_bytes())
        ref = data['date_references']['1001']['receipt']
        ref.update(start='2020-01-01', url=ref['url'].replace(DAY, '2020-01-01'))
        original = self.out.read_bytes()
        body = canonical(data)
        self.out.write_bytes(body)
        with self.assertRaisesRegex(ValueError, 'invalid chip capture'):
            self.research()
        self.out.write_bytes(original)
        valid = self.research()
        with sqlite3.connect(self.root/'ledger.db') as db:
            db.execute('UPDATE research_snapshots SET sha256=?, payload_json=?',
                       (hashlib.sha256(body).hexdigest(), body.decode()))
            with self.assertRaisesRegex(ValueError, 'invalid chip capture'):
                replay(db, {'TW:1000'}, valid.report['known_at'])

    def test_replay_rejects_aggregate_reference_overflow(self):
        import base64
        self.normalize_pair()
        data = json.loads(self.out.read_bytes())
        for reference in data['date_references'].values():
            larger = base64.b64decode(reference['body']).ljust(4 * 1024 * 1024 + 1)
            reference['body'] = base64.b64encode(larger).decode()
            reference['receipt'].update(sha256=hashlib.sha256(larger).hexdigest(), bytes=len(larger))
        self.out.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'invalid chip capture'):
            self.research()

    def test_identical_reported_quantities_on_two_dates_do_not_establish_a_date(self):
        self.reference(same=True)
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            self.normalize()
        self.assertFalse(self.out.exists())

    def test_two_conflicting_dates_for_one_original_cannot_enter_one_ledger(self):
        self.normalize()
        early = self.research()
        self.out = self.root/'later-date.json'
        raw = self.history/'1000-margin.response'
        obj = json.loads(raw.read_bytes())
        first, second = obj['data']
        first['date'], second['date'] = second['date'], first['date']
        raw.write_text(json.dumps(obj))
        self.receipt['sha256'] = hashlib.sha256(raw.read_bytes()).hexdigest()
        self.report.write_text(json.dumps([self.receipt]))
        self.normalize(day='2020-01-03')
        with self.assertRaisesRegex(ValueError, 'conflicting same-time'):
            self.research(known_at=early.report['known_at'])

    def test_replay_rejects_registration_before_the_reference_was_received(self):
        from local.research_history import replay
        self.normalize()
        bundle = self.research()
        with sqlite3.connect(self.root/'ledger.db') as connection:
            connection.execute("UPDATE research_snapshots SET recorded_at='2020-01-03T12:00:00.000000+00:00'")
            with self.assertRaisesRegex(ValueError, 'registration'):
                replay(connection, {'TW:1000'}, bundle.report['known_at'])

    def test_replay_detects_date_conflict_even_outside_requested_symbols(self):
        from local.research_history import canonical, replay
        self.normalize()
        first = self.research()
        raw = self.history/'1000-margin.response'
        obj = json.loads(raw.read_bytes())
        first_row, second = obj['data']
        first_row['date'], second['date'] = second['date'], first_row['date']
        other = json.dumps(obj).encode().replace(b'"1000"', b'"1001"')
        (self.history/'1001-margin.response').write_bytes(other)
        self.receipt.update(symbol='1001', path='1001-margin.response', sha256=hashlib.sha256(other).hexdigest(),
                            url=self.receipt['url'].replace('1000', '1001'))
        self.report.write_text(json.dumps([self.receipt]))
        path = self.root/'outside.json'
        main(['--market', 'TWSE', '--history-report', str(self.report), '--trade-date', '2020-01-03',
              '--symbols', '1001', '--manifest', str(self.manifest), '--output', str(path)])
        body = canonical(json.loads(path.read_bytes()))
        with sqlite3.connect(self.root/'ledger.db') as db:
            db.execute('INSERT INTO research_snapshots SELECT ?,observed_at,recorded_at,? FROM research_snapshots',
                       (hashlib.sha256(body).hexdigest(), body.decode()))
            with self.assertRaisesRegex(ValueError, 'conflicting same-time'):
                replay(db, {'TW:1000'}, first.report['known_at'])

    def test_backup_requires_paired_reference_batch_to_repeat_import(self):
        from local.portable_backup import main as backup
        self.normalize()
        original = self.research()
        folder = self.root/'bundle'
        args = ['create', '--ledger', str(self.root/'ledger.db'), '--runs', str(self.root/'runs'),
                '--input', str(self.out), '--raw', str(self.manifest.parent), '--output', str(folder)]
        with self.assertRaises(SystemExit):
            backup(args)
        self.assertFalse(folder.exists())
        report = self.report.read_bytes()
        self.report.write_text('[]')
        with self.assertRaises(SystemExit):
            backup([*args, '--raw', str(self.history)])
        # Same selected receipt, different original bytes.
        self.report.write_bytes(report+b'\n')
        with self.assertRaises(SystemExit):
            backup([*args, '--raw', str(self.history)])
        self.report.write_bytes(report)
        backup([*args, '--raw', str(self.history)])
        backup(['restore', '--bundle', str(folder), '--destination', str(self.root/'restore')])
        self.assertEqual(audit_bundle(self.root/'restore/runs', original.report['run']).facts, original.facts)

    def test_partial_selection_still_requires_original_successful_batch(self):
        from local.portable_backup import main as backup
        second = self.second_receipt()
        other = self.history/second['path']
        data = other.read_bytes()
        other.unlink()
        self.report.write_text(json.dumps([self.receipt, second]))
        with self.assertRaises(ValueError):
            self.normalize()
        other.write_bytes(data)
        self.normalize()
        self.research()
        other.write_bytes(b'corrupt')
        args = ['create', '--ledger', str(self.root/'ledger.db'), '--runs', str(self.root/'runs'),
                '--input', str(self.out), '--raw', str(self.manifest.parent), '--raw', str(self.history),
                '--output', str(self.root/'backup')]
        with self.assertRaises(SystemExit):
            backup(args)
        self.report.write_text(json.dumps([self.receipt]))
        with self.assertRaises(SystemExit):
            backup(args)
        self.report.write_text(json.dumps([self.receipt, second]))
        (self.history/'1001-margin.response').write_bytes(data)
        backup(args)

    def test_in_progress_batch_and_invalid_unselected_request_are_not_stable_evidence(self):
        other = self.second_receipt()
        self.normalize()
        self.out = self.root/'invalid.json'
        for update in [dict(status='pending'), dict(status='unknown'), dict(url='https://example.invalid'),
                       dict(http_status=206), dict(provider='other')]:
            self.report.write_text(json.dumps([self.receipt, {**other, **update}]))
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.normalize()
            self.assertFalse(self.out.exists())

    def test_final_failure_does_not_discard_previously_completed_stock(self):
        fields = ('provider', 'dataset', 'url', 'symbol', 'start', 'end', 'table', 'license_url')
        other = {k: self.receipt[k] for k in fields}
        other.update(status='failed', symbol='1001', url=other['url'].replace('1000', '1001'), reason='network_error')
        last = dict(other, status='skipped', symbol='1002', url=other['url'].replace('1001', '1002'),
                    reason='previous_failure')
        self.report.write_text(json.dumps([self.receipt, other, last]))
        self.normalize()
        self.assertEqual(len(self.research().facts['facts']), 12)

    def test_inventory_resolves_history_report_as_original_bytes(self):
        from local.storage_inventory import inventory
        self.normalize()
        plan = inventory(self.root, {}, {}, 1024 * 1024)['archive_plan']
        digest = hashlib.sha256(self.report.read_bytes()).hexdigest()
        records = [row for row in plan['references'][self.out.name] if row['sha256'] == digest]
        self.assertEqual([row['status'] for row in records], ['matched_bytes'])

    def test_status_cannot_hide_successful_or_unfinished_response(self):
        other = self.second_receipt()
        self.normalize()
        self.out = self.root/'invalid.json'
        for patch in (dict(status='failed'), dict(status='failed', reason='network_error'),
                      dict(reason='previous_failure'), dict(rows=-1), dict(last_date='2020-02-20')):
            self.report.write_text(json.dumps([self.receipt, {**other, **patch}]))
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.normalize()
            self.assertFalse(self.out.exists())
