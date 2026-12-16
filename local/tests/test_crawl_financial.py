"""Exercise the manual CLI and saved receipts with synthetic CSVs."""
import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from local.crawl_financial import main
from local.offline_receipt import read_receipt, verified_capture

LISTED = '日期,證券代號,證券名稱,收盤價,殖利率(%),股利年度,本益比,股價淨值比,財報年/季\n'
ROW = '20200102,1000,測試,10,2,108,4,1,108Q3\n'


class CrawlTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        opener = patch('urllib.request.OpenerDirector.open')
        self.http = opener.start()
        self.addCleanup(opener.stop)

    def reply(self, text, mime='text/csv', url=None):
        def respond(request, timeout):
            response = io.BytesIO(text.encode('utf-8-sig'))
            response.status = 200
            response.headers = {'Content-Type': mime}
            response.geturl = lambda: url or request.full_url
            return response
        self.http.side_effect = respond

    def crawl(self, *args):
        return main(['--root', str(self.root), '--datasets', *args])

    def test_preserve_listed_original_and_timestamped_receipt(self):
        self.reply(LISTED + ROW)
        self.assertEqual(self.crawl('11764'), 0)
        manifest, = self.root.glob('*/11764/manifest.json')
        receipt, body = read_receipt(manifest, 11764)
        self.assertEqual(body, (LISTED + ROW).encode('utf-8-sig'))
        _, entry = verified_capture('twse_valuation_11764', 11764, receipt, body)
        self.assertEqual(self.http.call_args.args[0].full_url, entry['url'])
        result, = json.loads((manifest.parents[1]/'report.json').read_bytes())
        self.assertEqual((result['rows'], result['trade_date']), (1, '2020-01-02'))

    def test_otc_roc_date_and_missing_multiple_are_preserved_on_repeat(self):
        self.reply('資料日期,股票代號,名稱,本益比,每股股利,殖利率,股價淨值比\n1090102,1000,測試,N/A,2,1,3\n',
                   'application/csv;charset=utf-8')
        for _ in range(2):
            self.assertEqual(self.crawl('11373', '--trade-date', '2020-01-02'), 0)
        self.assertEqual(len(list(self.root.glob('*/11373/manifest.json'))), 2)

    def test_invalid_capture_never_publishes_receipt(self):
        for text, mime, url in [
            ('<html>unavailable', 'text/csv', None),
            (LISTED + ROW, 'text/html', None),
            (LISTED + ROW, 'text/csv', 'https://example.org/changed'),
            (LISTED + ROW + ROW, 'text/csv', None),
            (LISTED + ROW + ROW.replace('1000', '1001').replace('0102', '0103'), 'text/csv', None),
            (LISTED + ROW.replace(',10,', ',NaN,'), 'text/csv', None),
            (LISTED.replace('日期', '時間') + ROW, 'text/csv', None),
            (LISTED + ROW.replace('2020', '2999'), 'text/csv', None),
        ]:
            with self.subTest(text=text, mime=mime, url=url):
                self.reply(text, mime, url)
                self.assertEqual(self.crawl('11764'), 2)
        self.reply(LISTED + ROW)
        self.assertEqual(self.crawl('11764', '--trade-date', '2020-01-03'), 2)
        self.assertFalse(list(self.root.rglob('manifest.json')))

    def test_refuse_duplicate_ids_unknown_sources_and_public_output_before_http(self):
        for args in [('11764', '11764'), ('18419',), ('11764', '--root', 'data')]:
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.crawl(*args)
        self.http.assert_not_called()

    def test_throttled_source_stops_its_host_but_reports_independent_capture(self):
        self.reply(LISTED + ROW)
        success = self.http.side_effect

        def answer(request, timeout):
            if 'www.tpex.org.tw' in request.full_url:
                raise HTTPError(request.full_url, 429, 'slow down', {}, None)
            return success(request, timeout)

        self.http.side_effect = answer
        self.assertEqual(self.crawl('11373', '11856', '11764'), 2)
        report, = self.root.glob('*/report.json')
        self.assertEqual([r['status'] for r in json.loads(report.read_bytes())], ['failed', 'skipped', 'saved'])
        self.assertEqual(self.http.call_count, 2)

    def test_otc_margin_is_readable_by_existing_importer(self):
        from local.margin_import import main as import_margin
        from local.tests.test_margin_import import DAY, FIELDS, ROW
        stream = io.StringIO()
        self.reply(",".join(FIELDS) + "\n")
        self.assertEqual(self.crawl("11387"), 2)
        csv.writer(stream).writerows([FIELDS, ROW])
        self.reply(stream.getvalue())
        self.assertEqual(self.crawl('11387'), 0)
        manifest, = self.root.glob('*/11387/manifest.json')
        output = self.root/'margin.json'
        import_margin(['--market', 'TPEX', '--manifest', str(manifest), '--trade-date', DAY,
                       '--symbols', '1000', '--output', str(output)])
        self.assertTrue(json.loads(output.read_bytes())['chip_metrics'])

    def test_quarterly_capture_accepts_one_period_and_replays(self):
        from local.quarterly_import import normalize
        from local.tests.quarterly_fixtures import HEADERS, quarterly_row
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=HEADERS['91998'])
        writer.writeheader()
        writer.writerow(quarterly_row('測試', {}))
        self.reply(stream.getvalue())
        self.assertEqual(self.crawl('91998'), 0)
        manifest, = self.root.glob('*/91998/manifest.json')
        payload = normalize(manifest, 91998, ['1234'])
        self.assertEqual(payload['documents'][0]['period_end'], '2020-09-30')
        writer.writerow(quarterly_row('別季', {'公司代號': '1001', '季別': '2'}))
        self.reply(stream.getvalue())
        self.assertEqual(self.crawl('91998'), 2)
        self.assertEqual(list(self.root.rglob('manifest.json')), [manifest])

    def test_daily_batch_rejects_shift_and_reports_failure_without_raw_values(self):
        self.reply(LISTED + ROW)
        listed = self.http.side_effect
        self.reply('資料日期,股票代號,名稱,本益比,每股股利,殖利率,股價淨值比\n1090103,1000,測試,N/A,2,1,3\n')
        otc = self.http.side_effect
        self.http.side_effect = lambda request, timeout: (
            listed if 'twse.com.tw' in request.full_url else otc)(request, timeout)
        self.assertEqual(self.crawl('11764', '11373'), 2)
        file, = self.root.glob('*/report.json')
        saved, failed = json.loads(file.read_bytes())
        self.assertEqual((saved['status'], failed['reason']), ('saved', 'unexpected_trade_date'))
        self.assertNotIn('測試', file.read_text())
        self.assertFalse((file.parent/'11373/manifest.json').exists())

    def test_invalid_csv_is_distinguishable_from_bad_receipt(self):
        for mime, text, category in [('text/csv', ROW, 'invalid_csv'),
                                     ('text/plain', LISTED + ROW, 'invalid_receipt'),
                                     ('text/csv', LISTED + ROW.replace('108Q3', '2020Q5'), 'invalid_csv')]:
            with self.subTest(category=category), tempfile.TemporaryDirectory() as folder:
                self.root = Path(folder)
                self.reply(text, mime)
                self.assertEqual(self.crawl('11764'), 2)
                report, = self.root.glob('*/report.json')
                self.assertEqual(json.loads(report.read_bytes())[0]['reason'], category)

    def test_incomplete_response_retains_no_success_receipt(self):
        self.reply(LISTED + ROW)
        respond = self.http.side_effect

        def truncated(request, timeout):
            response = respond(request, timeout)
            response.headers['Content-Length'] = '99999'
            return response

        self.http.side_effect = truncated
        self.assertEqual(self.crawl('11764'), 2)
        report, = self.root.glob('*/report.json')
        self.assertEqual(json.loads(report.read_bytes())[0]['reason'], 'response_length')
        self.assertFalse(list(self.root.rglob('manifest.json')))

    def test_listed_reporting_period_cannot_follow_trade_date(self):
        for period in ['2999Q4', '2020Q1', '109Q1']:
            with self.subTest(period=period):
                self.reply(LISTED + ROW.replace('108Q3', period))
                self.assertEqual(self.crawl('11764'), 2)
        self.reply(LISTED + ROW.replace(',108,', ',110,'))
        self.assertEqual(self.crawl('11764'), 2)
        for period in ['2019Q4', '108Q4', 'N/A', '']:
            with self.subTest(period=period):
                self.reply(LISTED + ROW.replace('108Q3', period))
                self.assertEqual(self.crawl('11764'), 0)
