"""Normalize reviewed daily MOPS announcement CSVs for private research."""
import argparse
import base64
import hashlib
import re
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from .announcement_evidence import MARKETS, VERSION
from .dates import timestamp
from .official_adapter import report_date
from .offline_receipt import (MAX_RECEIPT, csv_records, normalized_destination, read_private,
                              read_receipt, verified_capture, write_normalized)
from .research_history import MAX_INPUT_BYTES, canonical, strict_json, strict_json_value, validate_payload
from .safety import guarded_private_path
from .source_revisions import activation, validate_transition

FIELDS = ['出表日期', '發言日期', '發言時間', '公司代號', '公司名稱', '主旨', '符合條款', '事實發生日', '說明']
TAIPEI = ZoneInfo('Asia/Taipei')


def parse_row(row, market, dataset, received):
    if len(row) != len(FIELDS) or any(not value.strip() or '\x00' in value for value in row):
        raise ValueError('expected nine nonempty text fields')
    report, day, clock, ticker, name, title, clause, event, body = row
    if not re.fullmatch('[0-9]{4}', ticker) or not re.fullmatch('[0-9]{1,6}', clock):
        raise ValueError('invalid company code or announcement time')
    if not all(re.fullmatch('[0-9]{7}', value) for value in (day, report, event)):
        raise ValueError('expected ROC dates')
    clock = clock.zfill(6)
    published = datetime.combine(report_date(day), time(int(clock[:2]), int(clock[2:4]), int(clock[4:])), TAIPEI)
    if published > received or not published.date() <= report_date(report) <= received.astimezone(TAIPEI).date():
        raise ValueError('publication or report date conflicts with receipt')
    doc_id = f'{market}:{dataset}:{ticker}:{day}:{clock}'
    doc = dict(document_id=doc_id, external_id=doc_id, doc_type='news', stock_ids=['TW:'+ticker],
               title=title, content=body, published_at=published.isoformat(), source_report_date=report_date(report).isoformat())
    stock = dict(stock_id='TW:'+ticker, market='TW', ticker=ticker, name=name)
    posting_sha = hashlib.sha256(canonical([day, clock, ticker, name, title, clause, event, body])).hexdigest()
    locator = dict(document_id=doc_id, posting_sha256=posting_sha, event_date=report_date(event).isoformat(), clause=clause,
                   source_report_date=doc['source_report_date'], csv_records=[])
    return stock, doc, locator


def quotation_column(doc, quote, ticker=None):
    """Check both ends of the quoted token in the unabridged original."""
    if not isinstance(quote, str) or not quote.strip():
        return None
    token = re.compile(r'(?<!\d)' + ticker + r'(?!\d)') if ticker else None
    for key, column in (('title', '主旨'), ('content', '說明')):
        text = doc[key]
        start = text.find(quote)
        match = None
        while start >= 0:
            if token is None:
                return column
            end = start + len(quote)
            if not match or match.start() < start:
                match = token.search(text, start)
            if match and match.end() <= end:
                return column
            if not match:
                break
            start = text.find(quote, start + 1)
    return None


def apply_revision(payload, revision, parent, record):
    if (not isinstance(revision, dict) or set(revision) !=
            {'action', 'evidence', 'target_document_id', 'target_snapshot_sha256'}):
        raise ValueError('invalid reviewed revision fields')
    validate_payload(parent)
    if parent['metadata'].get('adapter_version') != VERSION:
        raise ValueError('revision parent requires an announcement capture')
    if hashlib.sha256(canonical(parent)).hexdigest() != revision['target_snapshot_sha256']:
        raise ValueError('reviewed parent checksum mismatch')
    doc, = payload['documents']
    did, quote = revision['target_document_id'], revision['evidence']
    if (not quotation_column(doc, quote)
            or not isinstance(did, str) or did.rsplit(':', 2)[0] != doc['document_id'].rsplit(':', 2)[0]
            or did == doc['document_id']):
        raise ValueError('revision needs an earlier target from the same issuer and exact source quotation')
    source, = payload['sources']
    if parent['sources'] != [source]:
        raise ValueError('revision parent source differs')
    prior_notice = parent.get('source_revision')
    if prior_notice:
        if prior_notice['group'] != 'documents' or prior_notice['key'] != {'document_id': did}:
            raise ValueError('parent notice targets a different document')
        links = [s['stock_id'] for s in parent['stocks']]
        last_published = prior_notice['published_at']
    else:
        if any(d['document_id'] == doc['document_id'] for d in parent['documents']):
            raise ValueError('parent already includes notice as a standalone posting')
        targets = [d for d in parent['documents'] if d['document_id'] == did and d['source_id'] == doc['source_id']]
        if len(targets) != 1:
            raise ValueError('reviewed parent document is absent')
        links, last_published = targets[0]['stock_ids'], targets[0]['published_at']
    if doc['stock_ids'][0] not in links or timestamp(last_published) >= timestamp(doc['published_at']):
        raise ValueError('revision precedes its target or differs in issuer')
    payload['stocks'] = [s for s in parent['stocks'] if s['stock_id'] in links]
    doc['document_id'], doc['stock_ids'] = did, sorted(links)
    if revision['action'] == 'withdraw':
        payload['documents'] = []
    payload['source_revision'] = dict(schema_version='source-revision-1', group='documents',
        key=dict(document_id=did), source_id=source['source_id'], action=revision['action'],
        target_snapshot_sha256=revision['target_snapshot_sha256'], published_at=doc['published_at'],
        effective_at=doc['published_at'], evidence=quote, source_reference=source['url']+f' # csv record {record}')
    validate_payload(payload)
    validate_transition(payload['source_revision'], activation(payload), prior_notice,
                        activation(parent) if prior_notice else None)


def apply_review(payload, review, record, companies, locations, parent):
    metadata = payload['metadata']
    field = 'revision' if parent is not None else 'links'
    if (not isinstance(review, dict) or set(review) != {'raw_sha256', 'record', field}
            or type(review['record']) is not int or review['record'] != record
            or review['raw_sha256'] != metadata['source_snapshots'][0]['sha256']):
        raise ValueError('review must identify the exact receipt and selected record')
    if parent is not None:
        apply_revision(payload, review['revision'], parent, record)
        return
    doc, = payload['documents']
    links = review['links']
    if not isinstance(links, list):
        raise ValueError('expected a reviewed links array')
    for link in links:
        required = {'ticker', 'name', 'evidence'}
        if (not isinstance(link, dict) or set(link) not in (required, required | {'company_record'})
                or not all(isinstance(link[k], str) and link[k].strip() for k in required)):
            raise ValueError('expected a company link with name, ticker and quoted evidence')
        ticker, name, quote = link['ticker'], link['name'], link['evidence']
        if (not re.fullmatch('[0-9]{4}', ticker) or 'TW:'+ticker in doc['stock_ids']
                or name not in quote):
            raise ValueError('company link requires its exact name in a source quotation')
        if 'company_record' in link:
            number = link['company_record']
            if type(number) is not int or companies.get(number) != (ticker, name):
                raise ValueError('reviewed company record does not confirm ticker and name')
        column = quotation_column(doc, quote, None if 'company_record' in link else ticker)
        if not column:
            raise ValueError('company link needs the original quote and ticker or a reviewed company record')
        sid = 'TW:'+ticker
        if sid in locations and companies[locations[sid][0]] != (ticker, name):
            raise ValueError('reviewed link conflicts with issuer row')
        locations.setdefault(sid, (record, column))
        doc['stock_ids'].append('TW:'+ticker)
        payload['stocks'].append(dict(stock_id='TW:'+ticker, market='TW', ticker=ticker, name=name))
    metadata['records'][0]['reviewed_links'] = links


def project(manifest, body, dataset, record, review_body=None, parent=None):
    market = MARKETS[dataset]
    source_id = f'{market}-mops-{dataset}'
    source, receipt = verified_capture(source_id, dataset, manifest, body)
    observed = timestamp(receipt['received_at']).isoformat()
    received = timestamp(observed)
    rows = csv_records(body, dataset)
    if next(rows, None) != FIELDS:
        raise ValueError(f'unsupported {dataset} announcement header')
    stocks, documents, locators, originals = {}, {}, {}, {}
    raw_count = 0
    companies = {}
    locations = {}
    for index, row in enumerate(rows, 2):
        raw_count += 1
        try:
            stock, doc, locator = parse_row(row, market, dataset, received)
        except ValueError as exc:
            raise ValueError(f'{dataset} row {index}: {exc}') from exc
        did, sid = doc['document_id'], stock['stock_id']
        if did in originals and originals[did] != row:
            raise ValueError(f'{dataset} row {index}: conflicting same-time announcement')
        if sid in stocks and stock != stocks[sid]:
            raise ValueError(f'{dataset} row {index}: conflicting company identity')
        locations.setdefault(sid, (index, '公司代號'))
        stocks[sid] = stock
        companies[index] = (stock['ticker'], stock['name'])
        originals[did] = row
        documents[did] = dict(**doc, source_id=source_id, available_at=observed, source_url=source['dataset_url'],
                              attribution=source['attribution'], license_url=source['license_url'])
        locators.setdefault(did, locator)['csv_records'].append(index)
    if not documents:
        raise ValueError('empty announcement selection')
    if record is not None:
        if type(record) is not int or not 2 <= record <= raw_count + 1:
            raise ValueError('record outside the saved CSV')
        did, = (key for key, loc in locators.items() if record in loc['csv_records'])
        documents, locators = {did: documents[did]}, {did: locators[did]}
        sid, = documents[did]['stock_ids']
        stocks = {sid: stocks[sid]}
    provenance = dict(source_id=source_id, provider=source['provider'], url=source['resource_url'],
                      catalog=source['dataset_url'], license_type='OGDL-1.0', license_url=source['license_url'],
                      attribution=source['attribution'], usage=source['usage'])
    snapshot = dict(dataset_id=source_id, sha256=receipt['sha256'], bytes=receipt['bytes'],
                    retrieved_at=observed, resource_url=source['resource_url'])
    metadata = dict(adapter_version=VERSION, observed_at=observed,
                    acquisition_sha256=hashlib.sha256(manifest).hexdigest(), selected_record=record, source_snapshots=[snapshot],
                    raw_row_count=raw_count, records=list(locators.values()))
    payload = dict(acquisition_b64=base64.b64encode(manifest).decode('ascii'),
                   source_csv_b64=base64.b64encode(body).decode('ascii'), stocks=list(stocks.values()), sources=[provenance], documents=list(documents.values()),
                   financial_metrics=[], chip_metrics=[], metadata=metadata)
    if review_body is not None:
        if record is None:
            raise ValueError('review requires one record')
        review = strict_json_value(review_body, max_bytes=MAX_RECEIPT)
        metadata['review_sha256'] = hashlib.sha256(review_body).hexdigest()
        payload['review_b64'] = base64.b64encode(review_body).decode('ascii')
        apply_review(payload, review, record, companies, locations, parent)
        if parent is not None:
            return payload
    for stock in payload['stocks']:
        index, column = locations[stock['stock_id']]
        stock.update(source_id=source_id, source_url=source['dataset_url'], attribution=source['attribution'],
                     license_url=source['license_url'], raw_sha256=receipt['sha256'],
                     row_number=index, source_column=column)
    return payload


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--dataset', type=int, choices=MARKETS, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--record', type=int, help='logical CSV record, with header numbered 1')
    parser.add_argument('--review', type=Path, help='reviewed links or revision for one selected record')
    parser.add_argument('--parent', type=Path, help='previous normalized snapshot for a reviewed revision')
    args = parser.parse_args(argv)
    output = normalized_destination(args.output, args.manifest)
    if args.review is not None and guarded_private_path(args.review) == output:
        raise ValueError('review requires separate output')
    review = read_private(args.review, MAX_RECEIPT) if args.review is not None else None
    parent = None
    if args.parent is not None:
        if review is None or guarded_private_path(args.parent) == output:
            raise ValueError('parent requires review and new output')
        parent = strict_json(read_private(args.parent, MAX_INPUT_BYTES))
    payload = project(*read_receipt(args.manifest, args.dataset), args.dataset, args.record, review, parent)
    write_normalized(output, payload)
    print('Private announcement import:', len(payload['documents']), 'documents')


if __name__ == '__main__':
    main()
