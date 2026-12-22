"""Read-only market observations -> numeric graph nodes, never text embeddings.

No network access. Selecting a historical trade date does not backdate when its
price was observed. No price adjustment, return forecast or buy/sell signal.
"""
from __future__ import annotations
import csv
import hashlib
from contextlib import closing, contextmanager
import io
import json
import os
import re
import sqlite3
from pathlib import Path

from .core import upsert_node, upsert_edge
from .dates import iso_date, timestamp
from .safety import exclusive_lock
from .news_index import check_market_evidence
from .market_units import reviewed_record
from .market_prices import FEEDS, FIELDS, normalize, source_info, record_sha256, MAX_BYTES


OBSERVATION_POLICY = "distinct-quote-versions-1"
MAX_DAILY_REVISIONS = 10_000
MAX_HISTORY_ROWS = 100000
MAX_HISTORY_RAW_BYTES = 128 * 1024 * 1024
MAX_HISTORY_RECORD_BYTES = 128 * 1024 * 1024
MAX_HISTORY_SQL_STEPS = 5_000_000


class HistoryBudget:
    """Shared limits include repeated raw normalization and SQL scans."""
    def __init__(self):
        self.limits = {'rows': MAX_HISTORY_ROWS, 'raw_bytes': MAX_HISTORY_RAW_BYTES,
                       'record_bytes': MAX_HISTORY_RECORD_BYTES, 'sql_steps': MAX_HISTORY_SQL_STEPS}
        self.used = dict.fromkeys(self.limits, 0)
        self.exhausted = False

    def consume(self, name, amount):
        self.used[name] += amount
        if self.used[name] > self.limits[name]:
            self.exhausted = True
            raise ValueError('market history '+name+' work budget exceeded')

    def read_raw(self, path, limit):
        size = path.stat().st_size
        self.consume('raw_bytes', size)
        if size > limit:
            raise ValueError('market raw snapshot exceeds byte budget')
        with path.open('rb') as stream:
            body = stream.read(size)
            if len(body) != size or os.fstat(stream.fileno()).st_size != size:
                raise ValueError('market raw snapshot changed size during replay')
        return body

    def progress(self):
        self.used['sql_steps'] += 1000
        self.exhausted = self.used['sql_steps'] > self.limits['sql_steps']
        return int(self.exhausted)


@contextmanager
def market_snapshot(database, budget=None):
    path = Path(database).absolute()
    if path.is_symlink() or any(p.is_symlink() for p in path.parents) or not path.is_file():
        raise ValueError("market database must be an existing nonsymlink file")
    uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.row_factory = sqlite3.Row
        if budget:
            conn.set_progress_handler(budget.progress, 1000)
        # Registration holds the same lock from taking its timestamp until commit.
        # The first read pins this SQLite snapshot for all dates in the query.
        with exclusive_lock(path):
            conn.execute("BEGIN")
            kind = conn.execute("SELECT type FROM sqlite_master WHERE name='market_price_observations'").fetchone()
        if kind is None or kind[0] != "table":
            raise ValueError("market_price_observations table is missing")
        yield conn


def check_daily_limit(total):
    if total > MAX_DAILY_REVISIONS:
        raise ValueError("market revision budget exceeded")


def discover_days(conn, feed, symbols, upper, known_at, budget, *, lower=''):
    """Count all revisions across the selection before applying the research cutoff."""
    from collections import Counter
    from .market_notices import entries_for
    source = source_info(feed)['source_id']
    target, cutoff = iso_date(upper), timestamp(known_at)
    by_day, counts = {}, Counter()
    parameters = ','.join('?' for _ in symbols)
    where = f"WHERE source_id=? AND trade_date BETWEEN ? AND ? AND symbol IN ({parameters})"
    args = (source, lower, upper, *symbols)
    try:
        sql = "SELECT symbol,trade_date,observed_at FROM market_price_observations " + where
        for symbol, day, observed in conn.execute(sql, args):
            budget.consume('rows', 1)
            counts[day] += 1
            check_daily_limit(counts[day])
            if iso_date(day) > target:
                raise ValueError('future market date')
            if timestamp(observed) <= cutoff:
                by_day.setdefault(day, set()).add(symbol)
                if not lower and len(by_day) > 5000:
                    raise ValueError('market history date budget exceeded')
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='market_price_notices'").fetchone():
            sql = "SELECT symbol,trade_date,count(*) FROM market_price_notices " + where + " GROUP BY symbol,trade_date"
            total = sum(counts.values())
            for symbol, day, revisions in conn.execute(sql, args):
                counts[day] += revisions
                check_daily_limit(counts[day])
                total += revisions
                if total > MAX_HISTORY_ROWS:
                    raise ValueError('market history rows work budget exceeded')
                # A missing ordinary row must not hide a registered notice.
                if symbol not in by_day.get(day, ()):
                    entries = entries_for(conn, source, symbol, day, budget)
                    if any(timestamp(entry['recorded_at']) <= cutoff for entry in entries):
                        raise ValueError('market notice missing original observation')
    except sqlite3.OperationalError as exc:
        if budget.exhausted:
            raise ValueError('market history SQL work budget exceeded') from exc
        raise
    return by_day


def observation_version(item):
    return item['raw_sha256'], record_sha256(item['record'])


def read_prices(database, feed: str, symbols, trade_date: str, known_at: str, snapshot_dir=None, *, budget=None, require_all=True,
                notice_history=None, legacy_latest=False) -> list[dict]:
    with market_snapshot(database, budget) as conn:
        return read_snapshot_prices(conn, feed, symbols, trade_date, known_at, snapshot_dir, budget=budget,
                                    require_all=require_all, notice_history=notice_history, legacy_latest=legacy_latest)


def read_snapshot_prices(conn, feed, symbols, trade_date, known_at, snapshot_dir, *, budget=None, require_all=True,
                         notice_history=None, legacy_latest=False, archived_times=None, news_hashes=None):
    from .market_notices import entries_for, resolve
    info = source_info(feed)
    symbols = list(symbols)
    if not symbols or len(set(symbols)) != len(symbols) or any(not re.fullmatch(r"[0-9]{4}", s) for s in symbols):
        raise ValueError("explicit unique four-digit market symbols are required")
    target, cutoff = iso_date(trade_date), timestamp(known_at)
    # Count and dates are deliberately bounded before loading data into memory.
    query = "SELECT * FROM market_price_observations WHERE source_id=? AND trade_date=? AND symbol IN (" + ",".join("?" for _ in symbols) + ")"
    try:
        rows = []
        # Lengths are checked before SQLite transfers record JSON to Python.
        if budget:
            sizes = conn.execute(query.replace('SELECT *', 'SELECT length(CAST(record_json AS BLOB))+length(CAST(source_json AS BLOB))') + ' LIMIT 10001',
                                 (info['source_id'], trade_date, *symbols))
            for size, in sizes:
                budget.consume('record_bytes', size)
        rows = conn.execute(query + " LIMIT 10001", (info["source_id"], trade_date, *symbols)).fetchall()
        notices = {symbol: entries_for(conn, info["source_id"], symbol, trade_date, budget) for symbol in symbols}
    except sqlite3.OperationalError as exc:
        if budget and budget.exhausted:
            raise ValueError('market history SQL work budget exceeded') from exc
        raise
    check_daily_limit(len(rows) + sum(map(len, notices.values())))
    latest = {}
    bases = {symbol: [] for symbol in symbols if notices[symbol]}
    archived = {}
    seen_versions = {symbol: set() for symbol in symbols}
    last_observation = {}
    for row in sorted(rows, key=lambda row: timestamp(row['observed_at'])):
        observed = timestamp(row["observed_at"])
        if observed > cutoff:
            continue
        if row["market"] != info["market"] or row["acquisition"] not in ("https_download", "local_file_unverified"):
            raise ValueError("market observation identity/acquisition is inconsistent")
        if not re.fullmatch(r"[0-9a-f]{64}", row["raw_sha256"]):
            raise ValueError("market observation has invalid raw checksum")
        source = json.loads(row["source_json"])
        if source != info:
            raise ValueError("market source metadata changed; review the feed before integration")
        record = json.loads(row["record_json"])
        if not isinstance(record, dict) or record.get("symbol") != row["symbol"] or record.get("trade_date") != trade_date or record.get("market") != info["market"]:
            raise ValueError("market record differs from its observation key")
        for key in ("volume_shares", "trades"):
            if type(record.get(key)) is not int:
                raise ValueError("market counts must be integers")
        for key in ("open", "high", "low", "close", "turnover_raw"):
            if record.get(key) is not None and not isinstance(record[key], str):
                raise ValueError("market decimal fields must retain source precision as TEXT")
        # Reuse the existing financial validation rules, without treating these
        # reconstructed bytes as the raw snapshot or changing its checksum.
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        writer.writerow(FEEDS[feed]["columns"])
        writer.writerow([record.get(key) if record.get(key) is not None else "--" for key in FIELDS])
        normalized = normalize(buffer.getvalue().encode(), feed, [row["symbol"]], trade_date, row["observed_at"])
        if reviewed_record(normalized["records"][0], record, info["source_id"], row["raw_sha256"], observed_at=row["observed_at"]) != record:
            raise ValueError("market record values/basis fail normalized contract")
        if news_hashes is not None:
            check_market_evidence(record, source, row['raw_sha256'], news_hashes)
        verified = False
        if snapshot_dir is not None:
            raw = Path(snapshot_dir).absolute()/info["source_id"]/(row["raw_sha256"] + ".csv")
            if raw.is_symlink() or any(p.is_symlink() for p in raw.parents):
                raise ValueError("symlink price snapshot is not permitted")
            if budget:
                body = budget.read_raw(raw, MAX_BYTES)
            else:
                with raw.open("rb") as source_file:
                    body = source_file.read(MAX_BYTES+1)
            if len(body) > MAX_BYTES or hashlib.sha256(body).hexdigest() != row["raw_sha256"]:
                raise ValueError("market raw snapshot checksum mismatch")
            original = normalize(body, feed, [row["symbol"]], trade_date, row["observed_at"])
            if reviewed_record(original["records"][0], record, info["source_id"], row["raw_sha256"], observed_at=row["observed_at"]) != record:
                raise ValueError("market record does not match its raw source snapshot")
            verified = True
        item = {"record": record, "raw_snapshot_verified": verified, "source": source, "observed_at": row["observed_at"],
                "raw_sha256": row["raw_sha256"], "acquisition": row["acquisition"]}
        symbol = row['symbol']
        previous = last_observation.get(symbol)
        if previous and observed == timestamp(previous['observed_at']) and item != previous:
            raise ValueError("conflicting market revisions at the same instant")
        last_observation[symbol] = item
        # Keep every retrieval as evidence. Re-fetching a superseded version cannot reinstate it.
        version = observation_version(item)
        current = latest.get(symbol)
        if legacy_latest or version not in seen_versions[symbol] or observation_version(current) == version:
            latest[symbol] = item
            if archived_times and archived_times.get((symbol, trade_date)) == item['observed_at']:
                archived[symbol] = item
            if symbol in bases:
                bases[symbol].append(item)
        seen_versions[symbol].add(version)
    if require_all and set(latest) != set(symbols):
        raise ValueError("market coverage missing at known_at: " + ",".join(sorted(set(symbols)-set(latest))))
    # A backfilled retrieval can stand in for an archived one only when
    # both raw and normalized versions match. Keep all notice targets intact.
    for symbol, original in archived.items():
        if observation_version(original) == observation_version(latest[symbol]):
            latest[symbol] = original
    for symbol, originals in bases.items():
        latest[symbol] = resolve(notices[symbol], originals, latest.get(symbol),
                                 feed=feed, symbol=symbol, day=trade_date, cutoff=cutoff,
                                 snapshot_dir=snapshot_dir, budget=budget, history=notice_history)
    return [latest[symbol] for symbol in sorted(latest) if latest[symbol] is not None]


NOTICE_FIELDS = ('notice_sha256', 'recorded_at', 'available_at', 'source_available_at')


def observation_report(item):
    return {'source_id': item['source']['source_id'], 'symbol': item['record']['symbol'],
            'trade_date': item['record']['trade_date'], 'observed_at': item['observed_at'],
            'raw_sha256': item['raw_sha256'], 'acquisition': item['acquisition'],
            'raw_snapshot_verified': item['raw_snapshot_verified'],
            **{k: item[k] for k in NOTICE_FIELDS if k in item}}


def price_node(item):
    record, source = item['record'], item['source']
    return {**record, **observation_report(item),
            'id': f"market:{source['source_id']}:{record['symbol']}:{record['trade_date']}",
            'type': 'market_price', 'label': f"{record['symbol']} {record['trade_date']} 盤後行情",
            'source_url': source['dataset_url'], 'license_url': source['license_url'],
            'attribution': source['attribution'], 'available_at': item.get('available_at', item['observed_at']),
            'description': '盤後數值觀察；未還原價格，非語意分數或投資訊號。'}


def attach_prices(conn, observations: list[dict]) -> int:
    """Attach facts to existing stock nodes. Caller owns the SQLite transaction."""
    for item in observations:
        record, source = item["record"], item["source"]
        sid = "TW:" + record["symbol"]
        if conn.execute("SELECT 1 FROM stocks WHERE stock_id=?", (sid,)).fetchone() is None:
            raise ValueError("market stock is absent from research input: " + sid)
        conn.execute("INSERT INTO sources VALUES(?,?,?,?) ON CONFLICT(source_id) DO UPDATE SET provider=excluded.provider,url=excluded.url,license_type=excluded.license_type",
                     (source["source_id"], source["provider"], source["dataset_url"], source["license"]))
        props = price_node(item)
        node_id = props.pop('id')
        upsert_node(conn, node_id, props.pop('type'), props.pop('label'), stock_id=sid, props=props)
        upsert_edge(conn, "stock:" + sid, node_id, "has_market_price", "observed_official_daily_price")
    return len(observations)
