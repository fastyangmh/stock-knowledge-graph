"""Offline, opt-in export. Read only verified official snapshots. Write a private preview."""
import argparse
import csv
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from . import announcement_import, crawl_financial, daily_analysis
from .dates import analysis_cutoff
from .announcement_evidence import MARKETS
from .market_prices import FEEDS, FIELDS, quote_records, open_close
from .network_schema import INCOME, REVISION, public_title
from .official_adapter import csv_rows, dataset_profile, number, month_end
from .offline_receipt import read_receipt, verified_entry, read_private, MAX_RESPONSE, MAX_RECEIPT
from .public_network import build_network
from .safety import guarded_private_path
from .research_history import validate_payload, strict_json_value
from .validate_release import validate_data_dir

TAIPEI = ZoneInfo('Asia/Taipei')


class DatasetError(ValueError):
    def __init__(self, dataset, cause, *, checking=None):
        super().__init__(str(cause))
        self.dataset = dataset
        self.checking = checking


@contextmanager
def reading(dataset):
    """Let the refresh log identify a failed input without recording row contents."""
    try:
        yield
    except (OSError, ValueError, TypeError, KeyError, csv.Error) as error:
        raise DatasetError(dataset, error) from error


def price_receipt(folder, feed):
    dataset = int(feed['dataset_id'])
    manifest, body = read_receipt(folder/'manifest.json', dataset)
    receipt = verified_entry(feed, dataset, manifest, body,
                             alternate_urls=(crawl_financial.RESOURCES[dataset].url,))
    return manifest, body, receipt


def read_prices(folders, as_of, *, quote_names=None, expected=None):
    day = expected
    changes = {}
    names = {}
    for market, feed in FEEDS.items():
        dataset = int(feed['dataset_id'])
        with reading(dataset):
            _, body, receipt = price_receipt(folders[market], feed)
            if analysis_cutoff(receipt['received_at']).astimezone(TAIPEI).date() > as_of:
                raise ValueError('later receipt cannot enter earlier network')
            day, prices, _ = quote_records(body, market, receipt['received_at'], day)
            if quote_names is not None:
                # Price normalization omits TWSE rows with no trade values, even when named.
                columns = dict(zip(FIELDS, feed['columns'], strict=True))
                for row in csv_rows(body, strict=True):
                    names[market, row[columns['symbol']]] = row[columns['name']]
            before = len(changes)
            for row in prices['records']:
                pair = open_close(row)
                if pair is None:
                    continue
                code = row['symbol']
                if code in changes:
                    raise ValueError('ambiguous cross-market ticker')
                first, last = pair
                changes[code] = float((last - first) / first)
            if expected is not None and len(changes) == before:
                raise ValueError('no comparable prices in this market')
    if quote_names is not None:
        quote_names.update(names)
    return day, changes


def batch_file(root, dataset):
    folder, = root.glob(f'capture-*/{dataset}')
    return folder


def captured(root, dataset, day):
    return checked_folder(batch_file(root, dataset), dataset, day)


def checked_folder(folder, dataset, day):
    manifest, body = read_receipt(folder / 'manifest.json', dataset)
    receipt = verified_entry(crawl_financial.reviewed_source(dataset), dataset, manifest, body)
    received = analysis_cutoff(receipt['received_at'])
    if received.astimezone(TAIPEI).date() != day:
        raise ValueError('inconsistent network acquisition dates')
    return manifest, body, received


COMPANY_FEEDS = {
    'twse_companies': (18419, 't187ap03_L'),
    'twse_monthly_revenue': (18420, 't187ap05_L'),
    'tpex_companies': (25036, 't187ap03_O'),
    'tpex_monthly_revenue': (56510, 't187ap05_O'),
}


def company_feed(name):
    from .quarterly_sources import read_dataset

    source = read_dataset(name)
    catalog, resource = COMPANY_FEEDS[name]
    if (source['dataset_url'] != f'https://data.gov.tw/dataset/{catalog}'
            or source['resource_url'] != f'https://mopsfin.twse.com.tw/opendata/{resource}.csv'
            or source['kind'] != name.split('_', 1)[1]
            or source['license_reviewed'] is not True or source['redistribution_reviewed'] is not True):
        raise ValueError('unreviewed company feed')
    return source


def official_rows(root, market, kind, day):
    name = market + '_' + kind
    folder = root / market
    with reading(name):
        source = company_feed(name)
        manifest = json.loads(read_private(folder / 'retrieval_manifest.json', MAX_RESPONSE))
        item, = [x for x in manifest['datasets'] if x['dataset_id'] == name]
        digest = item['sha256']
        if not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('invalid digest')
        body = read_private(folder / name / (digest + '.csv'), MAX_RESPONSE)
        if (item['resource_url'] != source['resource_url'] or item['response_url'] != source['resource_url']
                or item['http_status'] != 200 or item['body_truncated'] or item['bytes'] != len(body)
                or hashlib.sha256(body).hexdigest() != digest
                or analysis_cutoff(item['retrieved_at']).astimezone(TAIPEI).date() != day):
            raise ValueError('unverified company or revenue snapshot')
        rows = csv_rows(body, strict=True)
        if dataset_profile(source, rows, item['retrieved_at']) != item['profile']:
            raise ValueError('inconsistent official profile')
        by_code = {row['公司代號']: row for row in rows}
        if len(rows) != len(by_code):
            raise ValueError('duplicate company')
        return by_code


def public_short_name(issuer_name, statement_name, full_name, quote_name):
    def present(name):
        return name and name.strip().upper() not in {'', '-', '--', 'N/A'} and '\x00' not in name

    if present(issuer_name):
        return issuer_name
    if (present(statement_name) and statement_name == quote_name
            and statement_name != full_name and '有限公司' not in statement_name):
        return statement_name
    return '簡稱待確認'


def company_rows(root, market, classification, day, quote_names):
    with reading(classification):
        manifest, body, _ = captured(root, classification, day)
        quarter = crawl_financial.industry_summary(classification, manifest, body)['period_end']
    issuers = official_rows(root, market, 'companies', day)
    revenue = official_rows(root, market, 'monthly_revenue', day)
    with reading(market + "_monthly_revenue"):
        month, = {month_end(r['資料年月']) for r in revenue.values()}
    earnings = {}
    for dataset in INCOME[market]:
        with reading(dataset):
            _, statement, received = captured(root, dataset, day)
            rows = csv_rows(statement, strict=True)
            info = crawl_financial.statement_summary(dataset, rows, received)
            if info['period_end'] != quarter:
                raise ValueError('mismatched statement quarter')
            for row in rows:
                code = row['公司代號']
                if not code:
                    continue
                if code in earnings:
                    raise ValueError('ambiguous income statement')
                field = '基本每股盈餘' if dataset == 92000 else '基本每股盈餘（元）'
                earnings[code] = dataset, number(row[field]), row['公司名稱']

    companies = {}
    for row in csv_rows(body, strict=True):
        code = row['公司代號']
        source, eps, statement_name = earnings.get(code, (None, None, None))
        name = public_short_name(issuer_name=issuers.get(code, {}).get('公司簡稱'),
                                 statement_name=statement_name, full_name=row['公司名稱'],
                                 quote_name=quote_names.get((market, code)))
        with reading(market + "_monthly_revenue"):
            yoy = number(revenue[code]['營業收入-去年同月增減(%)']) if code in revenue else None
        companies[code] = dict(name=name, market=market, sector=row['產業別'], eps=eps, source=source, yoy=yoy)
    return quarter, month, companies


def saved_entry(capture, dataset, trade=None):
    body = read_private(capture/'report.json', MAX_RECEIPT)
    items = strict_json_value(body, max_bytes=MAX_RECEIPT)
    if not isinstance(items, list) or not all(isinstance(r, dict) for r in items):
        raise ValueError('invalid batch report')
    entry, = [r for r in items if r.get('id') == dataset]
    if entry.get('status') != 'saved':
        raise ValueError('incomplete batch')
    if trade is not None and entry.get('trade_date') != trade.isoformat():
        raise ValueError('inconsistent price batch date')
    return entry


def announcement_batch(folder, dataset, *, require_report):
    manifest, body = read_receipt(folder / 'manifest.json', dataset)
    verified_entry(crawl_financial.reviewed_source(dataset), dataset, manifest, body)
    payload = announcement_import.project(manifest, body, dataset, record=None)
    validate_payload(payload)
    counts = crawl_financial.announcement_counts(payload)
    if require_report:
        entry = saved_entry(folder.parent, dataset)
        if any(type(entry.get(k)) is not type(v) or entry[k] != v for k, v in counts.items()):
            raise ValueError('inconsistent announcement report')
    received = analysis_cutoff(payload['metadata']['observed_at']).astimezone(TAIPEI)
    return received.date(), payload


def announcement_documents(root, day, companies, history, *, require_report):
    if len(history) > 9:
        raise ValueError('too many announcement captures')
    batches = {}
    for capture in [*history, None]:
        pair = {}
        captured_on = None
        for dataset in MARKETS:
            with reading(dataset):
                folder = batch_file(root, dataset) if capture is None else capture / str(dataset)
                date, pair[dataset] = announcement_batch(folder, dataset, require_report=require_report)
                if captured_on is not None and captured_on != date:
                    raise ValueError('announcement market dates differ')
                if capture is None and date != day:
                    raise ValueError('inconsistent network acquisition dates')
                if capture is not None and (date >= day or date in batches):
                    raise ValueError('expected distinct earlier announcement captures')
                captured_on = date
        batches[captured_on] = pair

    return merged_headlines(batches, companies, include_dates=bool(history))


def merged_headlines(batches, companies, *, include_dates):
    seen = {}
    documents = []
    for date, pair in sorted(batches.items()):
        for dataset, payload in pair.items():
            market = MARKETS[dataset]
            records = {row['document_id']: row for row in payload['metadata']['records']}
            for doc in payload['documents']:
                key = doc['document_id']
                record = records[key]
                if key in seen:
                    if seen[key] != record['posting_sha256']:
                        raise DatasetError(dataset, 'conflicting announcement history', checking=date)
                    continue
                seen[key] = record['posting_sha256']
                code = doc['stock_ids'][0].removeprefix('TW:')
                title = public_title(doc['title'])
                if title and code in companies and companies[code]['market'] == market:
                    entry = dict(code=code, title=title, row=record['csv_records'][0], at=doc['published_at'])
                    if include_dates:
                        entry['captured_on'] = date.isoformat()
                    documents.append(entry)
    return documents


def encode_titles(titles):
    from .model_check import prepare_model, REVISION as pinned
    from sentence_transformers import SentenceTransformer

    if pinned != REVISION:
        raise ValueError('unexpected encoder revision')
    path, _ = prepare_model(Path('local/private/model-cache'), offline=True)
    encoder = SentenceTransformer(str(path), device='cpu', local_files_only=True, trust_remote_code=False)
    if any(len(ids) > encoder.max_seq_length for ids in encoder.tokenizer(titles, truncation=False)['input_ids']):
        raise ValueError('title exceeds model context')
    return encoder.encode(titles, show_progress_bar=False)


def price_history(history, current, day):
    samples = {}
    quote_names = {}
    latest = current / '11549', current / '11371'
    for listed, otc in history + [latest]:
        folders = {'twse': listed, 'tpex': otc}
        trade, values = read_prices(folders, day, quote_names=quote_names if (listed, otc) == latest else None)
        if samples and trade <= max(samples):
            raise ValueError('price snapshots must be chronological')
        samples[trade] = values
    return samples, quote_names


def export(root, history, output, *, price_capture=None, announcement_history=(), require_report=False):
    root = guarded_private_path(root)
    with reading(18415):
        first = batch_file(root, 18415)
        receipt, = json.loads(read_receipt(first / 'manifest.json', 18415)[0])
        day = analysis_cutoff(receipt['received_at']).astimezone(TAIPEI).date()
    if price_capture is None:
        current, = {batch_file(root, n).parent for n in (11549, 11371)}
    else:
        current = guarded_private_path(price_capture)
    for dataset in (11549, 11371):
        with reading(dataset):
            checked_folder(current / str(dataset), dataset, day)
    samples, quote_names = price_history(history, current, day)
    companies, periods = {}, set()
    for market, sector in [('twse', 20756), ('tpex', 20757)]:
        quarter, month, rows = company_rows(root, market, sector, day, quote_names)
        periods.add((quarter, month))
        if companies.keys() & rows.keys():
            raise ValueError('duplicate cross-market company')
        companies.update(rows)
    docs = announcement_documents(root, day, companies, announcement_history,
                                  require_report=require_report or bool(announcement_history))
    (quarter, month), = periods
    net = build_network(companies, docs, samples, day.isoformat(), quarter, month, encode_titles)
    trade = max(samples)
    daily_analysis.main(['--captures', str(current), '--trade-date', trade, '--output', str(output)])
    path = guarded_private_path(output) / 'manifest.json'
    manifest = json.loads(path.read_bytes())
    manifest['network'] = net
    path.write_text(json.dumps(manifest, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n',
                    encoding='utf-8')
    validate_data_dir(output)
    print(day, trade, len(companies), 'companies,', len(docs), 'titles,', path.stat().st_size, 'bytes')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--history', action='append', nargs=2, type=Path, required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    export(args.root, args.history, args.output)


if __name__ == '__main__':
    main()
