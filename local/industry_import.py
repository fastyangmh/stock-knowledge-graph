"""Import company classifications from one archived MOPS quarterly EPS table."""
import argparse
import base64
import hashlib
import re
from pathlib import Path
from zoneinfo import ZoneInfo

from .dates import timestamp
from .industry_evidence import BASIS, MARKETS, SOURCE_IDS, VERSION
from .official_adapter import report_date
from .offline_receipt import csv_records, normalized_destination, read_receipt, verified_capture, write_normalized
from .quarterly_observations import period_end

FIELDS = ('出表日期 年度 季別 公司代號 公司名稱 產業別 基本每股盈餘(元) 普通股每股面額 '
          '營業收入 營業利益 營業外收入及支出 稅後淨利').split()


def classifications(rows, dataset, received_date):
    seen = set()
    dates = set()
    for index, row in enumerate(rows, 2):
        try:
            if len(row) != len(FIELDS):
                raise ValueError('unexpected CSV width')
            report, year, quarter, ticker, name, industry = (value.strip() for value in row[:6])
            if not re.fullmatch('[0-9]{7}', report):
                raise ValueError('expected ROC report date')
            end, issued = period_end(year, quarter), report_date(report)
            dates.add((end, issued))
            if len(dates) != 1 or not end <= issued <= received_date:
                raise ValueError('inconsistent period, report date or receipt')
            if (not re.fullmatch('[0-9]{4}', ticker) or ticker in seen
                    or any(v.upper() in {'', '-', '--', 'N/A'} or '\x00' in v for v in (name, industry))):
                raise ValueError('invalid or duplicate company classification')
        except ValueError as exc:
            raise ValueError(f'{dataset} row {index}: {exc}') from exc
        seen.add(ticker)
        yield index, issued.isoformat(), end.isoformat(), ticker, name, industry
    if not seen:
        raise ValueError('empty industry table')


def project(manifest, body, dataset):
    market = MARKETS[dataset]
    source_id = SOURCE_IDS[dataset]
    source, receipt = verified_capture(source_id, dataset, manifest, body)
    received = timestamp(receipt['received_at'])
    observed = received.isoformat()
    origin = dict(source_id=source_id, source_url=source['dataset_url'],
                  attribution=source['attribution'], license_url=source['license_url'])
    stocks, documents = [], []
    rows = csv_records(body, dataset)
    if next(rows, None) != FIELDS:
        raise ValueError(f'unsupported {dataset} industry header')
    received_date = received.astimezone(ZoneInfo('Asia/Taipei')).date()
    for index, report, end, ticker, name, industry in classifications(rows, dataset, received_date):
        sid = 'TW:' + ticker
        did = f'{source_id}:{ticker}:{end}'
        location = dict(raw_sha256=receipt['sha256'], row_number=index, **origin)
        stocks.append(dict(stock_id=sid, name=name, ticker=ticker, market='TW', source_column='公司代號', **location))
        documents.append(dict(
            document_id=did, external_id=did, doc_type='industry_report', stock_ids=[sid],
            title=f'{name} {end} 產業別', content=f'{market.upper()}，{end} 季表，公司代號 {ticker}，來源列示產業別為「{industry}」。',
            published_at=observed, available_at=observed, period_end=end, source_report_date=report,
            availability_basis='observed_at_retrieval_not_original_publication',
            relation_basis=BASIS, industry=industry, source_column='產業別', **location))
    provenance = dict(source_id=source_id, provider=source['provider'], url=source['dataset_url'],
                      license_type='OGDL-1.0', license_url=source['license_url'], attribution=source['attribution'],
                      usage=source['usage'], market=market.upper())
    snapshot = dict(dataset_id=source_id, sha256=receipt['sha256'], bytes=receipt['bytes'],
                    retrieved_at=observed, resource_url=source['resource_url'])
    metadata = dict(adapter_version=VERSION, observed_at=observed, raw_row_count=len(stocks),
                    acquisition_sha256=hashlib.sha256(manifest).hexdigest(), source_snapshots=[snapshot])
    return dict(metadata=metadata, sources=[provenance], stocks=stocks, documents=documents,
                financial_metrics=[], chip_metrics=[], acquisition_b64=base64.b64encode(manifest).decode('ascii'),
                source_csv_b64=base64.b64encode(body).decode('ascii'))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--dataset', type=int, choices=MARKETS, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    output = normalized_destination(args.output, args.manifest)
    payload = project(*read_receipt(args.manifest, args.dataset), args.dataset)
    write_normalized(output, payload)
    print('Private industry import:', len(payload['documents']), 'classifications')


if __name__ == '__main__':
    main()
