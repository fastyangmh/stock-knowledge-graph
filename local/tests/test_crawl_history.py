"""Synthetic API responses for private history capture."""
import io
import json
import hashlib
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from local.core import ROOT

PRICE = dict(date='2020-01-02', stock_id='1000', Trading_Volume=100, Trading_money=950,
             open=9, max=10, min=9, close=10, spread=-1, Trading_turnover=3)


class Reply(io.BytesIO):
    def __init__(self, rows, *, status=200, mime='application/json', raw=None, api=200):
        self.body = raw if raw is not None else json.dumps(dict(msg='success', status=api, data=rows)).encode()
        super().__init__(self.body)
        self.headers = {'Content-Type': mime, 'Content-Length': str(len(self.body))}
        self.status = status

    def geturl(self):
        return self.url


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.requests = []
        self.replies = []

        def respond(request, timeout):
            self.requests.append(request.full_url)
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            reply.url = request.full_url
            return reply

        for target, handler in [('urllib.request.OpenerDirector.open', respond), ('time.sleep', None)]:
            mock = patch(target, side_effect=handler)
            mock.start()
            self.addCleanup(mock.stop)

    def crawl(self, *datasets, codes=('1000',), start='2020-01-01', end='2020-01-31', root=None):
        from local.crawl_history import main
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(io.StringIO()):
            result = main(['--root', str(root or self.root), '--start', start, '--end', end,
                           '--symbols', *codes, '--datasets', *datasets])
        path = Path(output.getvalue().strip())
        return result, path.parent, json.loads(path.read_bytes())

    def test_price_receipt_retains_server_bytes_and_exact_request(self):
        reply = Reply([PRICE])
        self.replies.append(reply)
        code, folder, rows = self.crawl('price')
        self.assertEqual(code, 0)
        item, = rows
        self.assertEqual(self.requests, ['https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockPrice'
                                         '&data_id=1000&start_date=2020-01-01&end_date=2020-01-31'])
        self.assertEqual(item['url'], self.requests[0])
        self.assertEqual(item['status'], 'saved')
        self.assertEqual((folder / item['path']).read_bytes(), reply.body)
        self.assertEqual(item['sha256'], hashlib.sha256(reply.body).hexdigest())
        self.assertEqual(item['bytes'], len(reply.body))
        self.assertEqual((item['rows'], item['first_date'], item['last_date']), (1, '2020-01-02', '2020-01-02'))
        self.assertLessEqual(item['started_at'], item['received_at'])
        self.assertEqual(folder.stat().st_mode & 0o077, 0)

    def test_reject_bad_or_duplicate_queries_before_network_or_directory_creation(self):
        for options in [dict(codes=['../bad']), dict(codes=['1000', '1000']), dict(codes=['１０００']),
                        dict(codes=[str(i) for i in range(1000, 1101)]),
                        dict(start='2020-02-01'), dict(end='2999-01-01'), dict(root=ROOT / 'data')]:
            with self.subTest(options=options), self.assertRaises(SystemExit):
                self.crawl('price', **options)
        with self.assertRaises(SystemExit):
            self.crawl('price', 'price')
        self.assertEqual(self.requests, [])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_wrong_stock_day_invalid_prices_and_incomplete_responses_never_become_snapshots(self):
        replies = [
            Reply([dict(PRICE, stock_id='1001')]), Reply([dict(PRICE, date='2019-12-31')]),
            Reply([dict(PRICE, max=8)]), Reply([dict(PRICE, close=True)]), Reply([PRICE, PRICE]),
            Reply([dict(PRICE, Trading_Volume=-1)]), Reply([{'date': '2020-01-02'}]),
            Reply([PRICE], api=400), Reply([PRICE], mime='text/html'), Reply([PRICE], status=206),
            Reply([]), Reply(None), Reply([PRICE], raw=b'{"data":[],"data":[{}]}'),
        ]
        for response in replies:
            self.replies.append(response)
            code, folder, items = self.crawl('price')
            self.assertEqual((code, items[0]['status']), (2, 'failed'))
            self.assertFalse(list(folder.glob('*.response')))

    def test_monthly_report_separates_api_dates_from_revenue_month(self):
        row = dict(stock_id='1000', date='2020-01-01', country='TW', create_time='2020-01-10',
                   revenue=0, revenue_year=2019, revenue_month=12)
        self.replies.extend([Reply([row]), Reply([dict(row, revenue_month=13)]),
                             Reply([dict(row, revenue_year=2020)])])
        code, original, items = self.crawl('revenue')
        self.assertEqual(code, 0)
        self.assertEqual(items[0]['revenue_months'], ['2019-12'])
        self.assertEqual(items[0]['first_date'], '2020-01-01')
        for _ in range(2):
            self.assertEqual(self.crawl('revenue')[0], 2)
        self.assertTrue((original / items[0]['path']).is_file())

    def test_institutional_and_margin_validate_each_component(self):
        trade = dict(date='2020-01-02', stock_id='1000', buy=1, sell=0, name='A')
        margin = dict(date='2020-01-02', stock_id='1000', Note='',
                      MarginPurchaseBuy=0, MarginPurchaseCashRepayment=1, MarginPurchaseLimit=1,
                      MarginPurchaseSell=0, MarginPurchaseTodayBalance=1, MarginPurchaseYesterdayBalance=2,
                      OffsetLoanAndShort=0, ShortSaleBuy=0, ShortSaleCashRepayment=0, ShortSaleLimit=0,
                      ShortSaleSell=0, ShortSaleTodayBalance=0, ShortSaleYesterdayBalance=0)
        self.replies.extend([Reply([trade, dict(trade, name='B')]), Reply([margin]), Reply([trade, trade]),
                             Reply([dict(margin, ShortSaleLimit=False)]), Reply([dict(trade, buy=-1)])])
        code, _, rows = self.crawl('institutional', 'margin')
        self.assertEqual((code, rows[0]['rows'], rows[1]['rows']), (0, 2, 1))
        for dataset in ('institutional', 'margin', 'institutional'):
            self.assertEqual(self.crawl(dataset)[0], 2)

    def test_statements_allow_multiple_signed_items_per_quarter(self):
        row = dict(stock_id='1000', date='2019-12-31', type='a', value=-123.5, origin_name='甲')
        tables = ('balance', 'income', 'cashflow')
        self.replies.extend([Reply([row, dict(row, type='b')]) for _ in tables])
        self.replies.extend([Reply([row, row]), Reply([dict(row, value=True)]),
                             Reply([dict(row, date='2020-01-02')])])
        self.assertEqual(self.crawl(*tables, start='2019-12-01')[0], 0)
        for dataset in tables:
            self.assertEqual(self.crawl(dataset, start='2019-12-01')[0], 2)

    def test_quota_or_auth_stops_batch_but_preserves_successful_requests(self):
        for error in (HTTPError('url', 403, 'access', {}, io.BytesIO()), Reply([], api=402),
                      Reply([], api=429)):
            self.replies.extend([Reply([PRICE]), error])
            code, folder, rows = self.crawl('price', 'income', 'margin')
            self.assertEqual(code, 2)
            self.assertEqual([item['status'] for item in rows], ['saved', 'failed', 'skipped'])
            self.assertEqual(len(list(folder.glob('*.response'))), 1)
            self.assertEqual(rows[1]['reason'], 'access_restricted')
            self.assertEqual(rows[0]['provider'], 'FinMind')
            self.assertIn('dataset=TaiwanStockFinancialStatements', rows[1]['url'])

    def test_network_failure_skips_next_security(self):
        self.replies.extend([TimeoutError(), Reply([dict(PRICE, stock_id='1001')])])
        code, _, rows = self.crawl('price', codes=['1000', '1001'])
        self.assertEqual(code, 2)
        self.assertEqual([item['status'] for item in rows], ['failed', 'skipped'])

    def test_missing_creation_day_is_explicit_and_never_imputed_from_month(self):
        row = dict(stock_id='1000', date='2020-01-01', country='TW', create_time='',
                   revenue=-2, revenue_year=2019, revenue_month=12)
        self.replies.extend([Reply([row]), Reply([dict(row, create_time='unknown')])])
        code, folder, rows = self.crawl('revenue')
        self.assertEqual(code, 0)
        self.assertEqual(rows[0]['missing_create_time'], 1)
        self.assertEqual(json.loads((folder / rows[0]['path']).read_bytes())['data'], [row])
        self.assertEqual(self.crawl('revenue')[0], 2)

    def test_interruption_does_not_leave_report_claiming_all_requests_saved(self):
        self.replies.append(Reply([PRICE]))
        with patch('time.sleep', side_effect=KeyboardInterrupt()), self.assertRaises(KeyboardInterrupt):
            self.crawl('price', 'margin')
        report, = self.root.glob('*/report.json')
        self.assertEqual([r['status'] for r in json.loads(report.read_bytes())], ['saved', 'pending'])

    def assert_batch_stopped(self, reply):
        self.replies.extend([reply, Reply([PRICE])])
        before = len(self.requests)
        code, folder, items = self.crawl('income', 'price')
        self.assertEqual(code, 2)
        self.assertEqual([r['status'] for r in items], ['failed', 'skipped'])
        self.assertEqual(len(self.requests), before + 1)
        self.assertFalse(list(folder.glob('*.response')))
        self.replies.clear()

    def test_access_limits_in_http_errors_and_api_envelopes_stop_requests(self):
        for status in (407, 451, 511, 400):
            body = Reply([], api=402 if status == 400 else 400)
            self.assert_batch_stopped(HTTPError('url', status, 'restricted', body.headers, body))
            self.assertTrue(body.closed)
        self.replies.extend([HTTPError('url', 404, 'missing', {}, io.BytesIO(b'not found')), Reply([PRICE])])
        self.assertEqual([r['status'] for r in self.crawl('income', 'price')[2]], ['failed', 'skipped'])

    def test_api_quota_is_respected_even_when_http_metadata_is_inconsistent(self):
        for reply in [Reply([], api=429, mime='text/plain'), Reply([], api=429, status=206)]:
            self.assert_batch_stopped(reply)

    def test_interrupted_transfer_with_complete_quota_notice_stops_requests(self):
        from http.client import IncompleteRead
        self.assert_batch_stopped(IncompleteRead(b'{"status":429}'))

    def test_unreadable_response_stops_subsequent_calls_without_guessing_quota(self):
        from http.client import IncompleteRead
        error = IncompleteRead(b'')
        error.__cause__ = IncompleteRead(b'{"status":429}')
        self.assert_batch_stopped(error)
        self.assert_batch_stopped(Reply([], raw=b'{"status":429,"data":[{"x":1,"x":2}]}'))

    def test_unwritable_destination_is_a_cli_failure_before_network(self):
        path = self.root / 'existing'
        path.write_bytes(b'existing')
        with self.assertRaises(SystemExit) as exc:
            self.crawl('price', root=path)
        self.assertEqual(exc.exception.code, 2)
        self.assertEqual(path.read_bytes(), b'existing')
        self.assertFalse(self.requests)
