"""Append and replay private, manually reviewed exchange notices for one daily quote."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import re
import sqlite3
from urllib.parse import urlsplit

from .dates import iso_date, timestamp
from .market_prices import MAX_BYTES, _atomic, _target, normalize, source_info, record_sha256
from .market_units import DEFINITION_KEYS, VERSION as UNIT_VERSION, field_scopes, review_definition, source_endpoint
from .news_index import news_url
from .research_history import canonical, strict_json, utc_now
from .safety import exclusive_lock

TABLE = """CREATE TABLE IF NOT EXISTS market_price_notices (
    source_id TEXT NOT NULL, symbol TEXT NOT NULL, trade_date TEXT NOT NULL,
    sequence INTEGER NOT NULL, entry_json TEXT NOT NULL,
    PRIMARY KEY(source_id, symbol, trade_date, sequence))"""
MAX_NOTICE_BYTES = 64 * 1024
MAX_ENTRIES = 256
FIELDS = {'schema_version', 'action', 'market', 'source_id', 'symbol', 'trade_date',
          'published_at', 'observed_at', 'effective_at', 'target_raw_sha256', 'target_record_sha256',
          'parent_notice_sha256', 'replacement_raw_sha256', 'evidence_url', 'evidence_sha256', 'locator'}


def quote_definition(record):
    return {**{key: record.get(key) for key in DEFINITION_KEYS}, 'field_scopes': field_scopes(record)}


def digest(body):
    return hashlib.sha256(body).hexdigest()


def read_bytes(path, limit, budget=None):
    path = _target(path)
    if budget:
        body = budget.read_raw(path, limit)
    else:
        with path.open('rb') as stream:
            body = stream.read(limit + 1)
    if not body or len(body) > limit:
        raise ValueError('market notice file empty or over byte budget')
    return body


def validate_notice(notice, feed, symbol, day):
    source = source_info(feed)
    if (not isinstance(notice, dict) or set(notice) - {'replacement_unit_review'} != FIELDS
            or notice['schema_version'] != 'market-notice-1.0'
            or (notice['source_id'], notice['market'], notice['symbol'], notice['trade_date'])
            != (source['source_id'], feed, symbol, day)):
        raise ValueError('market notice differs from requested source, market, symbol or day')
    iso_date(day)
    if 'replacement_unit_review' in notice and not isinstance(notice['replacement_unit_review'], dict):
        raise ValueError('invalid replacement unit review')
    if notice['action'] not in ('correct', 'withdraw', 'republish'):
        raise ValueError('unsupported market notice action')
    for key in ('evidence_sha256', 'target_raw_sha256', 'target_record_sha256', 'parent_notice_sha256', 'replacement_raw_sha256'):
        value = notice[key]
        if key == 'parent_notice_sha256' and value is None:
            continue
        if key == 'replacement_raw_sha256' and notice['action'] == 'withdraw':
            if value is not None or 'replacement_unit_review' in notice:
                raise ValueError('withdrawal cannot include a replacement')
            continue
        if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
            raise ValueError('invalid market notice checksum')
    if notice['evidence_sha256'] in (notice['target_raw_sha256'], notice['replacement_raw_sha256']):
        raise ValueError('market notice evidence must identify a distinct source notice')
    if news_url(notice['evidence_url']):
        raise ValueError('news cannot support a market notice')
    source_endpoint(notice['evidence_url'])
    url = urlsplit(notice['evidence_url'])
    if (url.scheme != 'https' or url.netloc != urlsplit(source['resource_url']).netloc
            or not url.path.strip('/') or not isinstance(notice['locator'], str)
            or not 1 <= len(notice['locator'].strip()) <= 2000):
        raise ValueError('notice requires reviewed exchange origin and evidence locator')
    if timestamp(notice['published_at']) > timestamp(notice['observed_at']):
        raise ValueError('market notice observed before publication')
    timestamp(notice['effective_at'])


def entries_for(conn, source_id, symbol, day, budget=None):
    kind = conn.execute("SELECT type FROM sqlite_master WHERE name='market_price_notices'").fetchone()
    if kind is None:
        return []
    if kind[0] != 'table':
        raise ValueError('invalid market notice table')
    sql = """SELECT length(CAST(entry_json AS BLOB)), substr(CAST(entry_json AS BLOB),1,?)
             FROM market_price_notices WHERE source_id=? AND symbol=? AND trade_date=?
             ORDER BY sequence LIMIT ?"""
    entries = []
    for size, body in conn.execute(sql, (MAX_NOTICE_BYTES, source_id, symbol, day, MAX_ENTRIES+1)):
        if size > MAX_NOTICE_BYTES or len(entries) >= MAX_ENTRIES:
            raise ValueError('market notice history exceeds budget')
        if budget:
            budget.consume('record_bytes', size)
            budget.consume('rows', 1)
        entries.append(strict_json(body))
    return entries


def activation(entry):
    notice = entry['notice']
    return max(timestamp(entry['recorded_at']), timestamp(notice['effective_at']),
               timestamp(notice['observed_at']))


def check_chain_files(entries):
    """Within a quote's notice chain, evidence and daily CSVs have distinct roles."""
    evidence, quotes = set(), set()
    for entry in entries:
        notice = entry['notice']
        key = (notice['source_id'], notice['symbol'], notice['trade_date'])
        evidence.add((*key, notice['evidence_sha256']))
        quotes.add((*key, notice['target_raw_sha256']))
        if notice['replacement_raw_sha256']:
            quotes.add((*key, notice['replacement_raw_sha256']))
    if not evidence.isdisjoint(quotes):
        raise ValueError('market notice evidence must identify a distinct source notice')


def check_transition(entry, prior):
    notice = entry['notice']
    if digest(canonical(notice)) != entry['notice_sha256']:
        raise ValueError('market notice manifest checksum mismatch')
    if not re.fullmatch(r'[0-9a-f]{64}', entry['base_record_sha256']):
        raise ValueError('invalid market notice original record checksum')
    if notice['action'] == 'withdraw':
        if entry['replacement_record_sha256'] is not None:
            raise ValueError('withdrawn notice has a replacement record')
    elif not re.fullmatch(r'[0-9a-f]{64}', entry['replacement_record_sha256']):
        raise ValueError('invalid market notice replacement record checksum')
    if timestamp(notice['observed_at']) > timestamp(entry['recorded_at']):
        raise ValueError('market notice observation is later than registration')
    if (set(entry['definition']) != {*DEFINITION_KEYS, 'field_scopes'}
            or timestamp(entry['base_observed_at']) > timestamp(notice['observed_at'])):
        raise ValueError('invalid market notice target definition or time')
    if notice['action'] != 'withdraw':
        if 'replacement_unit_review' in notice:
            try:
                definition = review_definition(notice['replacement_unit_review'], notice['source_id'],
                                               notice['replacement_raw_sha256'], symbol=notice['symbol'],
                                               trade_date=notice['trade_date'], observed_at=notice['observed_at'])
            except ValueError as exc:
                raise ValueError('market notice replacement unit review mismatch') from exc
            if quote_definition(definition) != entry['definition']:
                raise ValueError('market notice replacement definition mismatch')
        elif entry['definition']['normalization_version'] == UNIT_VERSION:
            raise ValueError('market notice missing replacement unit review')
    expected_parent = prior['notice_sha256'] if prior else None
    if notice['parent_notice_sha256'] != expected_parent:
        raise ValueError('market notice parent mismatch')
    if bool(prior and prior['notice']['action'] == 'withdraw') != (notice['action'] == 'republish'):
        raise ValueError('market notice incompatible with withdrawn state')
    if not prior and entry['base_record_sha256'] != notice['target_record_sha256']:
        raise ValueError('market notice target record mismatch')
    if prior:
        previous = prior['notice']
        if ((previous['replacement_raw_sha256'] or previous['target_raw_sha256']) != notice['target_raw_sha256']
                or entry['definition'] != prior['definition'] or entry['base_observed_at'] != prior['base_observed_at']
                or entry['base_record_sha256'] != prior['base_record_sha256']
                or notice['target_record_sha256'] != (prior['replacement_record_sha256'] or previous['target_record_sha256'])):
            raise ValueError('market notice target or definition mismatch')
        if (timestamp(previous['published_at']) >= timestamp(notice['published_at'])
                or timestamp(previous['observed_at']) > timestamp(notice['observed_at'])
                or timestamp(prior['recorded_at']) > timestamp(entry['recorded_at'])
                or activation(prior) > activation(entry)):
            raise ValueError('conflicting market notice chronology')


def replacement_record(body, notice, definition):
    if digest(body) != notice['replacement_raw_sha256']:
        raise ValueError('market notice replacement checksum mismatch')
    record = normalize(body, notice['market'], [notice['symbol']], notice['trade_date'],
                       notice['observed_at'], unit_review=notice.get('replacement_unit_review'))['records'][0]
    if quote_definition(record) != definition:
        raise ValueError('market notice replacement definition mismatch')
    return record


def register(args):
    from .market_graph import HistoryBudget, check_daily_limit, observation_version, read_snapshot_prices
    if len(args.symbols) != 1 or not args.notice_evidence or args.unit_review:
        raise ValueError('a notice needs one symbol, an evidence file and any unit review in its manifest')
    symbol, day = args.symbols[0], args.expected_date
    body = read_bytes(args.notice, MAX_NOTICE_BYTES)
    try:
        notice = strict_json(body)
    except RecursionError as exc:
        raise ValueError('market notice exceeds JSON nesting limit') from exc
    validate_notice(notice, args.market, symbol, day)
    if bool(args.input) != (notice['action'] != 'withdraw'):
        raise ValueError('market notice replacement file required only for correct and republish')
    db, root = _target(args.db), _target(args.output)
    origin = root / notice['source_id']
    checksum = digest(canonical(notice))
    with (exclusive_lock(root), exclusive_lock(db),
          closing(sqlite3.connect(db.as_uri()+'?mode=rw', uri=True)) as conn, conn):
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA trusted_schema=OFF')
        conn.execute('BEGIN IMMEDIATE')
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='market_price_observations' AND type='table'").fetchone():
            raise ValueError("original price table is missing")
        conn.execute(TABLE)
        entries = entries_for(conn, notice['source_id'], symbol, day)
        existing = next((e for e in entries if e['notice_sha256'] == checksum), None)
        replay_budget = HistoryBudget()
        input_budget = None if existing else replay_budget
        evidence = read_bytes(args.notice_evidence, MAX_BYTES, input_budget)
        if digest(evidence) != notice['evidence_sha256']:
            raise ValueError('market notice evidence checksum mismatch')
        replacement = read_bytes(args.input, MAX_BYTES, input_budget) if args.input else None
        recorded_at = utc_now()
        conn.set_progress_handler(replay_budget.progress, 1000)
        current = read_snapshot_prices(conn, args.market, [symbol], day, recorded_at, root, budget=replay_budget)
        # Research also scans the ordinary observation rows to discover eligible dates.
        ordinary_rows, = conn.execute(
            'SELECT count(*) FROM market_price_observations WHERE source_id=? AND symbol=? AND trade_date=?',
            (notice['source_id'], symbol, day)).fetchone()
        replay_budget.consume('rows', ordinary_rows)
        if existing:
            if replacement is not None:
                replacement_record(replacement, notice, existing['definition'])
            return existing
        check_daily_limit(ordinary_rows + len(entries) + 1)
        if len(entries) >= MAX_ENTRIES:
            raise ValueError('market notice history exceeds budget')
        prior = entries[-1] if entries else None
        if prior:
            definition, base_observed = prior['definition'], prior['base_observed_at']
            base_sha = prior['base_record_sha256']
        else:
            base = current[0]
            target = (notice['target_raw_sha256'], notice['target_record_sha256'])
            if observation_version(base) != target:
                raise ValueError('market notice target is stale or unknown')
            if timestamp(base['observed_at']) > timestamp(notice['observed_at']):
                base, = read_snapshot_prices(conn, args.market, [symbol], day, notice['observed_at'], root,
                                    budget=replay_budget)
                if observation_version(base) != target:
                    raise ValueError('market notice target is stale or unknown at observation')
            definition = quote_definition(base['record'])
            base_observed = base['observed_at']
            base_sha = notice['target_record_sha256']
        new_record = replacement_record(replacement, notice, definition) if replacement is not None else None
        entry = dict(notice=notice, notice_sha256=checksum, recorded_at=recorded_at,
                     definition=definition, base_observed_at=base_observed, base_record_sha256=base_sha,
                     replacement_record_sha256=record_sha256(new_record) if new_record is not None else None)
        check_transition(entry, prior)
        check_chain_files([*entries, entry])
        encoded = canonical(entry)
        if len(encoded) > MAX_NOTICE_BYTES:
            raise ValueError('market notice exceeds byte budget')
        replay_budget.consume('rows', 1)
        replay_budget.consume('record_bytes', len(encoded))
        files = [(origin/'notices'/(notice['evidence_sha256']+'.bin'), evidence)]
        if replacement is not None:
            files.append((origin/(notice['replacement_raw_sha256']+'.csv'), replacement))
        for path, body in files:
            path = _target(path)
            if path.exists():
                if read_bytes(path, MAX_BYTES, replay_budget) != body:
                    raise ValueError('immutable market notice file changed')
            else:
                _atomic(path, body)
        conn.execute('INSERT INTO market_price_notices VALUES(?,?,?,?,?)',
                     (notice['source_id'], symbol, day, len(entries)+1, encoded.decode()))
        return entry


def target_at(bases, notice, instant):
    from .market_graph import observation_version
    cutoff = timestamp(instant)
    selected = next((item for item in reversed(bases) if timestamp(item['observed_at']) <= cutoff), None)
    if not selected or observation_version(selected) != (notice['target_raw_sha256'], notice['target_record_sha256']):
        raise ValueError('market notice target is stale or unknown')
    return selected


def check_ordinary_import(conn, key, root):
    """Roll back an ordinary import if it would invalidate a registered target."""
    from .market_graph import HistoryBudget, read_snapshot_prices
    source, symbol, day, _ = key
    last = conn.execute("""SELECT substr(CAST(entry_json AS BLOB),1,?) FROM market_price_notices
                            WHERE source_id=? AND symbol=? AND trade_date=? ORDER BY sequence DESC LIMIT 1""",
                         (MAX_NOTICE_BYTES + 1, source, symbol, day)).fetchone()
    if not last:
        return
    if len(last[0]) > MAX_NOTICE_BYTES:
        raise ValueError("market notice history exceeds budget")
    latest = strict_json(last[0])
    # Validate the whole saved day, including later retrievals, even for an old import.
    cutoff = datetime.max.replace(tzinfo=timezone.utc).isoformat()
    factory = conn.row_factory
    try:
        conn.row_factory = sqlite3.Row
        read_snapshot_prices(conn, latest['notice']['market'], [symbol], day, cutoff,
                             root, budget=HistoryBudget())
    finally:
        conn.row_factory = factory


def resolve(entries, bases, latest, *, feed, symbol, day, cutoff, snapshot_dir, budget, history):
    prior = None
    for entry in entries:
        if timestamp(entry['recorded_at']) > cutoff:
            continue
        notice = entry['notice']
        validate_notice(notice, feed, symbol, day)
        check_transition(entry, prior)
        if snapshot_dir is None:
            raise ValueError('market notice replay requires original snapshots')
        origin = _target(snapshot_dir)/notice['source_id']
        evidence = read_bytes(origin/'notices'/(notice['evidence_sha256']+'.bin'), MAX_BYTES, budget)
        if digest(evidence) != notice['evidence_sha256']:
            raise ValueError('market notice evidence checksum mismatch')
        if prior is None:
            target_at(bases, notice, notice['observed_at'])
            target_at(bases, notice, entry['recorded_at'])
            base = target_at(bases, notice, entry['base_observed_at'])
            if (base['observed_at'] != entry['base_observed_at']
                    or quote_definition(base['record']) != entry['definition']):
                raise ValueError('market notice original observation or definition missing')
            if history is not None and activation(entry) > cutoff and latest != base:
                entry = {**entry, 'pending_observation': {
                    'observed_at': latest['observed_at'], 'raw_sha256': latest['raw_sha256'],
                    'record_sha256': record_sha256(latest['record']),
                    'acquisition': latest['acquisition']}}
        record = None
        if notice['replacement_raw_sha256']:
            raw = read_bytes(origin/(notice['replacement_raw_sha256']+'.csv'), MAX_BYTES, budget)
            record = replacement_record(raw, notice, entry['definition'])
            if record_sha256(record) != entry['replacement_record_sha256']:
                raise ValueError('market notice replacement record mismatch')
        if history is not None:
            history.append(entry)
        if activation(entry) <= cutoff:
            latest = None if record is None else {
                'record': record, 'raw_snapshot_verified': True, 'source': source_info(feed),
                'observed_at': notice['observed_at'], 'recorded_at': entry['recorded_at'],
                'available_at': activation(entry).isoformat(timespec='microseconds'),
                'notice_sha256': entry['notice_sha256'], 'source_available_at': notice['published_at'],
                'raw_sha256': notice['replacement_raw_sha256'], 'acquisition': 'local_file_unverified'}
        prior = entry
    visible = [entry for entry in entries if timestamp(entry['recorded_at']) <= cutoff]
    check_chain_files(visible)
    if latest and visible:
        # Only for the private quote reader and reconciliation, never the display graph.
        fields = ('evidence_sha256', 'evidence_url', 'target_raw_sha256', 'replacement_raw_sha256')
        latest['notice_sources'] = [{k: entry['notice'][k] for k in fields} for entry in visible]
    return latest


def active_heads(entries, cutoff):
    heads = {}
    for entry in entries:
        n = entry['notice']
        if activation(entry) <= cutoff:
            heads[n['symbol'], n['trade_date']] = entry
    return heads


def notice_statuses(history, cutoff):
    """Describe each notice in a replay-ordered history known at cutoff."""
    heads = active_heads(history, cutoff)
    for entry in history:
        n = entry['notice']
        if activation(entry) > cutoff:
            status = 'pending_effective'
        elif heads[n['symbol'], n['trade_date']] is not entry:
            status = 'superseded'
        else:
            status = 'withdrawn' if n['action'] == 'withdraw' else 'active'
        yield entry, status


def withdrawn_stocks(entries, day, cutoff):
    return {'TW:' + symbol for (symbol, trade_date), entry in active_heads(entries, cutoff).items()
            if trade_date == day and entry['notice']['action'] == 'withdraw'}


def audit_entries(entries, facts, scope, cutoff, record_digests):
    feed = scope['market']['market']
    market_facts = {(f['symbol'], f['trade_date']): f for f in facts if f['kind'] == 'market_price'}
    previous, originals = {}, {}
    for entry in entries:
        notice = entry['notice']
        key = symbol, day = notice['symbol'], notice['trade_date']
        if ('TW:'+symbol not in scope['stock_ids'] or day > scope['market']['trade_date']
                or timestamp(entry['recorded_at']) > cutoff):
            raise ValueError('market notice outside archived scope')
        validate_notice(notice, feed, symbol, day)
        check_transition(entry, previous.get(key))
        previous[key] = entry
        originals.setdefault(key, entry)
    check_chain_files(entries)
    active = active_heads(entries, cutoff)
    for key, first in originals.items():
        head = active.get(key)
        fact = market_facts.get(key)
        if head is None:
            if not fact or 'notice_sha256' in fact:
                raise ValueError('pending market notice lacks ordinary fact')
            if 'pending_observation' in first:
                expected = {'observed_at': fact['observed_at'], 'raw_sha256': fact['raw_sha256'],
                            'record_sha256': record_digests[key], 'acquisition': fact['acquisition']}
                if (expected != first['pending_observation']
                        or timestamp(fact['observed_at']) <= timestamp(first['base_observed_at'])):
                    raise ValueError('pending market notice ordinary observation differs from fact')
                continue
            if (fact['raw_sha256'] != first['notice']['target_raw_sha256']
                    or fact['observed_at'] != first['base_observed_at']
                    or record_digests[key] != first['base_record_sha256']):
                raise ValueError('pending market notice target differs from fact')
        elif head['notice']['action'] == 'withdraw':
            if fact:
                raise ValueError('withdrawn market fact still present')
            continue
        else:
            notice = head['notice']
            if (not fact or fact['acquisition'] != 'local_file_unverified'
                    or fact.get('notice_sha256') != head['notice_sha256']
                    or canonical(fact.get('unit_review')) != canonical(notice.get('replacement_unit_review'))
                    or record_digests[key] != head['replacement_record_sha256']
                    or fact['raw_sha256'] != notice['replacement_raw_sha256']
                    or fact['observed_at'] != notice['observed_at'] or fact['recorded_at'] != head['recorded_at']
                    or fact['source_available_at'] != notice['published_at']
                    or timestamp(fact['available_at']) != activation(head)):
                raise ValueError('active market notice differs from archived fact')
        if quote_definition(fact) != first['definition']:
            raise ValueError('market notice definition differs from archived fact')
    for key, fact in market_facts.items():
        if 'notice_sha256' in fact and key not in active:
            raise ValueError('unresolved archived market notice')


def inspect_prices(args):
    from .dates import analysis_cutoff
    from .market_graph import HistoryBudget, read_prices
    cutoff = analysis_cutoff(args.known_at)
    history = []
    observations = read_prices(args.db, args.market, args.symbols, args.expected_date, args.known_at,
                               args.output, budget=HistoryBudget(), notice_history=history)
    for item in observations:
        item['record_sha256'] = record_sha256(item['record'])
    for entry, status in notice_statuses(history, cutoff):
        entry['status'] = status
    return {'known_at': args.known_at, 'notices': history, 'observations': observations}


def audit_bundle_prices(items, trade_date, report, graphs, alerts):
    """Rebuild exported price evidence from the audited, unpruned market records."""
    from .alerts import price_window, price_checks
    from .market_graph import observation_report, price_node
    selected = {symbol: item for (symbol, day), item in items.items() if day == trade_date}
    expected = [observation_report(item) for _, item in sorted(selected.items())]
    missing = sum(bool(item['record']['missing_price_fields']) for item in selected.values())
    if (type(report['counts']['market_missing_OHLC']) is not int or report['counts']['market_missing_OHLC'] != missing
            or canonical(report.get('market_observations')) != canonical(expected)
            or type(report['counts']['market_nodes']) is not int or report['counts']['market_nodes'] != len(expected)):
        raise ValueError('market notice selected observation report mismatch')
    if alerts:
        rules = report['research_alerts']['config']
        history = price_window(items.values(), graphs, trade_date, rules)
    for sid, graph in graphs.items():
        symbol = sid[3:]
        for node in graph['nodes']:
            if node['type'] == 'market_price' or node['id'].startswith('market:'):
                if symbol not in selected or canonical(node) != canonical(price_node(selected[symbol])):
                    raise ValueError('market notice graph observation mismatch')
        if not alerts:
            continue
        checks = alerts['stocks'][sid]['categories']['price_volume']
        saved = [{k: v for k, v in check.items() if k != 'id'} for check in checks]
        rebuilt = price_checks(history[sid], sid, trade_date, timestamp(report['known_at']), rules)
        if canonical(saved) != canonical(rebuilt):
            raise ValueError('market notice reminder evidence mismatch')
