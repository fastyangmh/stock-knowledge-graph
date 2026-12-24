"""Append-only normalized-input ledger and as-recorded replay for private research.

A snapshot's collection time is NOT its publication time. Replay uses both the
provided observation time and the actual local registration time. Imported old
files do not magically become evidence that this system knew in the past.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import sqlite3
from datetime import datetime, timezone
from typing import NamedTuple
from zoneinfo import ZoneInfo

from .quarterly_observations import CASHFLOW_VERSION, check_same_observation, missing_cells, quarterly_receipt
from .announcement_evidence import (ANNOUNCEMENT_SOURCES, AnnouncementObservations,
                                    announcement_receipt, announcement_records, document_rank, notice_identity)
from .chip_evidence import CHIP_SOURCES, chip_receipt
from .margin_import import LISTED
from .dates import iso_date, timestamp
from .financial_definitions import (COMPANY_SOURCE_BY_MARKET, COMPANY_SOURCES, MONTHLY_SOURCES,
                                    financial_definition, source_definitions)
from .industry_evidence import INDUSTRY_SOURCES, industry_receipt
from .monthly_policy import has_monthly_source, validate_monthly_versions
from .news_index import NewsIndexes, validate_news
from .source_revisions import (RevisionTarget, activation, observation_rank, observed_records,
                               record_available_at, record_key, revision_entry, validate_envelope)

FALLBACK_SOURCES = CHIP_SOURCES + ANNOUNCEMENT_SOURCES + INDUSTRY_SOURCES
MAX_INPUT_BYTES = 32 * 1024 * 1024
MAX_REPLAY_SNAPSHOTS = 5000
MAX_REPLAY_BYTES = 128 * 1024 * 1024
TABLE = """CREATE TABLE IF NOT EXISTS research_snapshots(
    sha256 TEXT PRIMARY KEY, observed_at TEXT NOT NULL, recorded_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    CHECK(length(sha256)=64)
)"""
GROUPS = ("stocks", "sources", "documents", "financial_metrics", "chip_metrics")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def canonical(value, *, max_bytes=None) -> bytes:
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
    if max_bytes is None:
        return encoder.encode(value).encode("utf-8")
    result = bytearray()
    for chunk in encoder.iterencode(value):
        encoded = chunk.encode("utf-8")
        if len(result) + len(encoded) > max_bytes:
            raise ValueError("json_size_budget_exceeded")
        result.extend(encoded)
    return bytes(result)


def strict_json_value(body: bytes, *, max_bytes=MAX_INPUT_BYTES):
    if not body or len(body) > max_bytes:
        raise ValueError("normalized input is empty or exceeds 32 MiB" if max_bytes == MAX_INPUT_BYTES
                         else "JSON is empty or exceeds the size limit")
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key: " + key)
            result[key] = value
        return result
    def invalid(value):
        raise ValueError("nonfinite JSON value: " + value)
    def finite_number(text):
        number = float(text)
        if not math.isfinite(number):
            invalid(text)
        return number
    return json.loads(body.decode("utf-8-sig"), object_pairs_hook=pairs,
                      parse_constant=invalid, parse_float=finite_number)


def strict_json(body: bytes) -> dict:
    value = strict_json_value(body)
    if not isinstance(value, dict):
        raise ValueError("normalized input must be a JSON object")
    return value


def validate_symbols(symbols) -> set[str]:
    items = list(symbols)
    if not items or len(items) > 500 or any(not isinstance(s, str) or not re.fullmatch(r"[0-9]{4}", s) for s in items):
        raise ValueError("provide 1..500 explicit four-digit symbols; not index membership")
    if len(items) != len(set(items)):
        raise ValueError("duplicate requested symbols")
    return {"TW:" + s for s in items}


def _ids(rows, key):
    ids = [row.get(key) for row in rows]
    if any(not isinstance(value, str) or not value for value in ids) or len(ids) != len(set(ids)):
        raise ValueError("missing or duplicate " + key)
    return set(ids)


def validate_payload(payload: dict) -> dict:
    """Strict normalized contract. Validation is not proof of source permission."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    for group in GROUPS:
        rows = payload.get(group, [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError(group + " must be an array of objects")
    stocks = _ids(payload.get("stocks", []), "stock_id")
    is_news = validate_news(payload)
    if not stocks and not is_news:
        raise ValueError("normalized input requires stocks")
    for stock in payload["stocks"]:
        sid = stock["stock_id"]
        if (not re.fullmatch(r"TW:[0-9]{4}", sid) or stock.get("ticker") != sid[3:]
                or stock.get("market") != "TW" or not isinstance(stock.get("name"), str) or not stock["name"].strip()):
            raise ValueError("invalid normalized stock identity")
    sources = _ids(payload.get("sources", []), "source_id")
    for source in payload.get("sources", []):
        if not isinstance(source.get("provider"), str) or not source["provider"].strip():
            raise ValueError("source provider is required")
    _ids(payload.get("documents", []), "document_id")
    for doc in payload.get("documents", []):
        if doc.get("source_id") not in sources:
            raise ValueError("document source_id must resolve within normalized sources")
        if not all(isinstance(doc.get(k), str) and doc[k] for k in ("title", "doc_type")):
            raise ValueError("document title and doc_type are required")
        if not isinstance(doc.get("content", ""), str):
            raise ValueError("document content must be text")
        timestamp(doc["published_at"])
        timestamp(doc.get("available_at", doc["published_at"]))
        links = doc.get("stock_ids", [])
        if not isinstance(links, list) or len(links) != len(set(links)) or not set(links).issubset(stocks):
            raise ValueError("document stock coverage is invalid")
    keys = set()
    for group in ("financial_metrics", "chip_metrics"):
        for row in payload.get(group, []):
            financial_definition(row)
            if row.get("stock_id") not in stocks or row.get("source_id") not in sources:
                raise ValueError("each metric needs a known stock_id and source_id")
            if not isinstance(row.get("metric"), str) or not row["metric"]:
                raise ValueError("metric name is required")
            if type(row.get("value")) not in (int, float) or not math.isfinite(row["value"]):
                raise ValueError("metric value must be finite, not boolean")
            day = iso_date(row["period_end"] if group == "financial_metrics" else row["trade_date"])
            available = timestamp(row["available_at"])
            if day > available.astimezone(ZoneInfo("Asia/Taipei")).date():
                raise ValueError("metric period is later than declared availability")
            if group == "financial_metrics" and (not isinstance(row.get("period_type"), str) or not row["period_type"]):
                raise ValueError("period_type is required")
            key = (group, row["source_id"], row["stock_id"], row["metric"], day.isoformat(), row.get("period_type"))
            if key in keys:
                raise ValueError("duplicate metric within one snapshot")
            keys.add(key)
    metadata = payload.get("metadata")
    if not isinstance(metadata, dict) or not metadata.get("observed_at"):
        raise ValueError("metadata.observed_at is required; do not invent a publication date")
    observed = timestamp(metadata["observed_at"])
    if len(canonical(payload)) > MAX_INPUT_BYTES:
        raise ValueError("normalized payload exceeds 32 MiB")
    if "source_revision" in payload:
        validate_envelope(payload)
    warnings = []
    if any(row.get("unit") in (None, "", "source_reported") for row in payload.get("financial_metrics", [])):
        warnings.append("monetary_scale_unconfirmed: source_reported values are not comparable across sources")
    if not is_news and not payload.get("documents"):
        warnings.append("no_documents: no textual similarity can be computed")
    return {"observed_at": observed.isoformat(timespec="microseconds"),
            "counts": {group: len(payload.get(group, [])) for group in GROUPS}, "warnings": warnings}


def matches_reobserved_revision(payload, prior, prior_bytes):
    """Only a revision notice may repeat with a different observation clock."""
    if 'source_revision' not in payload or prior.get('source_revision') != payload['source_revision']:
        return False
    if payload['source_revision']['source_id'] in ANNOUNCEMENT_SOURCES:
        return notice_identity(payload) == notice_identity(prior)
    metadata = {**payload["metadata"], "observed_at": prior["metadata"]["observed_at"]}
    return canonical({**payload, "metadata": metadata}) == prior_bytes


class StockObservationKey(NamedTuple):
    stock_id: str
    observed_at: datetime


class StockIdentity(NamedTuple):
    company_source: str | None
    row: dict


def stock_observations(payload, observed, selected=None):
    """A later revenue receipt delays batch visibility, not the company observation."""
    metadata = payload['metadata']
    quarterly_company_source = None
    if metadata.get('adapter_version') in ('mops-quarterly-v1', CASHFLOW_VERSION):
        if any(set(row) != STOCK_FIELDS for row in payload['stocks']):
            raise ValueError('invalid quarterly stock identity')
        source, = payload['sources']
        quarterly_company_source = COMPANY_SOURCE_BY_MARKET[source['market'].lower()]
    times = {}
    for receipt in metadata.get('source_snapshots', []):
        sid = receipt.get('dataset_id')
        if sid in COMPANY_SOURCES:
            if not receipt.get('retrieved_at'):
                raise ValueError('missing company receipt time')
            at = timestamp(receipt['retrieved_at'])
            if at > observed or sid in times:
                raise ValueError('invalid company receipt time')
            times[sid] = at
    if 'source_snapshots' in metadata:
        declared = {s['source_id'] for s in payload.get('sources', []) if s['source_id'] in COMPANY_SOURCES}
        if times.keys() != declared:
            raise ValueError('company receipt sources differ from declared company sources')
    for row in payload['stocks']:
        key = row['stock_id']
        sid = row.get('source_id')
        if sid in FALLBACK_SOURCES or (selected is not None and key not in selected):
            continue
        company = sid if sid in COMPANY_SOURCES else quarterly_company_source
        yield StockObservationKey(key, times.get(sid, observed)), StockIdentity(company, row)


def tied_stock(first, second):
    """The same TW ticker can occur on different exchanges."""
    source, row = first
    other, candidate = second
    if source and other and source != other:
        raise ValueError('conflicting same-time revision of stock exchange')
    return StockIdentity(source or other, compatible_stock(row, candidate))


def check_stock_observations(incoming, prior, observed, *, check_batch):
    """Check source ties. Monthly batches also check stock rows in check_monthly_observation."""
    batch = {}
    if check_batch:
        batch = {key.stock_id: item for key, item in incoming.items()}
    for key, previous in stock_observations(prior, observed):
        current = incoming.get(key)
        if current and (previous.company_source or current.company_source):
            tied_stock(current, previous)
        other = batch.get(key.stock_id)
        if other and (previous.company_source or other.company_source):
            compatible_stock(other.row, previous.row)


STOCK_FIELDS = {'stock_id', 'ticker', 'market', 'name'}


def matches_company(compact, company):
    return (set(compact) == STOCK_FIELDS and company.get('source_id') in COMPANY_SOURCES
            and all(company.get(k) == v for k, v in compact.items()))


def preferred_stocks(observations, company_batches):
    """Combine ties first, then keep the master across same-exchange filings."""
    chosen = {}
    for key, at in sorted(observations):
        source, row = observations[key, at]
        # At a batch tie, keep() already established that the compact
        # row agrees with the master. Do not promote it a second time.
        if source is None and (key, at) in company_batches:
            continue
        prior = chosen.get(key)
        if prior and 'source_id' not in row:
            if source and prior.get('source_id') == source:
                continue
            if source is None and matches_company(row, prior):
                continue
        chosen[key] = row
    return chosen


def compatible_stock(first, second):
    """Choose provenance only after stock identity agrees at a tied observation."""
    if canonical(first) == canonical(second):
        return first
    if (first.get('source_id') in FALLBACK_SOURCES and second.get('source_id') in FALLBACK_SOURCES
            and first['source_id'] != second['source_id'] and all(first[k] == second[k] for k in STOCK_FIELDS)):
        return min((first, second), key=lambda row: row['source_id'])
    if (first.get('source_id') in ANNOUNCEMENT_SOURCES and first['source_id'] == second.get('source_id')
            and first['raw_sha256'] == second['raw_sha256'] and all(first[k] == second[k] for k in STOCK_FIELDS)):
        return min((first, second), key=lambda row: (row['row_number'], row['source_column']))
    compact, company = sorted((first, second), key=len)
    if matches_company(compact, company):
        return company
    raise ValueError('conflicting same-time revision of stock identity')


def monthly_observation_keys(data):
    for stock in data['stocks']:
        yield ('stock', stock['stock_id']), stock
    for source in data.get('sources', []):
        yield ('source', source['source_id']), source
    for doc in data.get('documents', []):
        yield ('documents', doc['document_id']), doc
    for row in data.get('financial_metrics', []):
        if row['source_id'] in MONTHLY_SOURCES:
            yield ('financial_metrics', record_key('financial_metrics', row)), row


def check_monthly_observation(incoming, prior, observed, prior_observed):
    """Preserve replay ordering without letting an unrelated receipt rerank revenue."""
    for key, row in monthly_observation_keys(prior):
        if key not in incoming:
            continue
        current = incoming[key]
        group = key[0]
        same_time = observed == prior_observed
        if group in ('documents', 'financial_metrics'):
            monthly = row['source_id'] in MONTHLY_SOURCES and current['source_id'] in MONTHLY_SOURCES
            if not same_time and not monthly:
                continue
            available = record_available_at(group, current)
            previous = record_available_at(group, row)
            if available != previous:
                if not same_time and (observed > prior_observed) != (available > previous):
                    raise ValueError('batch order contradicts monthly revenue receipt order')
                continue
        elif not same_time:
            continue
        if group == 'stock':
            if row.get('source_id') not in FALLBACK_SOURCES and current.get('source_id') not in FALLBACK_SOURCES:
                compatible_stock(row, current)
        elif canonical(row) != canonical(current):
            raise ValueError('conflicting same-time revision of monthly revenue')


def check_financial_origins(incoming, data, *, collect=False):
    """Enforce one source per financial key across monthly and quarterly imports."""
    for row in observed_records('financial_metrics', data):
        key = record_key('financial_metrics', row)
        sid = row['source_id']
        if key in incoming and incoming[key] != sid:
            raise ValueError('multiple sources for one metric require an explicit reconciliation policy')
        if collect:
            incoming[key] = sid


def validate_source_receipts(metadata):
    """Require well-formed original-file references before appending to the ledger."""
    receipts = metadata.get('source_snapshots', [])
    if not isinstance(receipts, list):
        raise ValueError('source_snapshots must be a list')
    for entry in receipts:
        if not isinstance(entry, dict):
            raise ValueError('source_snapshots entries must be objects')
        if 'bytes' in entry and (type(entry['bytes']) is not int or entry['bytes'] < 0):
            raise ValueError('source_snapshots bytes must be a nonnegative integer')
        digest = entry.get('sha256')
        if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('source_snapshots requires a lowercase SHA256 per receipt')


def observation_receipt(payload, conn):
    return (industry_receipt(payload) or announcement_receipt(payload, conn)
            or chip_receipt(payload) or quarterly_receipt(payload))


def record_snapshot(conn: sqlite3.Connection, payload: dict, *, enable_source_revisions=False) -> dict:
    """Append one immutable snapshot under a savepoint; caller commits."""
    result, _ = record_snapshot_with_news_hashes(conn, payload, enable_source_revisions=enable_source_revisions)
    return result


def record_snapshot_with_news_hashes(conn, payload, *, enable_source_revisions=False):
    """Keep ledger-wide evidence checks separate from the as-of report metadata."""
    quality = validate_payload(payload)
    validate_monthly_versions(payload)
    validate_source_receipts(payload['metadata'])
    recorded = utc_now()
    if timestamp(quality["observed_at"]) > timestamp(recorded):
        raise ValueError("observation timestamp is in the future")
    reviewed = payload['metadata'].get('reviewed_at')
    body = canonical(payload)
    checksum = hashlib.sha256(body).hexdigest()
    conn.execute("SAVEPOINT research_observation")
    try:
        conn.execute(TABLE)
        sizes = conn.execute("SELECT length(CAST(payload_json AS BLOB)) FROM research_snapshots LIMIT ?",
                             (MAX_REPLAY_SNAPSHOTS + 1,))
        read_bytes = count = 0
        for count, (size,) in enumerate(sizes, 1):
            read_bytes += size
            if count > MAX_REPLAY_SNAPSHOTS or size > MAX_INPUT_BYTES or read_bytes > MAX_REPLAY_BYTES:
                raise ValueError('normalization ledger inspection budget exceeded')

        receipt = observation_receipt(payload, conn)
        if receipt and reviewed and timestamp(reviewed) > timestamp(recorded):
            raise ValueError('quarterly review timestamp is in the future')
        conn.execute("CREATE INDEX IF NOT EXISTS idx_research_recorded ON research_snapshots(recorded_at, observed_at)")
        # Unit migrations use a new ledger. Never rewrite observation times to
        # make revised definitions win the old ledger's same-time conflict rule.
        # A fully missing row is meaningful only as an update to a previously
        # observed number for the same source, issuer and period.
        numeric_stocks = {row['stock_id'] for row in payload.get('financial_metrics', [])}
        missing_only = {(row['source_id'], row['stock_id'], row['period_end'])
                        for row in missing_cells(payload) if row['stock_id'] not in numeric_stocks}
        definitions = source_definitions(payload)
        schema = conn.execute("PRAGMA user_version").fetchone()[0]
        if schema not in (0, 1):
            raise ValueError('unsupported research ledger schema')
        migrating = schema == 0 and enable_source_revisions
        if 'source_revision' in payload and schema == 0 and not migrating:
            raise ValueError('explicit migration requires --enable-source-revisions')
        target = RevisionTarget(payload) if 'source_revision' in payload else None
        old = None
        postings = None
        if announcement_records(payload):
            postings = AnnouncementObservations()
            postings.check(payload)
        incoming = None
        news = NewsIndexes()
        is_news = news.check(payload, checksum, quality['observed_at'])
        has_stock_history = False
        has_monthly = has_monthly_source(payload)
        incoming_stocks, origins = {}, {}
        if target is None:
            # New rows must not hide a conflict behind an early cutoff. For
            # exact redelivery, replay checks only the visible legacy rows.
            if not conn.execute("SELECT 1 FROM research_snapshots WHERE sha256=?", (checksum,)).fetchone():
                incoming_stocks = dict(stock_observations(payload, timestamp(quality['observed_at'])))
            check_financial_origins(origins, payload, collect=True)
        prior_rows = conn.execute("SELECT sha256,observed_at,recorded_at,payload_json FROM research_snapshots "
                                  "ORDER BY observed_at,recorded_at,sha256")
        for sha, observed, registered, prior_body in prior_rows:
            prior_bytes = prior_body.encode('utf-8')
            prior = strict_json(prior_bytes)
            if missing_only and observed < quality['observed_at']:
                missing_only.difference_update((r['source_id'], r['stock_id'], r['period_end'])
                                               for r in prior.get('financial_metrics', []))
            news.check(prior, sha, observed)
            if is_news and prior.get('stocks') and 'source_revision' not in prior:
                has_stock_history = True
            if receipt and observed == quality['observed_at']:
                prior_receipt = observation_receipt(prior, conn)
                if prior_receipt and receipt[0] == prior_receipt[0]:
                    if receipt[1] != prior_receipt[1]:
                        raise ValueError('conflicting same-time revision of raw snapshot')
                    check_same_observation(payload, prior)
                if (prior_receipt and receipt[0][0] in FALLBACK_SOURCES
                        and prior_receipt[0][0] in FALLBACK_SOURCES
                        and 'source_revision' not in prior and target is None):
                    prior_fallback_stocks = {row['stock_id']: row for row in prior['stocks']}
                    for stock in payload['stocks']:
                        if stock['stock_id'] in prior_fallback_stocks:
                            compatible_stock(stock, prior_fallback_stocks[stock['stock_id']])
            if postings and announcement_records(prior):
                postings.check(prior)
            if migrating or target or checksum == sha:
                if (hashlib.sha256(prior_bytes).hexdigest() != sha or validate_payload(prior)['observed_at'] != observed
                        or not timestamp(observed) <= timestamp(registered) <= timestamp(recorded)
                        or (migrating and 'source_revision' in prior)):
                    raise ValueError('invalid prior snapshot during source revision validation')
            if sha == checksum:
                old = sha, registered, validate_payload(prior)
            elif target and matches_reobserved_revision(payload, prior, prior_bytes):
                old = sha, registered, validate_payload(prior)
            if target and old is None:
                target.inspect(sha, observed, registered, prior, timestamp(recorded))
            previous = source_definitions(prior)
            if any(definitions[key] != previous[key] for key in definitions.keys() & previous.keys()):
                raise ValueError('normalization version changed; use a separate ledger and output root')
            if target is None and 'source_revision' not in prior and sha != checksum:
                prior_monthly = has_monthly_source(prior)
                includes_monthly = has_monthly or prior_monthly
                mixed_versions = (payload['metadata'].get('normalization_version')
                                  != prior['metadata'].get('normalization_version'))
                if origins and (includes_monthly or mixed_versions):
                    check_financial_origins(origins, prior)
                same_batch_time = observed == quality['observed_at']
                if incoming_stocks:
                    check_stock_observations(incoming_stocks, prior, timestamp(observed),
                                             check_batch=same_batch_time and not includes_monthly)
                if (includes_monthly and same_batch_time) or (has_monthly and prior_monthly):
                    if incoming is None:
                        incoming = dict(monthly_observation_keys(payload))
                    check_monthly_observation(incoming, prior, timestamp(quality['observed_at']),
                                              timestamp(observed))
        if is_news and not has_stock_history:
            raise ValueError('no as-recorded stock history for news index')
        if missing_only:
            raise ValueError('no numeric observation for ' + ', '.join(sorted(key[1] for key in missing_only)))
        if target and old is None:
            target.verify()
        if migrating:
            conn.execute("PRAGMA user_version=1")
        if old:
            checksum, recorded, quality = old
        else:
            if count + 1 > MAX_REPLAY_SNAPSHOTS or read_bytes + len(body) > MAX_REPLAY_BYTES:
                raise ValueError("normalization ledger inspection budget exceeded")
            conn.execute("INSERT INTO research_snapshots VALUES(?,?,?,?)",
                         (checksum, quality["observed_at"], recorded, body.decode("utf-8")))
        conn.execute("RELEASE research_observation")
    except BaseException:
        conn.execute("ROLLBACK TO research_observation")
        conn.execute("RELEASE research_observation")
        raise
    return {"sha256": checksum, "recorded_at": recorded, "observed_at": quality["observed_at"],
            "inserted": old is None, "quality": quality}, news.news_hashes()


def replay(conn: sqlite3.Connection, stock_ids: set[str], known_at: str) -> tuple[dict, dict]:
    """Rebuild facts known by cutoff, never infer index labels or deleted history.

Ordinary snapshots are upsert observations. Explicit, version-targeted source
notices control corrections, withdrawals and republications of managed records.
"""
    if not stock_ids:
        raise ValueError("empty research selection")
    cutoff = timestamp(known_at)
    if cutoff > timestamp(utc_now()):
        raise ValueError("known_at must not be in the future")
    schema = conn.execute("PRAGMA user_version").fetchone()[0]
    if schema not in (0, 1):
        raise ValueError("unsupported research ledger schema")
    if conn.execute("SELECT count(*) FROM research_snapshots").fetchone()[0] > MAX_REPLAY_SNAPSHOTS:
        raise ValueError("snapshot replay budget exceeded; archive or narrow the research database")
    rows = conn.execute("SELECT sha256,observed_at,recorded_at,payload_json FROM research_snapshots ORDER BY observed_at,recorded_at,sha256")
    read_bytes = 0
    selected = {group: {} for group in GROUPS}
    ranks, warnings = {}, set()
    identities, company_batches = {}, set()
    raw_receipts = {}
    news = NewsIndexes()
    announcements = AnnouncementObservations()
    pending_revisions = []
    candidates = {}
    used_ids = set()
    def keep(group, key, item, rank, facts=None):
        prior = ranks.get((group, key))
        facts = canonical(item) if facts is None else canonical(facts)
        if prior and rank == prior[0] and facts != prior[1]:
            if group == 'stocks':
                item = compatible_stock(selected[group][key], item)
                selected[group][key] = copy.deepcopy(item)
                ranks[group, key] = rank, canonical(item)
                return
            raise ValueError("conflicting same-time revision; reconcile source observations")
        if prior is None or rank > prior[0]:
            ranks[group, key] = (rank, facts)
            selected[group][key] = copy.deepcopy(item)
    for checksum, observed_at, recorded_at, text in rows:
        observed, recorded = timestamp(observed_at), timestamp(recorded_at)
        if max(observed, recorded) > cutoff:
            continue
        read_bytes += len(text.encode("utf-8"))
        if read_bytes > MAX_REPLAY_BYTES:
            raise ValueError("snapshot replay byte budget exceeded")
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != checksum:
            raise ValueError("normalized snapshot checksum mismatch")
        payload = strict_json(text.encode("utf-8"))
        quality = validate_payload(payload)
        if quality["observed_at"] != observed_at:
            raise ValueError("snapshot timestamp differs from payload")
        receipt = observation_receipt(payload, conn)
        announcements.check(payload)
        reviewed = payload['metadata'].get('reviewed_at')
        source_id = receipt[0][0] if receipt else None
        if source_id == LISTED.source_id and timestamp(reviewed) > recorded:
            raise ValueError('review is later than snapshot registration')
        if receipt and reviewed and timestamp(reviewed) > cutoff:
            continue
        relevant = {s["stock_id"] for s in payload["stocks"]} & stock_ids
        updates_selected_doc = any(d["document_id"] in selected["documents"] for d in payload.get("documents", []))
        snapshot = {"sha256": checksum, "observed_at": observed_at, "recorded_at": recorded_at,
                    "metadata": payload["metadata"], "sources": payload.get("sources", [])}
        candidates[checksum] = snapshot
        if news.check(snapshot, checksum, observed_at):
            news.observe(snapshot, payload)
            used_ids.add(checksum)
            continue
        # A single undated CSV cannot bind different dates for disjoint selections.
        if receipt and (source_id == LISTED.source_id or relevant or updates_selected_doc):
            if raw_receipts.setdefault(receipt[0], receipt[1]) != receipt[1]:
                raise ValueError('conflicting same-time revision of raw snapshot')
        if relevant or updates_selected_doc:
            used_ids.add(checksum)
        if 'source_revision' in payload:
            notice = payload['source_revision']
            if schema != 1:
                raise ValueError('source revision in unmigrated ledger')
            if not relevant and notice['group'] != 'documents':
                continue
            snapshot['revision_payload'] = payload
            if activation(payload) <= cutoff:
                warnings.update(warning for warning in quality['warnings'] if not warning.startswith('no_documents:'))
                group = notice['group']
                row = next(iter(payload.get(group, [])), None)
                available = record_available_at(group, row) if row else observed
                entry = revision_entry(snapshot, stock_ids)
                replacement = None
                if row is not None:
                    replacement = {**row, 'input_snapshot_sha256': checksum, 'registered_at': recorded_at,
                                   'available_at': max(available, observed, recorded).isoformat(timespec="microseconds")}
                    if group == 'documents':
                        replacement['stock_ids'] = sorted(relevant)
                    else:
                        replacement.update(source_available_at=row['available_at'], observed_at=observed_at)
                key = notice['key']['document_id'] if group == 'documents' else record_key(group, notice['key'])
                pending_revisions.append((entry, group, key, replacement))
            continue
        if not relevant and not updates_selected_doc:
            continue
        warnings.update(quality["warnings"])
        for source in payload.get("sources", []):
            keep("sources", source["source_id"], source, observed)
        for stock in payload['stocks']:
            key = stock['stock_id']
            if key in relevant:
                # Preserve batch conflicts and the existing fallback order.
                keep('stocks', key, stock, (stock.get('source_id') not in FALLBACK_SOURCES, observed))
                if stock.get('source_id') in COMPANY_SOURCES:
                    company_batches.add((key, observed))
        for key, candidate in stock_observations(payload, observed, relevant):
            identities[key] = tied_stock(identities[key], candidate) if key in identities else candidate
        locators = announcement_records(payload)
        for doc in payload.get("documents", []):
            locator = locators.get(doc["document_id"])
            links = set(doc.get("stock_ids", [])) & stock_ids
            if not links and doc["document_id"] not in selected["documents"]:
                continue
            item = copy.deepcopy(doc)
            available = record_available_at('documents', doc)
            if available > cutoff:
                continue
            item["stock_ids"] = sorted(links)
            item["available_at"] = max(available, observed, recorded).isoformat(timespec="microseconds")
            item["input_snapshot_sha256"] = checksum
            item["registered_at"] = recorded_at
            # Provenance differences between repeated observations are not fact conflicts.
            rank = document_rank(locator, observed, available, recorded)
            keep("documents", doc["document_id"], item, rank, {**doc, "stock_ids": sorted(links)})
        for group in ("financial_metrics", "chip_metrics"):
            for metric in observed_records(group, payload):
                if metric["stock_id"] not in relevant:
                    continue
                available = timestamp(metric["available_at"])
                if available > cutoff:
                    continue
                item = copy.deepcopy(metric)
                item["source_available_at"] = metric["available_at"]
                item["observed_at"] = observed_at
                item["available_at"] = max(available, observed, recorded).isoformat(timespec="microseconds")
                item["input_snapshot_sha256"] = checksum
                item["registered_at"] = recorded_at
                key = record_key(group, metric)
                old = selected[group].get(key)
                if old and old["source_id"] != metric["source_id"]:
                    raise ValueError("multiple sources for one metric require an explicit reconciliation policy")
                keep(group, key, item, observation_rank(observed, available, metric), metric)
    revisions = []
    selected_doc_ids = set(selected["documents"])
    for entry, group, key, replacement in sorted(pending_revisions, key=lambda item: timestamp(item[0]['notice']['published_at'])):
        if not entry['stock_ids'] and key not in selected_doc_ids:
            continue
        used_ids.add(entry['snapshot_sha256'])
        revisions.append(entry)
        source = entry['notice']['source_id']
        if source in ANNOUNCEMENT_SOURCES:
            # An already observed posting becomes evidence for the original ID.
            notification = candidates[entry['snapshot_sha256']]['revision_payload']
            posting_id, = announcement_records(notification)
            selected['documents'].pop(posting_id, None)
        old = selected[group].pop(key, None)
        if old and old['source_id'] != source:
            raise ValueError('conflicting source for managed revision target')
        if replacement is not None:
            selected[group][key] = replacement
    # Keep the parent evidence for selected notices, including documents whose
    # stock links were subsequently reassigned in an ordinary snapshot.
    notice_snapshots = (s for s in candidates.values() if 'revision_payload' in s)
    for snapshot in sorted(notice_snapshots, reverse=True,
                           key=lambda s: timestamp(s['revision_payload']['source_revision']['published_at'])):
        if snapshot['sha256'] in used_ids:
            used_ids.add(snapshot['revision_payload']['source_revision']['target_snapshot_sha256'])
    used = [snapshot for sha, snapshot in candidates.items() if sha in used_ids]
    selected['stocks'].update(preferred_stocks(identities, company_batches))
    if set(selected["stocks"]) != stock_ids:
        raise ValueError("no as-recorded stock coverage for: " + ",".join(sorted(stock_ids-set(selected["stocks"]))))
    selected["documents"] = {key: doc for key, doc in selected["documents"].items() if doc["stock_ids"]}
    for group in ('financial_metrics', 'chip_metrics'):
        selected[group] = {key: row for key, row in selected[group].items() if 'value' in row}
    payload = {group: [values[k] for k in sorted(values)] for group, values in selected.items()}
    payload["metadata"] = {"observed_at": known_at, "selection_mode": "explicit_symbols_not_index_membership",
                           "known_at": known_at, "snapshot_ids": [s["sha256"] for s in used]}
    return payload, {**news.context(), "known_at": known_at, "source_revisions": revisions, "snapshots": used, "warnings": sorted(warnings),
                     "counts": {g: len(payload[g]) for g in GROUPS},
                     "scope": "as-recorded local observations only; not reconstructed historical market knowledge"}
