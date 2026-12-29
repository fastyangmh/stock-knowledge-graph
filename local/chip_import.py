"""Project a verified single-day CSV without changing receipt bytes."""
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
    row_values: Callable | None
    document: Callable
    market: str = "TPEX"
    code_column: str = "代號"

    @property
    def prefix(self):
        return f'{self.market.lower()}_{self.label}_'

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


def listed_rows(report, body, target, selected, references, observed):
    from .listed_margin import rows
    from .listed_margin_date import validate_scope, verify_reference
    validate_scope(references, selected)
    entries = []
    reviewed = observed
    count = 0
    for index, (row, numbers, _, _) in enumerate(rows(body), 2):
        count += 1
        symbol = row[0].strip()
        values = {key: numbers[col] for key, col in report.metrics.items() if numbers[col] is not None}
        if any(value > 2**53 - 1 for value in values.values()):
            raise ValueError('invalid 11680 exact quantity')
        if symbol in references:
            checked = verify_reference(symbol, row[-1], numbers, target, references[symbol])
            reviewed = max(reviewed, checked)
            entries.append(DailyRow(index, row, target, symbol, row[1].strip(), values))
    return entries, reviewed, count


def project(report, manifest, body, trade_date, selection, *, references=None):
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
    evidence_fields = {}
    review_metadata = {}
    if catalog_id == 11680:
        entries, reviewed, total = listed_rows(report, body, target, selection, references, timestamp(observed))
        evidence_fields['date_references'] = references
        review_metadata['reviewed_at'] = reviewed.isoformat()
    else:
        if references is not None:
            raise ValueError('unexpected reference data')
        entries = daily_rows(report, body, target)
        total = None
    count = 0
    for count, item in enumerate(entries, 1):
        symbol, name = item.symbol, item.name
        sid = 'TW:'+symbol
        if sid not in selection:
            continue
        stocks.append(dict(stock_id=sid, market='TW', ticker=symbol, name=name, provider=source['provider'],
                           raw_sha256=receipt['sha256'], row_number=item.index, source_column=report.code_column, **origin))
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
                      usage=source['usage'], market=report.market, independent_reference_status='needs-info')
    snapshot = dict(dataset_id=source_id, sha256=receipt['sha256'], bytes=receipt['bytes'],
                    retrieved_at=observed, resource_url=source['resource_url'])
    metadata = dict(adapter_version=report.version, acquisition_sha256=hashlib.sha256(manifest).hexdigest(),
                    observed_at=observed, trade_date=trade_date, raw_row_count=total if total is not None else count,
                    source_snapshots=[snapshot],
                    **review_metadata)
    return dict(**evidence_fields,
                acquisition_b64=base64.b64encode(manifest).decode('ascii'),
                source_csv_b64=base64.b64encode(body).decode('ascii'), stocks=stocks, sources=[provenance],
                documents=docs, financial_metrics=[], chip_metrics=metrics, metadata=metadata)


def capture_parser(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--trade-date', required=True)
    parser.add_argument('--symbols', required=True, nargs='+')
    parser.add_argument('--output', required=True, type=Path)
    return parser


def import_capture(report, args, *, history_report=None):
    from .listed_margin_date import read_references
    from .research_history import validate_symbols
    output = normalized_destination(args.output, args.manifest)
    selected = validate_symbols(args.symbols)
    references = None
    if history_report is not None:
        normalized_destination(output, history_report)
        references = read_references(history_report, selected)
    payload = project(report, *read_receipt(args.manifest, report.catalog_id), args.trade_date, selected,
                      references=references)
    write_normalized(output, payload)
    print('Private', report.label, 'import:', len(payload['stocks']), 'stocks,', len(payload['chip_metrics']), 'observations')
