"""Manually capture reviewed financial datasets for private offline use."""
import argparse
import csv
import hashlib
import re
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener
from zoneinfo import ZoneInfo

from . import (announcement_import, block_trades, chip_import, dealer_summary, industry_import, institutional_import,
               listed_margin, listed_sessions, margin_import, market_activity, market_prices, news_index,
               tpex_action_evidence, tpex_rankings, tpex_short_sales)
from .collect_official import NoRedirect, atomic_bytes
from .dates import iso_date
from .http_evidence import capture_response
from .official_adapter import csv_rows, number, report_date
from .offline_receipt import MAX_RESPONSE, response_name, verified_capture
from .quarterly_import import statement_rows
from .quarterly_observations import period_end
from .quarterly_sources import SOURCES, read_dataset
from .research_history import canonical, validate_payload
from .safety import guarded_private_path

VALUATIONS = {
    11764: ('日期 證券代號 證券名稱 收盤價 殖利率(%) 股利年度 本益比 股價淨值比 財報年/季'.split(),
            ('收盤價', '殖利率(%)', '本益比', '股價淨值比')),
    11373: ('資料日期 股票代號 名稱 本益比 每股股利 殖利率 股價淨值比'.split(),
            ('本益比', '每股股利', '殖利率', '股價淨值比')),
}
CHIP = {r.catalog_id: r for r in (institutional_import.REPORT, margin_import.REPORT)}
DAILY_SUMMARIES = {
    11756: block_trades.twse_summary,
    17265: block_trades.tpex_summary,
    11370: market_activity.tpex_summary,
    11672: market_activity.twse_summary,
    11632: tpex_short_sales.balance_summary,
    11857: dealer_summary.summary,
    17249: tpex_short_sales.trade_summary,
    20212: tpex_rankings.usage_summary,
    20213: tpex_rankings.gain_summary,
}
SECTORS = dict(general='ci', insurance='ins', financial='basi', securities_futures='bd',
               financial_holding='fh', mixed_industry='mim')


def statement_url(spec):
    form = {'income': '06', 'balance': '07'}[spec.statement]
    market = {'TWSE': 'L', 'TPEx': 'O'}[spec.market]
    return f'https://mopsfin.twse.com.tw/opendata/t187ap{form}_{market}_{SECTORS[spec.sector]}.csv'


class RejectedCapture(ValueError):
    """A diagnostic safe for the run report, without server-supplied text."""


@dataclass(frozen=True)
class UndatedReport:
    prefix: str
    summarize: Callable

    def __call__(self, body, headers, received):
        try:
            disposition, = headers.get_all('Content-Disposition', [])
            pattern = rf'attachment; filename="({self.prefix}_ALL_([0-9]{{8}})[.]csv)"'
            match = re.fullmatch(pattern, disposition or '')
            if not match:
                raise ValueError('missing production date')
            produced = report_date(match[2])
            if produced > received.astimezone(ZoneInfo('Asia/Taipei')).date():
                raise ValueError('future production date')
        except ValueError as exc:
            raise RejectedCapture('invalid_filename') from exc
        return dict(filename=match[1], production_date=produced.isoformat(), **self.summarize(body))


@dataclass(frozen=True)
class Resource:
    source_id: str
    url: str
    reviewed_at: str = '2026-12-16'
    undated_report: UndatedReport | None = None
    format: str = 'csv'
    max_bytes: int = MAX_RESPONSE


QUOTE_FEEDS = {11549: 'twse', 11371: 'tpex'}
RESOURCES = {
    11549: Resource('twse_daily_11549', 'https://www.twse.com.tw/exchangeReport/STOCK_DAY_ALL?response=open_data',
                    reviewed_at='2026-12-18'),
    11371: Resource('tpex_daily_11371', 'https://www.tpex.org.tw/web/stock/aftertrading/otc_quotes_no1430/'
                    'stk_wn1430_result.php?l=zh-tw&se=EW&o=data', reviewed_at='2026-12-18'),
    6040: Resource(news_index.NEWS[6040], 'https://www.fsc.gov.tw/RSS/Messages?serno=201202290009&language=chinese',
                   reviewed_at='2026-12-17', format='xml'),
    11546: Resource(news_index.NEWS[11546], 'https://www.twse.com.tw/news/newsList?response=open_data',
                    reviewed_at='2026-12-17'),
    **{n: Resource(f'mops_{n}', statement_url(spec)) for n, spec in SOURCES.items()},
    20756: Resource('twse-industry-20756', 'https://mopsfin.twse.com.tw/opendata/t187ap14_L.csv', reviewed_at='2026-12-17'),
    20757: Resource('tpex-industry-20757', 'https://mopsfin.twse.com.tw/opendata/t187ap14_O.csv', reviewed_at='2026-12-17'),
    18415: Resource('twse-mops-18415', 'https://mopsfin.twse.com.tw/opendata/t187ap04_L.csv', reviewed_at='2026-12-17'),
    18418: Resource('tpex-mops-18418', 'https://mopsfin.twse.com.tw/opendata/t187ap04_O.csv', reviewed_at='2026-12-17'),
    11676: Resource('twse_odd_11676', 'https://www.twse.com.tw/exchangeReport/TWT53U?response=open_data',
                    reviewed_at='2026-12-23',
                    undated_report=UndatedReport('TWT53U', partial(listed_sessions.summary, 11676))),
    11678: Resource('twse_fixed_11678', 'https://www.twse.com.tw/exchangeReport/BFT41U?response=open_data',
                    reviewed_at='2026-12-23',
                    undated_report=UndatedReport('BFT41U', partial(listed_sessions.summary, 11678))),
    11680: Resource('twse_margin_11680',
                    'https://www.twse.com.tw/exchangeReport/MI_MARGN?response=open_data&selectType=ALL',
                    reviewed_at='2026-12-17', undated_report=UndatedReport('MI_MARGN', listed_margin.summary)),
    11857: Resource('tpex_dealer_11857', 'https://www.tpex.org.tw/web/stock/3insti/dealer_trading/'
                    'dealtr_hedge_result.php?l=zh-tw&t=D&type=buy&o=data', reviewed_at='2026-12-17'),
    11856: Resource(CHIP[11856].source_id, 'https://www.tpex.org.tw/web/stock/3insti/DAILY_TradE/'
                    '3itrade_hedge_result.php?l=zh-tw&se=EW&t=D&o=data'),
    11756: Resource('twse_block_11756',
                    'https://www.twse.com.tw/block/BFIAUU_d?response=open_data',
                    reviewed_at='2026-12-18'),
    17265: Resource('tpex_block_17265',
                    'https://www.tpex.org.tw/web/stock/block_trade/daily_trade_sum/odd_result.php?l=zh-tw&o=data',
                    reviewed_at='2026-12-18'),
    11672: Resource('twse_activity_11672',
                    'https://www.twse.com.tw/exchangeReport/FMTQIK?response=open_data',
                    reviewed_at='2026-12-17'),
    11370: Resource('tpex_activity_11370',
                    'https://www.tpex.org.tw/web/stock/aftertrading/DAILY_CLOSE_quotes/stk_quote_result.php?l=zh-tw&o=data',
                    reviewed_at='2026-12-17'),
    11633: Resource('tpex_exright_11633', tpex_action_evidence.RESOURCE, reviewed_at='2026-12-17',
                    max_bytes=tpex_action_evidence.MAX_CSV_BYTES),
    11632: Resource('tpex_margin_sbl_11632', 'https://www.tpex.org.tw/web/stock/margin_trading/margin_sbl/'
                    'margin_sbl_result.php?l=zh-tw&o=data', reviewed_at='2026-12-17'),
    17249: Resource('tpex_short_sell_17249', 'https://www.tpex.org.tw/web/stock/aftertrading/short/'
                    'shtsell_result.php?l=zh-tw&o=data', reviewed_at='2026-12-17'),
    20212: Resource('tpex_margin_usage_20212', 'https://www.tpex.org.tw/web/stock/margin_trading/'
                    'margin_used/mgused_result.php?l=zh-tw&t=D&type=Marg&o=data', reviewed_at='2026-12-17'),
    20213: Resource('tpex_margin_gain_20213', 'https://www.tpex.org.tw/web/stock/margin_trading/'
                    'short_sell/margin_rank_result.php?l=zh-tw&t=D&type=MargGain&o=data', reviewed_at='2026-12-17'),
    11387: Resource(CHIP[11387].source_id, 'https://www.tpex.org.tw/web/stock/margin_trading/'
                    'margin_balance/margin_bal_result.php?l=zh-tw&o=data'),
    11373: Resource('tpex_valuation_11373',
                    'https://www.tpex.org.tw/web/stock/aftertrading/peratio_analysis/pera_result.php?l=zh-tw&o=data'),
    11764: Resource('twse_valuation_11764', 'https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d?response=open_data'),
}


def reviewed_source(dataset):
    resource = RESOURCES[dataset]
    # A previous batch's review must not authorize a new request.
    source = read_dataset(resource.source_id)
    if dataset in news_index.NEWS and (source.get('kind') != 'news_index'
                                      or source.get('permitted_use') != 'private_metadata_index_only'):
        raise ValueError('news index review required')
    if (source['resource_url'] != resource.url
            or source['dataset_url'] != f'https://data.gov.tw/dataset/{dataset}'
            or source.get('manual_capture_reviewed_at') != resource.reviewed_at
            or source.get('enabled') is not False or source.get('redistribution_reviewed') is not False
            or source.get('license_reviewed') is not True or source.get('format') != resource.format
            or source.get('usage') != 'offline_saved_receipt_only'
            or source.get('license_url') != 'https://data.gov.tw/license'
            or not source.get('provider') or not source.get('attribution')):
        raise ValueError('source review required')
    return source


def validate_listed_dates(row, day):
    year = row['股利年度']
    if year not in ('', '-', '--', 'N/A'):
        if not re.fullmatch(r'[0-9]{3,4}', year) or report_date(year + '0101') > day:
            raise ValueError('invalid dividend year')
    period = row['財報年/季']
    if period not in ('', '-', '--', 'N/A'):
        year, _, quarter = period.partition('Q')
        if not re.fullmatch(r'[0-9]{3,4}', year):
            raise ValueError('invalid reporting year')
        start = report_date(year + '0101')
        if period_end(str(start.year - 1911).zfill(3), quarter) > day:
            raise ValueError('future reporting period')


def valuation_summary(dataset, rows):
    columns, numeric = VALUATIONS[dataset]
    if list(rows[0]) != columns:
        raise ValueError('unexpected valuation fields')
    seen = set()
    days = set()
    for row in rows:
        day = report_date(row[columns[0]])
        days.add(day)
        code = row[columns[1]]
        if not re.fullmatch(r'[0-9A-Za-z]{4,12}', code) or not row[columns[2]] or code in seen:
            raise ValueError('invalid security')
        seen.add(code)
        if dataset == 11764:
            validate_listed_dates(row, day)
        for field in numeric:
            number(row[field])
    if len(days) != 1:
        raise RejectedCapture('mixed_trade_dates')
    day, = days
    return dict(rows=len(rows), trade_date=day.isoformat())


def statement_summary(dataset, rows, received):
    spec = SOURCES[dataset]
    seen = set()
    for _, row, reported, period in statement_rows(rows, dataset, spec, received):
        code = row['公司代號']
        if not re.fullmatch(r'[0-9]{4}', code) or not row['公司名稱'] or code in seen:
            raise ValueError('duplicate or unnamed company')
        seen.add(code)
        for field in spec.fields:
            number(row[field])
    if not seen:
        raise ValueError('no statements')
    return dict(rows=len(seen), report_date=reported.isoformat(), period_end=period.isoformat())


def chip_summary(report, body):
    count = 0
    for item in chip_import.daily_rows(report, body):
        count += 1
    return dict(rows=count, trade_date=item.day.isoformat())


def industry_summary(dataset, manifest, body):
    payload = industry_import.project(manifest, body, dataset)
    validate_payload(payload)
    documents = payload['documents']
    return dict(rows=len(documents), industries=len({doc['industry'] for doc in documents}),
                report_date=documents[0]['source_report_date'], period_end=documents[0]['period_end'])


def announcement_summary(dataset, manifest, body):
    payload = announcement_import.project(manifest, body, dataset, record=None)
    validate_payload(payload)
    return announcement_counts(payload)


def announcement_counts(payload):
    documents = payload['documents']
    dates = {doc['source_report_date'] for doc in documents}
    if len(dates) != 1:
        raise ValueError('mixed announcement report dates')
    day, = dates
    return dict(rows=payload['metadata']['raw_row_count'], announcements=len(documents), report_date=day)


def validate_csv(dataset, body, received, expected):
    if dataset in QUOTE_FEEDS:
        summary = market_prices.quote_summary(body, QUOTE_FEEDS[dataset], received.isoformat())
    elif dataset in DAILY_SUMMARIES:
        summary = DAILY_SUMMARIES[dataset](body)
    elif dataset in CHIP:
        summary = chip_summary(CHIP[dataset], body)
    else:
        rows = csv_rows(body, strict=True)
        if dataset in SOURCES:
            return statement_summary(dataset, rows, received)
        summary = valuation_summary(dataset, rows)
    day = iso_date(summary['trade_date'])
    if day > received.astimezone(ZoneInfo('Asia/Taipei')).date() or (expected and day != expected):
        raise RejectedCapture('unexpected_trade_date')
    return summary


def capture(dataset, source, folder, expected):
    url = source['resource_url']
    request = Request(url, headers={'User-Agent': 'StockKnowledgeGraph/0.2 (private research)',
                                    'Accept': 'text/xml, application/xml' if source['format'] == 'xml'
                                              else 'text/csv, application/csv'})
    started = datetime.now(timezone.utc)
    with build_opener(NoRedirect()).open(request, timeout=20) as response:
        body = capture_response(response, url, RESOURCES[dataset].max_bytes)
        headers = response.headers
    received = datetime.now(timezone.utc)
    manifest = canonical([dict(id=dataset, catalog=source['dataset_url'], url=body.metadata['response_url'],
                               started_at=started.isoformat(), received_at=received.isoformat(),
                               status=str(body.metadata['http_status']), mime=body.metadata['content_type'],
                               exit=0, error='', bytes=len(body), sha256=hashlib.sha256(body).hexdigest())])
    try:
        _, receipt = verified_capture(source['dataset_id'], dataset, manifest, body, expected_format=source['format'])
    except ValueError as exc:
        raise RejectedCapture('invalid_receipt') from exc
    try:
        undated_report = RESOURCES[dataset].undated_report
        if dataset in news_index.NEWS:
            payload = news_index.project(manifest, body, dataset)
            validate_payload(payload)
            summary = dict(rows=len(payload['articles']))
        elif dataset == 11633:
            summary = tpex_action_evidence.capture_summary(body, receipt)
        elif dataset in industry_import.MARKETS:
            summary = industry_summary(dataset, manifest, body)
        elif dataset in announcement_import.MARKETS:
            summary = announcement_summary(dataset, manifest, body)
        elif undated_report is not None:
            summary = undated_report(body, headers, received)
            summary['sha256'] = receipt['sha256']
        else:
            summary = validate_csv(dataset, body, received, expected)
    except RejectedCapture:
        raise
    except (ValueError, csv.Error) as exc:
        raise RejectedCapture(f"invalid_{source['format']}") from exc
    atomic_bytes(folder/response_name(dataset), body)
    atomic_bytes(folder/'manifest.json', manifest)
    return dict(id=dataset, status='saved', **summary,
                attribution=source['attribution'], license_url=source['license_url'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('local/private/financial-captures'))
    parser.add_argument('--datasets', action='extend', nargs='+', required=True, type=int, choices=RESOURCES)
    undated = ', '.join(str(n) for n, resource in RESOURCES.items() if resource.undated_report is not None)
    parser.add_argument('--trade-date', type=iso_date,
                        help=f'require this date on dated daily reports (incompatible with {undated})')
    args = parser.parse_args(argv)
    if len(set(args.datasets)) != len(args.datasets):
        parser.error('duplicate datasets')
    for dataset in args.datasets:
        if args.trade_date and RESOURCES[dataset].undated_report is not None:
            parser.error(f'{dataset} contains no trade date; capture it separately without --trade-date')
    try:
        root = guarded_private_path(args.root)
        sources = {n: reviewed_source(n) for n in args.datasets}
    except (KeyError, ValueError):
        parser.error('invalid private destination or unreviewed source')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    run = Path(tempfile.mkdtemp(dir=root, prefix='capture-'))
    results = download(sources, run, args.trade_date)
    atomic_bytes(run/'report.json', canonical(results))
    print(run/'report.json')
    return 0 if all(r['status'] == 'saved' for r in results) else 2


def download(sources, run, expected):
    results = []
    blocked = set()
    for dataset, source in sources.items():
        host = urlsplit(source['resource_url']).hostname
        if host in blocked:
            results.append(dict(id=dataset, status='skipped', reason='host_blocked'))
            continue
        if results:
            time.sleep(1)
        try:
            result = capture(dataset, source, run/str(dataset), expected)
            if 'trade_date' in result:
                expected = iso_date(result['trade_date'])
        except HTTPError as exc:
            if exc.code in (403, 429):
                blocked.add(host)
            result = dict(id=dataset, status='failed', http_status=exc.code)
            exc.close()
        except RejectedCapture as exc:
            result = dict(id=dataset, status='failed', reason=str(exc))
        except (OSError, HTTPException, ValueError) as exc:
            result = dict(id=dataset, status='failed', reason=getattr(exc, 'error_category', type(exc).__name__))
        results.append(result)
    return results


if __name__ == '__main__':
    raise SystemExit(main())
