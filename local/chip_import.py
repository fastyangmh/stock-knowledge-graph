"""Project a verified single-day TPEx CSV without changing receipt bytes."""
import argparse
import base64
from dataclasses import dataclass
from datetime import date
from typing import Callable
import hashlib
import re
from pathlib import Path
from zoneinfo import ZoneInfo

from .dates import iso_date, timestamp
from .official_adapter import report_date
from .offline_receipt import csv_records, normalized_destination, read_receipt, verified_capture, write_normalized


@dataclass(frozen=True)
class DailyReport:
    catalog_id: int
    label: str
    version: str
    columns: list[str]
    metrics: dict[str, str]
    units: dict[str, str]
    row_values: Callable
    document: Callable

    @property
    def prefix(self):
        return f'tpex_{self.label}_'

    @property
    def source_id(self):
        return self.prefix + str(self.catalog_id)


@dataclass(frozen=True)
class DailyRow:
    index: int
    raw: list[str]
    day: date
    symbol: str
    name: str
    values: dict


def security_rows(catalog_id, columns, body, target=None):
    """Validate the shared date and security columns of daily TPEx reports."""
    reader = csv_records(body, catalog_id)
    if next(reader, None) != columns:
        raise ValueError(f'unsupported {catalog_id} CSV header')
    seen = set()
    for index, row in enumerate(reader, 2):
        try:
            day = report_date(row[0].strip()) if row else None
        except ValueError as exc:
            raise ValueError(f'{catalog_id} row {index}: invalid trading date') from exc
        if target is None:
            target = day
        if len(row) != len(columns) or day != target:
            raise ValueError(f'{catalog_id} row {index}: row width or trading date mismatch')
        symbol, name = row[1].strip(), row[2].strip()
        if not re.fullmatch(r'[0-9A-Za-z]{4,12}', symbol) or not name or symbol in seen:
            raise ValueError(f'{catalog_id} row {index}: invalid or duplicate security')
        seen.add(symbol)
        yield index, row, day, symbol, name
    if not seen:
        raise ValueError(f'{catalog_id} empty report')


def daily_rows(report, body, target=None):
    """Validate the entire report, including securities outside the selection."""
    for index, row, day, symbol, name in security_rows(report.catalog_id, report.columns, body, target):
        values = report.row_values(row, index)
        yield DailyRow(index, row, day, symbol, name, values)


def project(report, manifest, body, trade_date, selection):
    catalog_id = report.catalog_id
    source_id = report.source_id
    source, receipt = verified_capture(source_id, catalog_id, manifest, body)
    target = iso_date(trade_date)
    observed = timestamp(receipt['received_at']).isoformat()
    if target > timestamp(observed).astimezone(ZoneInfo('Asia/Taipei')).date():
        raise ValueError(f'{catalog_id} trading date follows receipt')
    origin = dict(source_id=source_id, source_url=source['dataset_url'],
                  attribution=source['attribution'], license_url=source['license_url'])
    stocks, docs, metrics = [], [], []
    count = 0
    for item in daily_rows(report, body, target):
        count += 1
        symbol, name = item.symbol, item.name
        sid = 'TW:'+symbol
        if sid not in selection:
            continue
        stocks.append(dict(stock_id=sid, market='TW', ticker=symbol, name=name, provider=source['provider'],
                           raw_sha256=receipt['sha256'], row_number=item.index, source_column='代號', **origin))
        document_id = f'{source_id}:{symbol}:{trade_date}'
        title, content = report.document(name, trade_date, item.raw)
        docs.append(dict(document_id=document_id, external_id=document_id, doc_type='chip_report',
                         title=title, content=content,
                         stock_ids=[sid], published_at=observed, available_at=observed,
                         availability_basis='observed_at_retrieval_not_original_publication', **origin))
        for key, value in item.values.items():
            metrics.append(dict(stock_id=sid, source_id=source_id, metric=report.prefix+key,
                                trade_date=trade_date, value=value, unit=report.units[key], available_at=observed,
                                raw_sha256=receipt['sha256'], row_number=item.index, source_column=report.metrics[key]))
    if {s['stock_id'] for s in stocks} != selection:
        raise ValueError(f'{catalog_id} incomplete coverage for selected stocks')
    provenance = dict(source_id=source_id, provider=source['provider'], url=source['dataset_url'],
                      license_type='OGDL-1.0', license_url=source['license_url'], attribution=source['attribution'],
                      usage=source['usage'], market='TPEX', independent_reference_status='needs-info')
    snapshot = dict(dataset_id=source_id, sha256=receipt['sha256'], bytes=receipt['bytes'],
                    retrieved_at=observed, resource_url=source['resource_url'])
    metadata = dict(adapter_version=report.version, acquisition_sha256=hashlib.sha256(manifest).hexdigest(),
                    observed_at=observed, trade_date=trade_date, raw_row_count=count, source_snapshots=[snapshot])
    return dict(acquisition_b64=base64.b64encode(manifest).decode('ascii'),
                source_csv_b64=base64.b64encode(body).decode('ascii'), stocks=stocks, sources=[provenance],
                documents=docs, financial_metrics=[], chip_metrics=metrics, metadata=metadata)


def capture_parser(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--trade-date', required=True)
    parser.add_argument('--symbols', required=True, nargs='+')
    parser.add_argument('--output', required=True, type=Path)
    return parser


def import_capture(report, args):
    from .research_history import validate_symbols
    output = normalized_destination(args.output, args.manifest)
    selected = validate_symbols(args.symbols)
    payload = project(report, *read_receipt(args.manifest, report.catalog_id), args.trade_date, selected)
    write_normalized(output, payload)
    print('Private', report.label, 'import:', len(payload['stocks']), 'stocks,', len(payload['chip_metrics']), 'observations')
