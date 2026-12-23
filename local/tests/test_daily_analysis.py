"""Synthetic, offline checks for the two-market release preview."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from local.core import ROOT
from local.market_prices import FEEDS
from local.tests.test_market_prices import fixture, WHEN, DAY
from local.validate_release import validate_data_dir


class DailyAnalysisTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.inputs = self.root / 'captures'
        self.output = self.root / 'preview'
        self.capture('twse', [
            ['1090102', '1000', '甲', '9', '10', '9', '10', '1', '10', '1'],
            ['1090102', '1001', '乙', '10', '10', '9', '10.00', '2', '20', '1'],
            ['1090102', '1002', '丙', '', '', '', '', '', '', ''],
            ['1090102', '1003A', '丁', '9', '10', '9', '10', '1', '10', '1'],
        ])
        self.capture('tpex', [
            ['1090102', '2000', '戊', '10', '10', '9', '9', '1', '9', '1'],
            ['1090102', '2001', '己', '----', '----', '----', '----', '0', '0', '0'],
        ])

    def capture(self, market, rows):
        source = FEEDS[market]
        number = source['dataset_id']
        directory = self.inputs / number
        directory.mkdir(parents=True, exist_ok=True)
        body = fixture(market, rows)
        (directory / f'{number}.response').write_bytes(body)
        receipt = dict(id=int(number), catalog=source['dataset_url'], url=source['resource_url'],
                       started_at=WHEN, received_at=WHEN, status='200', exit=0, error='',
                       mime='text/csv', bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
        (directory / 'manifest.json').write_text(json.dumps([receipt]))

    def test_network_replay_rejects_later_receipts(self):
        from datetime import date
        from local.network_export import read_prices
        path = self.inputs/'11549'/'manifest.json'
        receipt, = json.loads(path.read_bytes())
        receipt['received_at'] = '2020-01-02T16:01:00Z'
        path.write_text(json.dumps([receipt]))
        with self.assertRaisesRegex(ValueError, 'later receipt'):
            read_prices({'twse': self.inputs/'11549', 'tpex': self.inputs/'11371'}, date.fromisoformat(DAY))

    def test_network_skips_both_missing_open_and_missing_close(self):
        from local.network_export import read_prices
        self.capture('twse', [
            ['1090102', '1000', '甲', '9', '10', '9', 'N/A', '1', '10', '1'],
            ['1090102', '1001', '乙', '--', '10', '9', '10', '2', '20', '1'],
            ['1090102', '1002', '丙', '8', '10', '8', '10', '2', '20', '1'],
        ])
        from datetime import date
        day, changes = read_prices({'twse': self.inputs/'11549', 'tpex': self.inputs/'11371'}, date.fromisoformat(DAY))
        self.assertEqual(day, DAY)
        self.assertEqual(changes, {'1002': 0.25, '2000': -0.1})

    def test_daily_names_are_available_even_when_quote_values_are_missing(self):
        from datetime import date
        from local.network_export import read_prices

        names = {}
        folders = {'twse': self.inputs/'11549', 'tpex': self.inputs/'11371'}
        _, changes = read_prices(folders, date.fromisoformat(DAY), quote_names=names)
        self.assertEqual(names['twse', '1002'], '丙')
        self.assertEqual(names['tpex', '2001'], '己')
        self.assertNotIn('1002', changes)
        self.assertNotIn('2001', changes)

    def test_latest_names_exclude_history_and_keep_market_identity(self):
        from datetime import date
        from local.network_export import price_history

        latest = self.inputs
        self.inputs = self.root / 'earlier'
        self.capture('twse', [['1090101', '2000', '舊名', '1', '1', '1', '1', '1', '1', '1']])
        self.capture('tpex', [['1090101', '3000', '前名', '1', '1', '1', '1', '1', '1', '1']])
        history = [(self.inputs/'11549', self.inputs/'11371')]
        _, names = price_history(history, latest, date.fromisoformat(DAY))
        self.assertEqual({key: value for key, value in names.items() if key[1] in {'2000', '3000'}},
                         {('tpex', '2000'): '戊'})

    def preview(self, day=DAY):
        from local.daily_analysis import main
        main(['--captures', str(self.inputs), '--trade-date', day, '--output', str(self.output)])
        return json.loads((self.output / 'manifest.json').read_bytes())

    def test_only_date_and_four_digit_counts_extend_the_public_index(self):
        result = self.preview()
        self.assertEqual(result.pop('daily_analysis'), {
            'trade_date': DAY,
            'twse': {'higher': 1, 'equal': 1, 'lower': 0, 'missing': 1},
            'tpex': {'higher': 0, 'equal': 0, 'lower': 1, 'missing': 1},
        })
        public = json.loads((ROOT / 'data/manifest.json').read_bytes())
        public.pop('daily_analysis', None)
        public.pop('network', None)
        self.assertNotIn('network', result)
        self.assertEqual(result, public)
        self.assertEqual(validate_data_dir(self.output), len(public['stocks']))

    def test_preview_is_owner_only_even_with_a_shared_parent(self):
        old = os.umask(0o022)
        try:
            self.preview()
        finally:
            os.umask(old)
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o700)

    def test_no_comparable_rows_cannot_generate_a_percentage(self):
        self.capture('tpex', [['1090102', '2001', '己', '----', '----', '----', '----', '0', '0', '0']])
        with self.assertRaises(ValueError):
            self.preview()
        self.assertFalse(self.output.exists())

    def test_reject_nonpublic_or_inconsistent_analysis_in_release(self):
        manifest = self.preview()
        good = manifest['daily_analysis']
        for invalid in (None, {**good, 'trade_date': '2020-02-31'}, {**good, 'source_path': 'private'},
                        {**good, 'trade_date': '2999-01-01'},
                        {**good, 'twse': []}, {'trade_date': DAY, 'twse': good['twse']},
                        *({**good, 'tpex': {**good['tpex'], **change}} for change in
                          [{'symbol': '1234'}, {'missing': -1}, {'higher': True}, {'equal': 1.5},
                           {'higher': 10000}])):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                manifest['daily_analysis'] = invalid
                (self.output / 'manifest.json').write_text(json.dumps(manifest))
                validate_data_dir(self.output)

    def test_replay_catalog_query_order_for_tpex(self):
        path = self.inputs / '11371/manifest.json'
        path.write_text(path.read_text().replace('o=data&se=EW', 'se=EW&o=data'))
        self.assertEqual(self.preview()['daily_analysis']['tpex']['lower'], 1)

    def test_zero_is_not_a_comparable_quote(self):
        self.capture('twse', [['1090102', '1000', '甲', '0', '10', '0', '10', '1', '10', '1']])
        with self.assertRaises(ValueError):
            self.preview()

    def test_stale_mixed_or_duplicate_even_outside_selection(self):
        with self.assertRaises(ValueError):
            self.preview('2020-01-01')
        for code, day in [('1000', '1090102'), ('1001A', '1090101'), ('1002', '1090101')]:
            self.capture('twse', [
                ['1090102', '1000', '甲', '9', '10', '9', '10', '1', '10', '1'],
                [day, code, '乙', '', '', '', '', '', '', ''],
            ])
            with self.subTest(code=code), self.assertRaises(ValueError):
                self.preview()
        self.assertFalse(self.output.exists())

    def test_tampering_unapproved_url_and_existing_output(self):
        self.preview()
        with self.assertRaises(ValueError):
            self.preview()
        self.output = self.root / 'new'
        path = self.inputs / '11371/manifest.json'
        saved = path.read_text()
        for changed in (saved.replace('se=EW', 'se=EW&extra=1'), saved.replace('200"', '403"')):
            path.write_text(changed)
            with self.assertRaises(ValueError):
                self.preview()
        path.write_text(saved)
        raw = self.inputs / '11549/11549.response'
        raw.write_bytes(raw.read_bytes().replace(b'1001', b'1005'))
        with self.assertRaises(ValueError):
            self.preview()
        self.assertFalse(self.output.exists())

    def test_duplicate_summary_keys_cannot_hide_unreviewed_data_in_served_bytes(self):
        self.preview()
        path = self.output / 'manifest.json'
        raw = path.read_text()
        for key in ('daily_analysis', 'twse', 'higher'):
            marker = f'"{key}":'
            path.write_text(raw.replace(marker, marker + '"unreviewed",' + marker, 1))
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_data_dir(self.output)
