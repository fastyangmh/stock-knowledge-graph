"""Exercise the manual CLI and saved receipts with synthetic CSV and RSS feeds."""
import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from datetime import date, timedelta
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from typing import NamedTuple
from urllib.error import HTTPError

from local.crawl_financial import main
from local.tpex_action_evidence import COLUMNS as ACTION_COLUMNS
from local.offline_receipt import read_receipt, verified_capture
from local.tests.test_announcement_import import ROW as ANNOUNCEMENT_ROW, announcement_csv
from local.tests.test_industry_import import ROW as INDUSTRY_ROW, industry_csv

ODD_HEADER = '證券代號,證券名稱,成交股數,成交筆數,成交金額,成交價,最後揭示買價,最後揭示買量,最後揭示賣價,最後揭示賣量\n'
FIXED_HEADER = '證券代號,證券名稱,成交數量,成交筆數,成交金額,成交價,最後揭示買量,最後揭示賣量\n'


class SessionSample(NamedTuple):
    dataset: str
    prefix: str
    source: str
    header: str
    row: str
    empty: str
    unit: str
    amount: str
    zero: str


SESSIONS = [
    SessionSample('11676', 'TWT53U', 'twse_odd_11676', ODD_HEADER,
                  '01234A,甲,10,2,150,15.00,12,1,,\n', '2000,乙,,,,,,,15,2\n', '成交股數', '150',
                  '3000,丙,0,0,0,15.00,12,1,,\n'),
    SessionSample('11678', 'BFT41U', 'twse_fixed_11678', FIXED_HEADER,
                  '01234A,甲,10,2,150000,15.00,1,\n', '2000,乙,,,,15,,2\n', '成交數量', '150000',
                  '3000,丙,0,0,0,15.00,1,\n'),
]


TWSE_BLOCK_HEADER = '日期,交易別,類別,成交股數,成交股數占市場比重%,成交金額,成交金額占市場比重%\n'
TWSE_BLOCKS = ('1090103,逐筆交易,單一證券,12,0.02,120,0.10\n'
               '1090103,配對交易,股票組合,30,0.03,600,0.50\n'
               '1090103,配對交易,單一證券,0,0,0,0\n'
               '1090103,逐筆交易,股票組合,1,0,80,0.02\n')

TPEX_BLOCK_HEADER = '成交日期,類別,成交筆數,成交股數,成交股數占全市場比重,成交金額,成交金額占全市場比重\n'
TPEX_BLOCKS = ('1090103,逐筆交易-組合型,0,0,0,0,0\n'
               '1090103,配對交易-組合型,5,40,1.2,100,0.25\n'
               '1090103,逐筆交易-單一型,3,20,0.3,150,0.5\n'
               '1090103,配對交易-單一型,1,10,0,50,0.2\n')

BLOCK_CASES = [('11756', TWSE_BLOCK_HEADER, TWSE_BLOCKS), ('17265', TPEX_BLOCK_HEADER, TPEX_BLOCKS)]


TWSE_ACTIVITY = '日期,成交股數,成交金額,成交筆數,發行量加權股價指數,漲跌點數\n'
TWSE_TRADES = '1090103,10,100,2,100,0\n1090102,0,0,0,100,0\n'

TPEX_ACTIVITY = ('資料日期,代號,名稱,收盤,漲跌,開盤,最高,最低,均價,成交股數,成交金額,成交筆數,'
                 '最後買價,最後賣價,發行股數,次日參考價,次日漲停價,次日跌停價\n')
TPEX_TRADES = '1090103,1000,甲,10,0,10,10,10,10,5,50,1,9,11,100,10,11,9\n'

ACTION_HEADER = ','.join(ACTION_COLUMNS) + '\n'
ACTION_ROW = '1090103,1000,測試,10,9,0,1,1,息' + ',' * 12 + '\n'

LISTED = '日期,證券代號,證券名稱,收盤價,殖利率(%),股利年度,本益比,股價淨值比,財報年/季\n'
ROW = '20200102,1000,測試,10,2,108,4,1,108Q3\n'


DEALER = ('資料日期,排行,代號,名稱,自行買賣買進金額,自行買賣賣出金額,自行買賣買賣超,'
          '避險買進金額,避險賣出金額,避險買賣超,買賣超\n')
DEALER_ROW = '1090102,1,01234A,測試,1,3,-2,8,2,6,4\n'

MARGIN = ('股票代號,股票名稱,融資買進,融資賣出,融資現金償還,融資前日餘額,融資今日餘額,融資限額,'
          '融券買進,融券賣出,融券現券償還,融券前日餘額,融券今日餘額,融券限額,資券互抵,註記\n')
MARGIN_ROW = '1000,測試,10,3,2,20,25,80,1,5,2,10,12,80,,\n'
DISPOSITION = 'attachment; filename="MI_MARGN_ALL_20200102.csv"'

SECOND_INDUSTRY_ROW = [*INDUSTRY_ROW[:3], '2000', '乙公司', *INDUSTRY_ROW[5:]]


SHORT_BALANCES = ('資料日期,股票代號,股票名稱,融券前日餘額,融券賣出,融券買進,融券現券,融券當日餘額,融券限額,'
                  '借券賣出前日餘額,借券賣出當日賣出,借券賣出當日還券,借券賣出當日調整數額,'
                  '借券賣出當日餘額,次一營業日可借券賣出限額,備註\n')
SHORT_ROW = '1090102,01234A,測試,8,5,2,1,10,100,15,7,3,-2,17,200,\n'


SHORT_TRADES = '資料日期,代號,名稱,融券賣出成交張數,融券賣出成交金額,借券賣出成交張數,借券賣出成交金額\n'
TRADE_ROW = '1090102,01234A,測試,0,0,1,20000\n'


class CrawlTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        opener = patch('urllib.request.OpenerDirector.open')
        self.http = opener.start()
        self.addCleanup(opener.stop)

    def responder(self, text, mime='text/csv', url=None, disposition=None):
        def respond(request, timeout):
            response = io.BytesIO(text.encode('utf-8-sig'))
            response.status = 200
            response.headers = Message()
            response.headers['Content-Type'] = mime
            for value in ([disposition] if isinstance(disposition, str) else disposition or []):
                response.headers['Content-Disposition'] = value
            response.geturl = lambda: url or request.full_url
            return response
        return respond

    def reply(self, text, *args, **kwargs):
        self.http.side_effect = self.responder(text, *args, **kwargs)

    def reply_batch(self, replies):
        def respond(request, timeout):
            handler, = (handler for resource, handler in replies.items() if resource in request.full_url)
            return handler(request, timeout)
        self.http.side_effect = respond
        clock = patch('time.sleep')
        clock.start()
        self.addCleanup(clock.stop)

    def crawl(self, *args):
        return main(['--root', str(self.root), '--datasets', *args])

    def test_quote_receipts_feed_same_day_private_preview_without_reformatting(self):
        from local.daily_analysis import main as preview
        from local.tests.test_market_prices import fixture
        self.reply_batch({'STOCK_DAY_ALL': self.responder(fixture().decode()),
                          'stk_wn1430_result': self.responder(fixture('tpex').decode())})
        self.assertEqual(self.crawl('11549', '11371'), 0)
        batch, = self.root.glob('capture-*')
        reports = json.loads((batch / 'report.json').read_bytes())
        self.assertEqual([(r['id'], r['rows'], r['trade_date']) for r in reports],
                         [(11549, 2, '2020-01-02'), (11371, 2, '2020-01-02')])
        output = self.root / 'preview'
        preview(['--captures', str(batch), '--trade-date', '2020-01-02', '--output', str(output)])
        result = json.loads((output / 'manifest.json').read_bytes())['daily_analysis']
        for market in ('twse', 'tpex'):
            self.assertEqual(result[market], dict(higher=2, lower=0, missing=0, equal=0))

    def test_quote_receipt_rejects_stale_second_day_and_keeps_verified_first_original(self):
        from local.tests.test_market_prices import fixture
        self.reply_batch({'STOCK_DAY_ALL': self.responder(fixture().decode()),
                          'stk_wn1430_result': self.responder(fixture('tpex').decode().replace('1090102', '1090103'))})
        self.assertEqual(self.crawl('11549', '11371', '--trade-date', '2020-01-02'), 2)
        batch, = self.root.glob('capture-*')
        self.assertTrue((batch / '11549' / 'manifest.json').is_file())
        self.assertFalse((batch / '11371').exists())
        self.assertEqual(json.loads((batch / 'report.json').read_bytes())[1]['reason'], 'unexpected_trade_date')

    def test_quote_receipt_rejects_mixed_or_future_dates_duplicates_and_bad_width(self):
        from local.tests.test_market_prices import fixture
        text = fixture().decode()
        for body in [text.replace('1090102', '29990102'), text.replace('1090102', '1090101', 1),
                     text.replace('1001', '1000'), text + '1090102,1002\n',
                     text.replace('10.10', '99'), text.replace('1001', 'NOT4').replace('1090102,NOT4', '1090103,NOT4')]:
            self.reply(body)
            self.assertEqual(self.crawl('11549'), 2)
        self.assertFalse(list(self.root.glob('*/*/manifest.json')))
        self.assertFalse(list(self.root.glob('*/*/*.response')))

    def test_quote_receipt_counts_four_digit_scope_and_missing_prices_separately(self):
        from local.tests.test_market_prices import fixture
        twse = fixture().decode() + '1090102,1002,丙,,,,,,,\r\n1090102,00400X,範圍外,,,,,,,\r\n'
        tpex = fixture('tpex').decode() + '1090102,1002,丙,----,----,----,----,0,0,0\r\n'
        self.reply_batch({'STOCK_DAY_ALL': self.responder(twse), 'stk_wn1430_result': self.responder(tpex)})
        self.assertEqual(self.crawl('11549', '11371'), 0)
        report, = self.root.glob('*/report.json')
        results = json.loads(report.read_bytes())
        self.assertEqual([r['rows'] for r in results], [4, 3])
        for item in results:
            self.assertEqual(item['counts'], dict(higher=2, lower=0, equal=0, missing=1))

    def test_quote_receipt_accepts_trade_date_formats_supported_by_market_ingestion(self):
        from local.tests.test_market_prices import fixture
        self.reply(fixture().decode().replace('1090102', '109/01/02'))
        self.assertEqual(self.crawl('11549', '--trade-date', '2020-01-02'), 0)

    def test_quote_receipt_rejects_empty_security_identity_before_scope_filter(self):
        from local.tests.test_market_prices import fixture
        for dataset, market in [('11549', 'twse'), ('11371', 'tpex')]:
            for field in ('1001', '虛構乙'):
                self.reply(fixture(market).decode().replace(field, ' '))
                self.assertEqual(self.crawl(dataset), 2)
        self.assertFalse(list(self.root.glob('*/*/*.response')))

    def test_quote_receipt_reports_zero_comparable_when_all_otc_prices_missing(self):
        from local.tests.test_market_prices import fixture
        text = fixture('tpex', rows=[['1090102', '1000', '甲', '----', '----', '----', '----', '0', '0', '0']])
        self.reply(text.decode())
        self.assertEqual(self.crawl('11371'), 0)
        report, = self.root.glob('*/report.json')
        item, = json.loads(report.read_bytes())
        self.assertEqual(item['comparable'], 0)
        self.assertEqual(item['counts']['missing'], 1)
        self.assertTrue((report.parent / '11371' / 'manifest.json').is_file())

    def test_quote_receipt_does_not_accept_a_wholly_blank_listed_market(self):
        from local.tests.test_market_prices import fixture
        self.reply(fixture(rows=[['1090102', '1000', '甲', '', '', '', '', '', '', '']]).decode())
        self.assertEqual(self.crawl('11549'), 2)
        self.assertFalse(list(self.root.glob('*/*/manifest.json')))
        self.assertFalse(list(self.root.glob('*/*/*.response')))

    def test_listed_blocks_group_by_date_and_locate_categories_without_inventing_counts(self):
        earlier = TWSE_BLOCKS.replace('1090103', '1090102').replace(',30,0.03,600,', ',3,0.03,60,')
        text = TWSE_BLOCK_HEADER + TWSE_BLOCKS + earlier
        self.reply(text)
        self.assertEqual(self.crawl('11756', '--trade-date', '2020-01-03'), 0)
        path, = self.root.glob('*/11756/manifest.json')
        manifest, body = read_receipt(path, 11756)
        self.assertEqual(body, text.encode('utf-8-sig'))
        source, _ = verified_capture('twse_block_11756', 11756, manifest, body)
        result, = json.loads((path.parents[1]/'report.json').read_bytes())
        self.assertEqual(result['attribution'], source['attribution'])
        self.assertEqual((result['trade_date'], result['rows']), ('2020-01-03', 8))
        self.assertEqual(result['block_trades'], {
            '2020-01-03': dict(shares='43', turnover_raw='800', records={
                '逐筆交易/單一證券': 2, '配對交易/股票組合': 3, '配對交易/單一證券': 4, '逐筆交易/股票組合': 5}),
            '2020-01-02': dict(shares='16', turnover_raw='260', records={
                '逐筆交易/單一證券': 6, '配對交易/股票組合': 7, '配對交易/單一證券': 8, '逐筆交易/股票組合': 9})})

    def test_otc_blocks_use_reported_counts_and_original_labels(self):
        text = TPEX_BLOCK_HEADER + TPEX_BLOCKS
        self.reply_batch({'daily_trade_sum': self.responder(text),
                          'BFIAUU_d': self.responder(TWSE_BLOCK_HEADER + TWSE_BLOCKS)})
        self.assertEqual(self.crawl('17265', '11756'), 0)
        path, = self.root.glob('*/17265/manifest.json')
        manifest, body = read_receipt(path, 17265)
        self.assertEqual(body, text.encode('utf-8-sig'))
        verified_capture('tpex_block_17265', 17265, manifest, body)
        otc, listed = json.loads((path.parents[1]/'report.json').read_bytes())
        self.assertEqual(otc['trade_date'], listed['trade_date'])
        self.assertEqual(otc['block_trades'], {
            '2020-01-03': dict(shares='70', turnover_raw='300', trades='9', records={
                '逐筆交易-組合型': 2, '配對交易-組合型': 3, '逐筆交易-單一型': 4, '配對交易-單一型': 5})})

    def test_blocks_require_each_category_once_per_day_and_reject_incomplete_days(self):
        for dataset, header, rows in BLOCK_CASES:
            first, rest = rows.split('\n', 1)
            for bad in ('', rest, rows + first + '\n', rows.replace('逐筆', '其他', 1),
                        rows + rest.replace('1090103', '1090102'), rows.replace('1090103', '20200103'),
                        rows.replace('1090103', '1090230'), rows.replace('1090103', '0000101'),
                        rows.replace(',0,0,0,0\n', ',0,0,0\n'), rows + '\n'):
                with self.subTest(dataset=dataset, bad=bad):
                    self.reply(header + bad)
                    self.assertEqual(self.crawl(dataset), 2)
            self.reply(header.replace('股數', '張數') + rows)
            self.assertEqual(self.crawl(dataset), 2)
        self.assertFalse(list(self.root.rglob('*.response')))
        self.assertFalse(list(self.root.rglob('manifest.json')))

    def test_blocks_reject_bad_quantities_and_market_weights(self):
        for dataset, header, rows in BLOCK_CASES:
            first, rest = rows.split('\n', 1)
            fields = first.split(',')
            invalid = [(3, '-1'), (5, '+1'), (3, '1.0'), (5, '１'), (5, '1' * 21),
                       (4, '0,2'), (4, 'NaN'), (4, ''), (6, '100.001'), (6, '1e2'), (6, '-1')]
            if dataset == '17265':
                invalid.append((2, '-1'))
            for column, value in invalid:
                with self.subTest(dataset=dataset, column=column, value=value):
                    row = fields.copy()
                    row[column] = value
                    self.reply(header + ','.join(row) + '\n' + rest)
                    self.assertEqual(self.crawl(dataset), 2)
        self.assertFalse(list(self.root.rglob('*.response')))

    def test_blocks_bound_day_count_and_preserve_exact_large_totals(self):
        rows = TWSE_BLOCKS.replace('12,0.02,120,', '12,100.00,' + '9' * 20 + ',')
        year = ''.join(rows.replace('1090103', '109' + (date(2020, 1, 1) + timedelta(days=i)).strftime('%m%d'))
                       for i in range(366))
        self.reply(TWSE_BLOCK_HEADER + year)
        self.assertEqual(self.crawl('11756'), 0)
        path, = self.root.glob('*/report.json')
        result, = json.loads(path.read_bytes())
        self.assertEqual(len(result['block_trades']), 366)
        self.assertEqual(result['block_trades']['2020-12-31']['turnover_raw'], str(100_000_000_000_000_000_679))
        self.reply(TWSE_BLOCK_HEADER + year + rows.replace('1090103', '1100101'))
        self.assertEqual(self.crawl('11756'), 2)
        self.assertEqual(len(list(self.root.rglob('*.response'))), 1)

    def test_blocks_reject_other_latest_day_and_future_day_without_losing_first_receipt(self):
        self.reply_batch({'BFIAUU_d': self.responder(TWSE_BLOCK_HEADER + TWSE_BLOCKS),
                          'daily_trade_sum': self.responder(TPEX_BLOCK_HEADER + TPEX_BLOCKS
                                                            + TPEX_BLOCKS.replace('1090103', '1090106'))})
        self.assertEqual(self.crawl('11756', '17265'), 2)
        path, = self.root.glob('*/report.json')
        listed, otc = json.loads(path.read_bytes())
        self.assertEqual(listed['status'], 'saved')
        self.assertEqual(otc, dict(id=17265, status='failed', reason='unexpected_trade_date'))
        self.assertTrue((path.parent/'11756/manifest.json').is_file())
        self.reply(TPEX_BLOCK_HEADER + TPEX_BLOCKS.replace('1090103', '9990103'))
        self.assertEqual(self.crawl('17265'), 2)
        self.assertFalse(list(self.root.glob('*/17265/*')))

    def test_twse_activity_lists_multiple_days_and_uses_latest_for_trade_date(self):
        self.reply(TWSE_ACTIVITY + TWSE_TRADES)
        self.assertEqual(self.crawl('11672', '--trade-date', '2020-01-03'), 0)
        path, = self.root.glob('*/11672/manifest.json')
        manifest, body = read_receipt(path, 11672)
        self.assertEqual(body, (TWSE_ACTIVITY + TWSE_TRADES).encode('utf-8-sig'))
        source, _ = verified_capture('twse_activity_11672', 11672, manifest, body)
        result, = json.loads((path.parents[1]/'report.json').read_bytes())
        self.assertEqual(result, dict(id=11672, status='saved', rows=2, trade_date='2020-01-03',
                                      attribution=source['attribution'], license_url=source['license_url'],
                                      activity={'2020-01-02': dict(positive_rows=0, first_record=None),
                                                '2020-01-03': dict(positive_rows=1, first_record=2)}))

    def test_tpex_activity_counts_only_rows_with_all_three_positive_quantities(self):
        zero = TPEX_TRADES.replace('1000', '12345A').replace('5,50,1', '0,0,0')
        mixed = TPEX_TRADES.replace('1000', '2000').replace('5,50,1', '5,50,0')
        text = TPEX_ACTIVITY + zero + mixed + TPEX_TRADES + TPEX_TRADES.replace('1000', '3000')
        self.reply_batch({'stk_quote': self.responder(text), 'FMTQIK': self.responder(TWSE_ACTIVITY + TWSE_TRADES)})
        self.assertEqual(self.crawl('11370', '11672'), 0)
        path, = self.root.glob('*/11370/manifest.json')
        manifest, body = read_receipt(path, 11370)
        verified_capture('tpex_activity_11370', 11370, manifest, body)
        result, listed = json.loads((path.parents[1]/'report.json').read_bytes())
        self.assertEqual(result['activity'], {'2020-01-03': dict(positive_rows=2, first_record=4)})
        self.assertEqual(result['rows'], 4)
        self.assertEqual(result['trade_date'], listed['trade_date'])

    def test_activity_rejects_invalid_dates_columns_keys_and_quantities_without_saving(self):
        for dataset, header, row in [('11672', TWSE_ACTIVITY, TWSE_TRADES), ('11370', TPEX_ACTIVITY, TPEX_TRADES)]:
            samples = [header, header + row * 2, header + '\n', header + row.rstrip() + ',',
                       header.replace('成交金額', '金額') + row, header + row.replace('1090103', '1990103'),
                       header + row.replace('1090103', '2020-01-03'), header + row.replace('1090103', '1090132')]
            if dataset == '11370':
                samples.extend([header + row.replace('1000', 'X'), header + row.replace('甲', ''),
                                header + row + row.replace('1000', '2000').replace('1090103', '1090102'),
                                header + row.replace('5,50,1', '0,50,-1')])
            else:
                samples.extend(header + row.replace('10,100,2', value)
                               for value in ('0,x,2', '-1,1,1', '1,1,', '1,1,1.0'))
            for i, text in enumerate(samples):
                with self.subTest(dataset=dataset, case=i):
                    self.reply(text)
                    self.assertEqual(self.crawl(dataset), 2)
        self.assertFalse(list(self.root.rglob('*.response')))
        self.assertFalse(list(self.root.rglob('manifest.json')))

    def test_activity_rejects_mismatched_latest_day_but_keeps_valid_first_capture(self):
        self.reply_batch({'stk_quote': self.responder(TPEX_ACTIVITY + TPEX_TRADES),
                          'FMTQIK': self.responder(TWSE_ACTIVITY + TWSE_TRADES.replace('1090103', '1090104'))})
        self.assertEqual(self.crawl('11370', '11672'), 2)
        path, = self.root.glob('*/report.json')
        otc, listed = json.loads(path.read_bytes())
        self.assertEqual(otc['status'], 'saved')
        self.assertEqual(listed, dict(id=11672, status='failed', reason='unexpected_trade_date'))
        self.assertTrue((path.parent/'11370/manifest.json').is_file())
        self.assertFalse((path.parent/'11672/11672.response').exists())

    def test_exright_receipt_replays_both_event_and_date_only_rows_outside_trade_date(self):
        from datetime import datetime, timezone
        from local.tpex_action_evidence import read_capture
        text = ACTION_HEADER + ACTION_ROW + '20990105' + ',' * 20 + '\n'
        self.reply_batch({'exDailyQ': self.responder(text), 'BWIBBU': self.responder(LISTED + ROW)})
        self.assertEqual(self.crawl('11633', '11764', '--trade-date', '2020-01-02'), 0)
        manifest, = self.root.glob('*/11633/manifest.json')
        action, price = json.loads((manifest.parents[1]/'report.json').read_bytes())
        self.assertNotIn('trade_date', action)
        self.assertEqual(price['trade_date'], '2020-01-02')
        source, events = read_capture(manifest, datetime.now(timezone.utc), {'TW:1000'})
        self.assertEqual(action['rows'], 2)
        self.assertEqual(action['row_dates'], ['2020-01-03', '2099-01-05'])
        self.assertEqual(action['identified_event_rows'], 1)
        self.assertEqual(action['date_only_rows'], 1)
        self.assertEqual(source['row_dates'], action['row_dates'])
        self.assertEqual([(e['row_number'], e['marker']) for e in events], [(2, '息')])
        self.assertEqual(read_capture(manifest, datetime(2019, 1, 1, tzinfo=timezone.utc), {'TW:1000'}), (None, []))

    def test_exright_capture_rejects_empty_unreadable_or_oversized_rows_before_saving(self):
        oversized = ACTION_ROW.replace('測試', 'x' * 1024) * 2048
        for rows in ('', ACTION_ROW.replace('息', '?'), ACTION_ROW.replace('1090103', '1090132'),
                     ACTION_ROW.replace('1000', ''), ACTION_ROW.rstrip() + ',', oversized):
            with self.subTest(size=len(rows)):
                self.reply(ACTION_HEADER + rows)
                self.assertEqual(self.crawl('11633'), 2)
        self.assertFalse(list(self.root.rglob('11633.response')))
        self.assertFalse(list(self.root.rglob('manifest.json')))

    def test_exright_capture_keeps_placeholder_without_claiming_events(self):
        self.reply(ACTION_HEADER + '1090103' + ',' * 20 + '\n')
        self.assertEqual(self.crawl('11633'), 0)
        path, = self.root.glob('*/report.json')
        action, = json.loads(path.read_bytes())
        self.assertEqual(action['identified_event_rows'], 0)
        self.assertEqual(action['date_only_rows'], 1)
        self.assertNotIn('trade_date', action)

    def read_news_capture(self, dataset, text, count):
        from local.news_import import main as import_news
        path, = self.root.glob(f'*/{dataset}/manifest.json')
        self.assertEqual(read_receipt(path, dataset)[1], text.encode('utf-8-sig'))
        output = self.root/'news.json'
        import_news(['--dataset', str(dataset), '--manifest', str(path), '--output', str(output)])
        index = json.loads(output.read_bytes())
        self.assertEqual(index['documents'], [])
        summary, = json.loads((path.parents[1]/'report.json').read_bytes())
        source, = index['sources']
        self.assertEqual(summary, dict(id=dataset, status='saved', rows=count,
                                       attribution=source['attribution'], license_url=source['license_url']))
        return index['articles']

    def test_twse_news_capture_preserves_csv_for_offline_index_only(self):
        from local.tests.test_news_index import A, B, HEADER, TITLE, ROW as news_row
        stream = io.StringIO(newline='')
        csv.writer(stream).writerows([HEADER, news_row, [TITLE, B, '1091105']])
        self.reply(stream.getvalue())
        self.assertEqual(self.crawl('11546'), 0)
        self.assertEqual(self.http.call_count, 1)
        self.assertEqual(self.http.call_args.args[0].full_url,
                         'https://www.twse.com.tw/news/newsList?response=open_data')
        entries = self.read_news_capture(11546, stream.getvalue(), 2)
        self.assertEqual([entry['link'] for entry in entries], [A, B])

    def test_fsc_news_capture_requests_only_xml_feed_and_keeps_description_out_of_report(self):
        from local.tests.test_fsc_news import ARTICLE, RESOURCE, feed, item
        xml = feed(item(description='<description>私有原件</description>')).decode()
        self.reply(xml, mime='text/xml; charset=UTF-8')
        self.assertEqual(self.crawl('6040'), 0)
        self.assertEqual(self.http.call_count, 1)
        request = self.http.call_args.args[0]
        self.assertEqual(request.full_url, RESOURCE)
        self.assertIn('text/xml', request.get_header('Accept'))
        article, = self.read_news_capture(6040, xml, 1)
        self.assertEqual(article['external_id'], ARTICLE)
        self.assertTrue(article['has_description'])
        self.assertNotIn('description', article)

    def test_mixed_news_batch_refuses_invalid_xml_keeps_csv_and_checks_only_dated_reports(self):
        from local.tests.test_news_index import A
        from local.tests.test_fsc_news import feed, item
        rss = feed(item(), item()).decode()
        self.reply_batch({'/news/newsList': self.responder(f'標題,連結,日期\n測試,{A},1091105\n'),
                          '/RSS/Messages': self.responder(rss, mime='application/xml'),
                          'BWIBBU_d': self.responder(LISTED + ROW)})
        self.assertEqual(self.crawl('11546', '6040', '11764', '--trade-date', '2020-01-02'), 2)
        path, = self.root.glob('*/report.json')
        csv_news, fsc, daily = json.loads(path.read_bytes())
        self.assertEqual(fsc, dict(id=6040, status='failed', reason='invalid_xml'))
        self.assertEqual((csv_news['status'], daily['trade_date']), ('saved', '2020-01-02'))
        self.assertNotIn('trade_date', csv_news)
        self.assertEqual({p.name for p in path.parent.iterdir()}, {'11546', '11764', 'report.json'})

    def test_news_capture_requires_private_index_scope_before_any_http(self):
        registry = json.loads(Path('local/official_datasets.json').read_bytes())
        source, = (r for r in registry if r['dataset_id'] == 'fsc_news_6040')
        for key, value in [('permitted_use', 'unreviewed'), ('kind', 'other'), ('format', 'csv'),
                           ('resource_url', 'https://www.fsc.gov.tw/ch/home.jsp'), ('manual_capture_reviewed_at', '')]:
            changed = [dict(r, **{key: value}) if r is source else r for r in registry]
            with self.subTest(key=key), patch.object(Path, 'read_bytes', return_value=json.dumps(changed).encode()):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    self.crawl('11546', '6040')
        self.http.assert_not_called()
        self.assertFalse(list(self.root.iterdir()))

    def test_news_capture_rechecks_review_after_success_in_same_process(self):
        from local.tests.test_fsc_news import feed, item
        self.reply(feed(item()).decode(), mime='application/xml')
        self.assertEqual(self.crawl('6040'), 0)
        registry = json.loads(Path('local/official_datasets.json').read_bytes())
        source, = (r for r in registry if r['dataset_id'] == 'fsc_news_6040')
        del source['manual_capture_reviewed_at']
        with patch.object(Path, 'read_bytes', return_value=json.dumps(registry).encode()):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.crawl('6040')
        self.assertEqual(self.http.call_count, 1)
        self.assertEqual(len(list(self.root.glob('*/report.json'))), 1)

    def test_news_capture_rejects_mismatched_mime_and_invalid_indexes_without_saving_content(self):
        from local.tests.test_fsc_news import feed, item
        from local.tests.test_news_index import A
        csv_text = f'標題,連結,日期\n私有標題,{A},1091105\n'
        xml = feed(item()).decode()
        cases = [('6040', xml, 'text/csv', 'invalid_receipt'),
                 ('11546', csv_text, 'application/xml', 'invalid_receipt'),
                 ('6040', xml.replace('<rss ', '<!DOCTYPE rss><rss '), 'text/xml', 'invalid_xml'),
                 ('6040', feed().decode(), 'text/xml', 'invalid_xml'),
                 ('11546', csv_text.replace('1091105', '9991105'), 'text/csv', 'invalid_csv'),
                 ('11546', csv_text.replace(A, 'https://example.org/article'), 'text/csv', 'invalid_csv'),
                 ('11546', csv_text + csv_text.splitlines()[1], 'text/csv', 'invalid_csv')]
        for dataset, text, mime, reason in cases:
            with self.subTest(dataset=dataset, mime=mime, reason=reason):
                before = set(self.root.iterdir())
                self.reply(text, mime=mime)
                self.assertEqual(self.crawl(dataset), 2)
                folder, = set(self.root.iterdir()) - before
                self.assertEqual(list(folder.iterdir()), [folder/'report.json'])
                self.assertEqual(json.loads((folder/'report.json').read_bytes()),
                                 [dict(id=int(dataset), status='failed', reason=reason)])
        self.assertEqual(self.http.call_count, len(cases))

    def test_short_sale_preserves_signed_adjustment_and_receipt(self):
        self.reply(SHORT_BALANCES + SHORT_ROW)
        self.assertEqual(self.crawl('11632', '--trade-date', '2020-01-02'), 0)
        path, = self.root.glob('*/11632/manifest.json')
        manifest, raw = read_receipt(path, 11632)
        source, _ = verified_capture('tpex_margin_sbl_11632', 11632, manifest, raw)
        self.assertEqual(raw, (SHORT_BALANCES + SHORT_ROW).encode('utf-8-sig'))
        summary, = json.loads((path.parents[1]/'report.json').read_bytes())
        self.assertEqual(summary, dict(id=11632, status='saved', rows=1, trade_date='2020-01-02',
                                       attribution=source['attribution'], license_url=source['license_url']))

    def test_short_sale_rejects_each_unbalanced_account_even_when_differences_cancel(self):
        for changed in ({7: '9'}, {13: '18'}, {7: '9', 13: '18'}, {12: '2'}):
            with self.subTest(changed=changed):
                row = SHORT_ROW.rstrip().split(',')
                for i, value in changed.items():
                    row[i] = value
                self.reply(SHORT_BALANCES + ','.join(row))
                self.assertEqual(self.crawl('11632'), 2)
        self.assertFalse(list(self.root.rglob('manifest.json')))

    def test_short_sale_requires_roc_date_and_unsigned_quantities_except_adjustment(self):
        for index, bad in [(0, '20200102'), (0, '0000102'), (8, '-1'), (14, '2_0'), (8, '1' * 17),
                           (8, '１２'), (12, ''), (12, '-2.0'), (12, '-02_0'), (8, '0.0')]:
            with self.subTest(index=index, bad=bad):
                row = SHORT_ROW.rstrip().split(',')
                row[index] = bad
                self.reply(SHORT_BALANCES + ','.join(row))
                self.assertEqual(self.crawl('11632'), 2)
        self.assertFalse(list(self.root.rglob('11632.response')))

    def test_short_sale_volumes_and_amounts_saved_with_zero_and_attribution(self):
        body = SHORT_TRADES + TRADE_ROW + '1090102,1000,乙,1,8000,0,0'
        self.reply(body)
        self.assertEqual(self.crawl('17249'), 0)
        path, = self.root.glob('*/17249/manifest.json')
        manifest, raw = read_receipt(path, 17249)
        source, _ = verified_capture('tpex_short_sell_17249', 17249, manifest, raw)
        self.assertEqual(raw, body.encode('utf-8-sig'))
        summary, = json.loads((path.parents[1]/'report.json').read_bytes())
        self.assertEqual(summary, dict(id=17249, status='saved', rows=2, trade_date='2020-01-02',
                                       attribution=source['attribution'], license_url=source['license_url']))

    def test_short_sale_rejects_invalid_fields_anywhere_in_the_file(self):
        for dataset, header, row in [('17249', SHORT_TRADES, TRADE_ROW), ('11632', SHORT_BALANCES, SHORT_ROW)]:
            for invalid in [header, header.replace('日期', '日') + row, header + row + row,
                            header + row + '1090102,1000', header + row.replace('測試', ' '),
                            header + row.replace('01234A', '!!!'), header + row.replace('1090102', '1090230'),
                            header + row + row.replace('01234A', '1000').replace('1090102', '1090103')]:
                with self.subTest(dataset=dataset, invalid=invalid):
                    self.reply(invalid)
                    self.assertEqual(self.crawl(dataset), 2)
        self.assertFalse(list(self.root.rglob('manifest.json')))

    def test_short_sale_nonnegative_volume_and_amount_without_filling_gaps(self):
        for value in ['', '-1', '1.5', '1' * 17]:
            with self.subTest(value=value):
                self.reply(SHORT_TRADES + TRADE_ROW.replace('20000', value))
                self.assertEqual(self.crawl('17249'), 2)
        self.assertFalse(list(self.root.rglob('17249.response')))

    def test_short_sale_mixed_trade_days_keep_first_receipt_only(self):
        self.reply_batch({'margin_sbl_result': self.responder(SHORT_BALANCES + SHORT_ROW),
                          'shtsell_result': self.responder(SHORT_TRADES + TRADE_ROW.replace('1090102', '1090103'))})
        self.assertEqual(self.crawl('11632', '17249'), 2)
        path, = self.root.glob('*/report.json')
        first, second = json.loads(path.read_bytes())
        self.assertEqual(first['status'], 'saved')
        self.assertEqual(second, dict(id=17249, status='failed', reason='unexpected_trade_date'))
        self.assertTrue((path.parent/'11632/manifest.json').is_file())
        self.assertFalse((path.parent/'17249/17249.response').exists())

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
        self.reply_batch({
            'BWIBBU_d': self.responder(LISTED + ROW),
            'pera_result': self.responder('資料日期,股票代號,名稱,本益比,每股股利,殖利率,股價淨值比\n'
                                          '1090103,1000,測試,N/A,2,1,3\n'),
        })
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

    def test_session_receipts_keep_raw_units_and_production_dates(self):
        for case in SESSIONS:
            dataset, row = case.dataset, case.row
            with self.subTest(dataset=dataset):
                data = case.header + row + case.empty + case.zero
                filename = case.prefix + '_ALL_20200102.csv'
                self.reply(data, disposition=f'attachment; filename="{filename}"')
                self.assertEqual(self.crawl(dataset), 0)
                manifest, = self.root.glob(f'*/{dataset}/manifest.json')
                receipt, body = read_receipt(manifest, int(dataset))
                self.assertEqual(body, data.encode('utf-8-sig'))
                _, entry = verified_capture(case.source, int(dataset), receipt, body)
                result, = json.loads((manifest.parents[1]/'report.json').read_bytes())
                self.assertEqual(result['filename'], filename)
                self.assertEqual(result['production_date'], '2020-01-02')
                self.assertNotIn('trade_date', result)
                self.assertEqual(result['sha256'], entry['sha256'])
                self.assertEqual((result['rows'], result['reported_rows']), (3, 2))
                self.assertEqual(result['totals'], {case.unit: '10', '成交筆數': '2', '成交金額': case.amount})

    def test_session_numeric_limits(self):
        limit = '9' * 20
        for case in SESSIONS:
            for price, size, expected in [(limit + '.' + limit, limit, 0),
                                          (limit + '0', '1', 2), ('1.' + limit + '0', '1', 2),
                                          ('1', limit + '0', 2)]:
                with self.subTest(dataset=case.dataset, price=price, size=size):
                    fields, = csv.DictReader(io.StringIO(case.header + case.row))
                    fields.update(成交價=price, 最後揭示買量=size)
                    output = io.StringIO()
                    csv.writer(output).writerow(fields.values())
                    row = output.getvalue()
                    self.reply(case.header + row, disposition=f'attachment; filename="{case.prefix}_ALL_20200102.csv"')
                    self.assertEqual(self.crawl(case.dataset), expected)

    def test_session_counts_explicit_zeroes_without_price(self):
        self.reply_batch({
            'TWT53U': self.responder(ODD_HEADER + '1000,甲,0,0,0,,,,,\n',
                                     disposition='attachment; filename="TWT53U_ALL_20200101.csv"'),
            'BFT41U': self.responder(FIXED_HEADER + '1000,甲,0,0,0,,,\n',
                                     disposition='attachment; filename="BFT41U_ALL_20200102.csv"'),
        })
        self.assertEqual(self.crawl('11676', '11678'), 0)
        report, = self.root.glob('*/report.json')
        for result in json.loads(report.read_bytes()):
            self.assertEqual(result['reported_rows'], 1)
            self.assertEqual(list(result['totals'].values()), ['0', '0', '0'])

    def test_session_rejects_ambiguous_dates_before_saving(self):
        for case in SESSIONS:
            disposition = f'attachment; filename="{case.prefix}_ALL_20200102.csv"'
            for bad in (None, [disposition, disposition], disposition.replace(case.prefix, 'MI_MARGN'),
                        disposition.replace('20200102', '20200230'), disposition.replace('2020', '2999')):
                with self.subTest(dataset=case.dataset, bad=bad):
                    self.reply(case.header + case.row, disposition=bad)
                    self.assertEqual(self.crawl(case.dataset), 2)
        self.assertFalse(list(self.root.rglob('*.response')))
        for report in self.root.glob('*/report.json'):
            self.assertEqual(json.loads(report.read_bytes())[0]['reason'], 'invalid_filename')

    def test_session_does_not_allow_trade_date_even_in_mixed_batches(self):
        for case in SESSIONS:
            with self.assertRaises(SystemExit) as failure, redirect_stderr(io.StringIO()):
                self.crawl('11764', '--datasets', case.dataset, '--trade-date', '2020-01-02')
            self.assertEqual(failure.exception.code, 2)
        self.http.assert_not_called()

    def test_session_rejects_malformed_rows_before_saving(self):
        for case in SESSIONS:
            header, row = case.header, case.row
            for bad in (header, header.replace(case.unit, '股數') + row, header + row * 2,
                        header + row.replace('01234A', 'X'), header + row.replace('甲', ''),
                        header + row.rstrip() + ',\n', header + row.rsplit(',', 1)[0],
                        header + row.replace(',10,', ',,'),
                        header + row.replace(',10,', ',-1,'), header + row.replace(',2,', ',1.5,'),
                        header + row.replace('150', '9' * 21), header + row.replace('15.00', ''),
                        header + row.replace('15.00', '1e9'), header + row.replace(',1,', ',NaN,'),
                        header + case.empty.replace(',,,', ',,1,', 1)):
                with self.subTest(dataset=case.dataset, bad=bad):
                    self.reply(bad, disposition=f'attachment; filename="{case.prefix}_ALL_20200102.csv"')
                    self.assertEqual(self.crawl(case.dataset), 2)
        self.assertFalse(list(self.root.rglob('manifest.json')))
        self.assertFalse(list(self.root.rglob('*.response')))

    def test_invalid_session_does_not_discard_other_report(self):
        self.reply_batch({
            'TWT53U': self.responder(ODD_HEADER, disposition='attachment; filename="TWT53U_ALL_20200101.csv"'),
            'BFT41U': self.responder(FIXED_HEADER + '1000,甲,,,,10,,\n',
                                     disposition='attachment; filename="BFT41U_ALL_20200102.csv"'),
        })
        self.assertEqual(self.crawl('11676', '11678'), 2)
        report, = self.root.glob('*/report.json')
        first, second = json.loads(report.read_bytes())
        self.assertEqual(first['reason'], 'invalid_csv')
        self.assertEqual(second['reported_rows'], 0)
        self.assertTrue((report.parent/'11678/manifest.json').is_file())
        self.assertFalse((report.parent/'11676/manifest.json').exists())

    def test_margin_filename_is_production_only(self):
        text = MARGIN + MARGIN_ROW
        self.reply(text, disposition=DISPOSITION)
        self.assertEqual(self.crawl('11680'), 0)
        manifest, = self.root.glob('*/11680/manifest.json')
        receipt, body = read_receipt(manifest, 11680)
        self.assertEqual(body, text.encode('utf-8-sig'))
        _, entry = verified_capture('twse_margin_11680', 11680, receipt, body)
        result, = json.loads((manifest.parents[1]/'report.json').read_bytes())
        self.assertEqual(result['filename'], 'MI_MARGN_ALL_20200102.csv')
        self.assertEqual(result['production_date'], '2020-01-02')
        self.assertEqual(result['sha256'], entry['sha256'])
        self.assertEqual(result['rows'], 1)
        self.assertNotIn('trade_date', result)

    def test_margin_columns_blanks_and_explicit_zero_are_distinct(self):
        self.reply(MARGIN + MARGIN_ROW + '1001,示例,0, ,0,,5,12,4,0,,,0,1,0,註\n', disposition=DISPOSITION)
        self.assertEqual(self.crawl('11680'), 0)
        report, = self.root.glob('*/report.json')
        result, = json.loads(report.read_bytes())
        self.assertEqual((result['blank_cells'], result['zero_cells']), (5, 5))
        self.assertEqual(result['checked_balances'], {'financing': 1, 'short': 1})

    def test_margin_rejects_bad_identity_schema_numbers_and_conflicting_balances(self):
        for bad in [MARGIN.replace('融資限額', '限額') + MARGIN_ROW, MARGIN + MARGIN_ROW * 2,
                    MARGIN + MARGIN_ROW.replace('測試', ''), MARGIN + MARGIN_ROW.replace('1000', 'X'),
                    MARGIN + MARGIN_ROW.replace('25', '-1'), MARGIN + MARGIN_ROW.replace('10,3', '1.2,3'),
                    MARGIN + MARGIN_ROW.replace('25', '26'), MARGIN + MARGIN_ROW.replace('12', '13'),
                    MARGIN + MARGIN_ROW + ',' * 15 + '\n', MARGIN]:
            with self.subTest(bad=bad):
                self.reply(bad, disposition=DISPOSITION)
                self.assertEqual(self.crawl('11680'), 2)
        self.assertFalse(list(self.root.rglob('manifest.json')))

    def test_margin_rejects_ambiguous_or_invalid_production_dates(self):
        for header in (None, DISPOSITION.replace('20200102', '29991231'),
                       DISPOSITION.replace('20200102', '20200230'),
                       DISPOSITION.replace('MI_', '../MI_'), [DISPOSITION, DISPOSITION]):
            with self.subTest(header=header):
                self.reply(MARGIN + MARGIN_ROW, disposition=header)
                self.assertEqual(self.crawl('11680'), 2)
        self.assertFalse(list(self.root.rglob('11680.response')))
        for report in self.root.glob('*/report.json'):
            self.assertEqual(json.loads(report.read_bytes())[0]['reason'], 'invalid_filename')

    def test_margin_cannot_claim_a_trade_date_even_in_a_batch(self):
        with self.assertRaises(SystemExit) as failure, redirect_stderr(io.StringIO()):
            self.crawl('11764', '11680', '--trade-date', '2020-01-02')
        self.assertEqual(failure.exception.code, 2)
        self.http.assert_not_called()

    def test_margin_production_date_does_not_select_daily_date(self):
        self.reply_batch({
            'MI_MARGN': self.responder(MARGIN + MARGIN_ROW, disposition=DISPOSITION.replace('20200102', '20200101')),
            'BWIBBU_d': self.responder(LISTED + ROW),
        })
        self.assertEqual(self.crawl('11680', '--datasets', '11764'), 0)
        report, = self.root.glob('*/report.json')
        first, second = json.loads(report.read_bytes())
        self.assertEqual(first['production_date'], '2020-01-01')
        self.assertEqual(second['trade_date'], '2020-01-02')

    def test_repeated_dataset_options_cannot_hide_a_date_conflict_or_duplicate(self):
        self.reply(LISTED + ROW)
        for args in [('11680', '--datasets', '11764', '--trade-date', '2020-01-02'),
                     ('11764', '--datasets', '11764')]:
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.crawl(*args)
        self.http.assert_not_called()

    def test_dealer_preserves_dated_original_with_signed_components(self):
        self.reply(DEALER + DEALER_ROW)
        self.assertEqual(self.crawl('11857', '--trade-date', '2020-01-02'), 0)
        path, = self.root.glob('*/11857/manifest.json')
        manifest, raw = read_receipt(path, 11857)
        self.assertEqual(raw, (DEALER + DEALER_ROW).encode('utf-8-sig'))
        _, receipt = verified_capture('tpex_dealer_11857', 11857, manifest, raw)
        self.assertEqual(receipt['url'], 'https://www.tpex.org.tw/web/stock/3insti/dealer_trading/'
                         'dealtr_hedge_result.php?l=zh-tw&t=D&type=buy&o=data')
        result, = json.loads((path.parents[1]/'report.json').read_bytes())
        self.assertEqual(result['unit_status'], 'unverified')
        self.assertEqual((result['rows'], result['trade_date']), (1, '2020-01-02'))

    def test_dealer_rejects_incomplete_or_ambiguous_ranking_without_receipt(self):
        another = '1090102,2,1000,示例,0,0,0,0,0,0,0\n'
        for body in (DEALER, DEALER + '\n', DEALER.replace('金額', '股數') + DEALER_ROW,
                     DEALER + DEALER_ROW.replace(',4\n', '\n'),
                     DEALER + DEALER_ROW.replace(',4\n', ',4,\n'),
                     DEALER + DEALER_ROW.replace('01234A', '12-34'),
                     DEALER + DEALER_ROW.replace('測試', ' '),
                     DEALER + DEALER_ROW + another.replace('1000', '01234A'),
                     DEALER + DEALER_ROW + another.replace(',2,', ',1,'),
                     DEALER + DEALER_ROW + another.replace(',2,', ',3,'),
                     DEALER + DEALER_ROW + another.replace('1090102', '1090103'),
                     DEALER + DEALER_ROW.replace('1090102', '9990102'),
                     DEALER + DEALER_ROW.replace('1090102', '２０２００１０２')):
            with self.subTest(body=body):
                self.reply(body)
                self.assertEqual(self.crawl('11857'), 2)
        self.assertFalse(list(self.root.rglob('manifest.json')))
        self.assertFalse(list(self.root.rglob('11857.response')))

    def test_dealer_flags_each_net_discrepancy_and_counts_affected_rows_once(self):
        text = (DEALER + DEALER_ROW
                + '1090102,2,1000,示例,5,4,2,4,1,2,3\n'
                + '1090102,3,1001,範例,2,1,1,1,1,-1,0\n')
        self.reply(text)
        self.assertEqual(self.crawl('11857'), 0)
        report, = self.root.glob('*/report.json')
        result, = json.loads(report.read_bytes())
        self.assertEqual(result['unit_status'], 'unverified')
        self.assertEqual(result['net_differences'], dict(proprietary=1, hedging=2, total=1, rows=2))
        self.assertEqual((report.parent/'11857/11857.response').read_bytes(), text.encode('utf-8-sig'))
        self.assertNotIn('示例', report.read_text())

    def test_dealer_rejects_missing_or_malformed_amounts_and_negative_purchases_or_sales(self):
        for index, value in [(4, '-1'), (5, '-4'), (7, '-8'), (8, '-2'), (6, ''), (9, '--'),
                             (10, '1.5'), (4, '9'*17), (5, '1_0'), (7, '２')]:
            with self.subTest(index=index, value=value):
                row = DEALER_ROW.strip().split(',')
                row[index] = value
                self.reply(DEALER + ','.join(row) + '\n')
                self.assertEqual(self.crawl('11857'), 2)
        self.assertFalse(list(self.root.rglob('manifest.json')))

    def test_dealer_participates_in_batch_date_check(self):
        self.reply_batch({
            'dealtr_hedge_result': self.responder(DEALER + DEALER_ROW),
            'BWIBBU_d': self.responder(LISTED + ROW.replace('20200102', '20200103')),
        })
        self.assertEqual(self.crawl('11857', '11764'), 2)
        path, = self.root.glob('*/report.json')
        saved, failed = json.loads(path.read_bytes())
        self.assertEqual(saved['net_differences']['rows'], 0)
        self.assertEqual(failed, dict(id=11764, status='failed', reason='unexpected_trade_date'))
        self.assertFalse((path.parent/'11764/manifest.json').exists())

    def test_dealer_year_zero_cannot_anchor_a_batch(self):
        self.reply(DEALER + DEALER_ROW.replace('1090102', '0000102'))
        self.assertEqual(self.crawl('11857'), 2)
        path, = self.root.glob('*/report.json')
        self.assertEqual(json.loads(path.read_bytes()), [dict(id=11857, status='failed', reason='invalid_csv')])
        self.assertFalse((path.parent/'11857/manifest.json').exists())

    def test_margin_usage_preserves_original_and_validates_receipt(self):
        text = '資料日期,排行,代號,名稱,使用率\n1090102,1,01234A,測試,12.30\n'
        self.reply(text)
        self.assertEqual(self.crawl('20212', '--trade-date', '2020-01-02'), 0)
        path, = self.root.glob('*/20212/manifest.json')
        manifest, raw = read_receipt(path, 20212)
        self.assertEqual(raw, text.encode('utf-8-sig'))
        _, receipt = verified_capture('tpex_margin_usage_20212', 20212, manifest, raw)
        self.assertTrue(receipt['url'].endswith('mgused_result.php?l=zh-tw&t=D&type=Marg&o=data'))
        result, = json.loads((path.parents[1]/'report.json').read_bytes())
        self.assertEqual((result['rows'], result['trade_date']), (1, '2020-01-02'))

    def test_margin_gain_reports_differences_without_rewriting_balances(self):
        text = ('資料日期,排行,代號,名稱,前日餘額,本日餘額,使用張數\n'
                '1090102,1,01234A,測試,2,6,4\n1090102,2,1000,測試二,0,3,2\n')
        self.reply(text)
        self.assertEqual(self.crawl('20213'), 0)
        path, = self.root.glob('*/20213/manifest.json')
        manifest, raw = read_receipt(path, 20213)
        self.assertEqual(raw, text.encode('utf-8-sig'))
        _, receipt = verified_capture('tpex_margin_gain_20213', 20213, manifest, raw)
        self.assertTrue(receipt['url'].endswith('margin_rank_result.php?l=zh-tw&t=D&type=MargGain&o=data'))
        result, = json.loads((path.parents[1]/'report.json').read_bytes())
        self.assertEqual((result['rows'], result['trade_date'], result['change_differences']), (2, '2020-01-02', 1))

    def test_malformed_margin_rankings_never_issue_receipts(self):
        usage = '資料日期,排行,代號,名稱,使用率\n'
        gain = '資料日期,排行,代號,名稱,前日餘額,本日餘額,使用張數\n'
        first = '1090102,1,1000,測試,'
        second = '1090102,2,1001,測試二,'
        for dataset, text in [
            ('20212', usage),
            ('20212', usage + first + '1.234'),
            ('20212', usage + first + '-1'),
            ('20212', usage + first + 'NaN'),
            ('20212', usage + first + '1\n' + second.replace('1001', '1000') + '0'),
            ('20212', usage + first + '1\n' + second.replace('1090102', '1090103') + '0'),
            ('20212', usage + second + '1'),
            ('20212', usage + first.replace('1090102', '1090230') + '1'),
            ('20213', gain.replace('前日餘額', '餘額') + first + '0,2,2'),
            ('20213', gain + first + '2,3'),
            ('20213', gain + first + '2,3,'),
            ('20213', gain + first + '2,-3,1'),
            ('20213', gain + first + '2,3,1.0'),
            ('20213', gain + first.replace('測試', ' ') + '2,3,1'),
        ]:
            with self.subTest(dataset=dataset, text=text):
                self.reply(text)
                self.assertEqual(self.crawl(dataset), 2)
        self.assertFalse(list(self.root.rglob('manifest.json')))
        self.assertFalse(list(self.root.rglob('*.response')))

    def test_margin_rankings_share_the_batch_trade_date(self):
        self.reply_batch({
            'mgused_result': self.responder('資料日期,排行,代號,名稱,使用率\n1090102,1,1000,測試,0\n'),
            'margin_rank_result': self.responder('資料日期,排行,代號,名稱,前日餘額,本日餘額,使用張數\n'
                                                 '1090103,1,1000,測試,0,2,2\n'),
        })
        self.assertEqual(self.crawl('20212', '20213'), 2)
        path, = self.root.glob('*/report.json')
        saved, failed = json.loads(path.read_bytes())
        self.assertEqual(saved['status'], 'saved')
        self.assertEqual(failed, dict(id=20213, status='failed', reason='unexpected_trade_date'))
        self.assertTrue((path.parent/'20212/manifest.json').is_file())
        self.assertFalse((path.parent/'20213/manifest.json').exists())

    def test_announcement_capture_replays_multiline_duplicates_without_following_links(self):
        from local.announcement_import import main as import_announcement
        row = [*ANNOUNCEMENT_ROW[:-1], ANNOUNCEMENT_ROW[-1] + ' https://example.invalid/post']
        raw = announcement_csv(row, row)
        self.reply(raw)
        self.assertEqual(self.crawl('18415'), 0)
        self.http.assert_called_once()
        self.assertEqual(self.http.call_args.args[0].full_url, 'https://mopsfin.twse.com.tw/opendata/t187ap04_L.csv')
        path, = self.root.glob('*/18415/manifest.json')
        self.assertEqual((path.parent/'18415.response').read_bytes(), raw.encode('utf-8-sig'))
        report = path.parents[1]/'report.json'
        result, = json.loads(report.read_bytes())
        self.assertEqual((result['rows'], result['announcements'], result['report_date']), (2, 1, '2020-01-03'))
        self.assertNotIn('trade_date', result)
        self.assertNotIn(row[5], report.read_text())
        self.assertNotIn('example.invalid', report.read_text())
        output = self.root/'announcements.json'
        import_announcement(['--manifest', str(path), '--dataset', '18415', '--output', str(output)])
        payload = json.loads(output.read_bytes())
        self.assertEqual(payload['documents'][0]['content'], row[-1])
        self.assertEqual(payload['metadata']['records'][0]['csv_records'], [2, 3])

    def test_otc_announcement_report_does_not_set_or_consume_a_trade_date(self):
        self.reply_batch({
            't187ap04_O.csv': self.responder(announcement_csv(ANNOUNCEMENT_ROW)),
            'BWIBBU_d': self.responder(LISTED + ROW),
        })
        self.assertEqual(self.crawl('18418', '11764', '--trade-date', '2020-01-02'), 0)
        path, = self.root.glob('*/report.json')
        announcement, valuation = json.loads(path.read_bytes())
        self.assertEqual(announcement['report_date'], '2020-01-03')
        self.assertNotIn('trade_date', announcement)
        self.assertEqual(valuation['trade_date'], '2020-01-02')
        manifest, raw = read_receipt(path.parent/'18418/manifest.json', 18418)
        _, entry = verified_capture('tpex-mops-18418', 18418, manifest, raw)
        self.assertEqual(entry['url'], 'https://mopsfin.twse.com.tw/opendata/t187ap04_O.csv')

    def test_conflicting_announcement_report_dates_keep_previous_capture(self):
        row = ANNOUNCEMENT_ROW
        self.reply_batch({
            't187ap04_L.csv': self.responder(announcement_csv(row)),
            't187ap04_O.csv': self.responder(announcement_csv(row, ['1090104', row[1], '90000', *row[3:]])),
        })
        self.assertEqual(self.crawl('18415', '18418'), 2)
        report, = self.root.glob('*/report.json')
        saved, failed = json.loads(report.read_bytes())
        self.assertEqual(saved['status'], 'saved')
        self.assertEqual(failed, dict(id=18418, status='failed', reason='invalid_csv'))
        self.assertTrue((report.parent/'18415/manifest.json').is_file())
        self.assertFalse((report.parent/'18418/manifest.json').exists())
        self.assertFalse((report.parent/'18418/18418.response').exists())

    def test_announcement_rejection_hides_text_and_issues_no_receipt(self):
        row = ANNOUNCEMENT_ROW
        for body in (announcement_csv(), announcement_csv(row).replace('發言日期', '日期'),
                     announcement_csv(row[:-1]), announcement_csv(row, [*row[:-1], '內容衝突']),
                     announcement_csv(['1090101', *row[1:]]),
                     announcement_csv([*row[:2], '240000', *row[3:]]),
                     announcement_csv(['8990101', '8990101', *row[2:]])):
            with self.subTest(body=body):
                self.reply(body)
                self.assertEqual(self.crawl('18415'), 2)
        for path in self.root.glob('*/report.json'):
            self.assertEqual(json.loads(path.read_bytes()), [dict(id=18415, status='failed', reason='invalid_csv')])
        self.assertFalse(list(self.root.rglob('manifest.json')))
        self.assertFalse(list(self.root.rglob('*.response')))

    def test_industry_capture_replays_classifications_without_financial_metrics(self):
        from local.industry_import import main as import_industry
        raw = industry_csv(INDUSTRY_ROW, SECOND_INDUSTRY_ROW)
        self.reply(raw)
        self.assertEqual(self.crawl('20756'), 0)
        path, = self.root.glob('*/20756/manifest.json')
        self.assertEqual((path.parent/'20756.response').read_bytes(), raw.encode('utf-8-sig'))
        receipt, = json.loads(path.read_bytes())
        self.assertEqual(receipt['url'], 'https://mopsfin.twse.com.tw/opendata/t187ap14_L.csv')
        report, = json.loads((path.parents[1]/'report.json').read_bytes())
        self.assertEqual((report['rows'], report['industries'], report['report_date'], report['period_end']),
                         (2, 1, '2020-10-14', '2020-09-30'))
        self.assertEqual(set(report), {'id', 'status', 'attribution', 'license_url',
                                       'rows', 'industries', 'report_date', 'period_end'})
        output = self.root/'industry.json'
        import_industry(['--dataset', '20756', '--manifest', str(path), '--output', str(output)])
        payload = json.loads(output.read_bytes())
        self.assertEqual([d['industry'] for d in payload['documents']], ['服務,合成'] * 2)
        self.assertEqual(payload['financial_metrics'], [])

    def test_industry_quarters_do_not_share_periods_or_set_the_trade_date(self):
        row = ['1090715', '109', '2', '3000', '丙公司', '分類', *INDUSTRY_ROW[6:]]
        self.reply_batch({
            't187ap14_L.csv': self.responder(industry_csv(INDUSTRY_ROW)),
            't187ap14_O.csv': self.responder(industry_csv(row, [*row[:3], '4000', '丁公司', '其他', *row[6:]])),
            'BWIBBU_d': self.responder(LISTED + ROW),
        })
        self.assertEqual(self.crawl('20756', '20757', '11764', '--trade-date', '2020-01-02'), 0)
        path, = self.root.glob('*/20757/manifest.json')
        receipt, body = read_receipt(path, 20757)
        verified_capture('tpex-industry-20757', 20757, receipt, body)
        listed, otc, valuation = json.loads((path.parents[1]/'report.json').read_bytes())
        self.assertEqual((listed['period_end'], otc['period_end']), ('2020-09-30', '2020-06-30'))
        self.assertEqual((otc['industries'], otc['report_date']), (2, '2020-07-15'))
        self.assertNotIn('trade_date', otc)
        self.assertEqual(valuation['trade_date'], '2020-01-02')

    def test_industry_rejection_preserves_only_the_valid_market(self):
        row = INDUSTRY_ROW
        other = SECOND_INDUSTRY_ROW
        for body in (industry_csv(), industry_csv(row).replace('季別', '月份'),
                     industry_csv(row[:-1]), industry_csv(row, row), industry_csv([*row[:5], '', *row[6:]]),
                     industry_csv(row, ['1091015', *other[1:]]),
                     industry_csv(row, [*other[:2], '2', *other[3:]]),
                     industry_csv(['1090901', *row[1:]]), industry_csv(['8991015', *row[1:]])):
            with self.subTest(body=body):
                self.reply_batch({
                    't187ap14_L.csv': self.responder(body),
                    't187ap14_O.csv': self.responder(industry_csv(other)),
                })
                previous = set(self.root.glob('*/report.json'))
                self.assertEqual(self.crawl('20756', '20757'), 2)
                path, = set(self.root.glob('*/report.json')) - previous
                failed, saved = json.loads(path.read_bytes())
                self.assertEqual(failed, dict(id=20756, status='failed', reason='invalid_csv'))
                self.assertEqual(saved['status'], 'saved')
                self.assertTrue((path.parent/'20757/manifest.json').is_file())
                self.assertFalse((path.parent/'20756/manifest.json').exists())
                self.assertFalse((path.parent/'20756/20756.response').exists())
