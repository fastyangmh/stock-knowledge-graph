"""Resolve portable archive references using the restored research readers."""
from collections import defaultdict
from contextlib import closing
from pathlib import Path
import hashlib
import sqlite3

from .announcement_evidence import ANNOUNCEMENTS, announcement_receipt
from .bundle_audit import catalog
from .chip_evidence import CATALOG_IDS, chip_receipt
from .margin_import import LISTED
from .news_index import CATALOGS as NEWS_CATALOGS, NewsIndexes, check_market_evidence, check_notice_evidence, exclude_news_references, validate_news
from .industry_evidence import INDUSTRIES, industry_receipt
from .offline_receipt import response_name
from .dates import analysis_cutoff, timestamp
from .event_study import replay_report
from .market_graph import HistoryBudget, market_snapshot, read_prices, read_snapshot_prices
from .market_prices import FEEDS, encode_json, source_info
from .research_facts import build_facts, load_market_history
from .research_history import MAX_INPUT_BYTES, MAX_REPLAY_BYTES, MAX_REPLAY_SNAPSHOTS, canonical, matches_reobserved_revision, replay, strict_json
from .storage_references import bundle_requirements, objects, references


def read_json(path):
    with path.open("rb") as stream:
        return strict_json(stream.read(MAX_INPUT_BYTES + 1))


def relative_target(owner, value):
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or path.as_posix() != value or not path.parts:
        raise ValueError("unsafe recorded evidence path")
    return (Path(owner).parent / path).as_posix()


def digest(body):
    return hashlib.sha256(body).hexdigest()


def read_database(path):
    conn = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    conn.execute("PRAGMA trusted_schema=OFF")
    conn.execute("PRAGMA query_only=ON")
    if conn.execute("PRAGMA journal_mode").fetchone()[0] != "delete" or conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        conn.close()
        raise ValueError("archived SQLite integrity check failed")
    return conn


OFFLINE_CATALOGS = {**CATALOG_IDS, **ANNOUNCEMENTS, **INDUSTRIES, **NEWS_CATALOGS}


class References:
    def __init__(self, files):
        self.by_digest = defaultdict(list)
        self.rows = set()
        for entry in files:
            self.by_digest[entry["sha256"]].append(entry)

    def record(self, owner, field, sha, target):
        self.rows.add((owner, field, sha, target))

    def require_file(self, owner, field, sha, classes, *, size=None, path=None):
        for entry in self.by_digest.get(sha, []):
            if (entry["class"] in classes and (size is None or size == entry["bytes"])
                    and (path is None or path == entry["path"])):
                self.record(owner, field, sha, entry["path"])
                return entry["path"]
        raise ValueError(f"missing original bytes for {field} in {owner}")

    def require_capture(self, owner, metadata):
        """An offline importer must be able to resolve a response beside its receipt."""
        sha = metadata["acquisition_sha256"]
        receipt, = metadata["source_snapshots"]
        filename = response_name(OFFLINE_CATALOGS[receipt["dataset_id"]])
        responses = {entry["path"] for entry in self.by_digest.get(receipt["sha256"], [])
                     if entry["class"] == "raw" and entry["bytes"] == receipt["bytes"]}
        for entry in self.by_digest.get(sha, []):
            sibling = str(Path(entry["path"]).with_name(filename))
            if entry["class"] == "raw" and sibling in responses:
                self.record(owner, "acquisition_sha256", sha, entry["path"])
                self.record(owner, "source_snapshot", receipt["sha256"], sibling)
                return
        raise ValueError(f"missing paired offline receipt and response in {owner}")

    def require_margin_history(self, root, owner, references):
        """Require the original crawler batch, even for a partial selection."""
        from .listed_margin_date import history_report, reference_name
        from .offline_receipt import MAX_RECEIPT
        sha = next(iter(references.values()))['history_batch_sha256']
        for entry in self.by_digest.get(sha, []):
            path = Path(entry['path'])
            if entry['class'] != 'raw' or path.name != 'report.json' or entry['bytes'] > MAX_RECEIPT:
                continue
            records = history_report((root/path).read_bytes())
            for symbol, reference in references.items():
                if canonical(records.get(reference_name(symbol))) != canonical(reference['receipt']):
                    raise ValueError('history receipt differs from original batch')
            if all(any(item['class'] == 'raw' and item['path'] == (path.parent/name).as_posix()
                       and item['bytes'] == record['bytes'] for item in self.by_digest.get(record['sha256'], []))
                   for name, record in records.items()):
                self.record(owner, 'history_report', sha, path.as_posix())
                for name, record in records.items():
                    self.record(owner, 'history_response', record['sha256'], (path.parent/name).as_posix())
                return
        raise ValueError('missing paired margin history report and responses')

    def report(self):
        return [dict(owner=o, field=f, sha256=s, target=t) for o, f, s, t in sorted(self.rows)]


def ledger_sources(root, conn, refs):
    sizes = conn.execute("SELECT length(CAST(payload_json AS BLOB)) FROM research_snapshots LIMIT ?",
                         (MAX_REPLAY_SNAPSHOTS + 1,))
    total = 0
    for count, (size,) in enumerate(sizes, 1):
        total += size
        if size > MAX_INPUT_BYTES or count > MAX_REPLAY_SNAPSHOTS or total > MAX_REPLAY_BYTES:
            raise ValueError("ledger exceeds supported replay budget")
    snapshots = {}
    news = NewsIndexes()
    first_stock = first_news = None
    for sha, observed, recorded, text in conn.execute(
            "SELECT sha256, observed_at, recorded_at, payload_json FROM research_snapshots"):
        body = text.encode("utf-8")
        if digest(body) != sha:
            raise ValueError("ledger snapshot checksum mismatch")
        payload = strict_json(body)
        owner = f"ledger.db#{sha}"
        meta = payload["metadata"]
        is_news = validate_news(payload)
        registered = timestamp(recorded)
        if is_news:
            received = timestamp(meta['observed_at'])
            if observed != received.isoformat(timespec='microseconds') or received > analysis_cutoff(recorded):
                raise ValueError('news ledger time differs from acquisition or registration')
            first_news = min(first_news or registered, registered)
        elif payload.get('stocks') and 'source_revision' not in payload:
            first_stock = min(first_stock or registered, registered)
        news.check(payload, sha, observed)
        if (is_news or chip_receipt(payload)
                or announcement_receipt(payload, conn) or industry_receipt(payload)):
            refs.require_capture(owner, meta)
            if not is_news and meta.get('adapter_version') == LISTED.version:
                refs.require_margin_history(root, owner, payload['date_references'])
        else:
            for entry in meta.get("source_snapshots", []):
                refs.require_file(owner, "source_snapshot", entry["sha256"], {"raw"}, size=entry.get("bytes"))
        for field in ("review_sha256", "note_sha256"):
            if field in meta:
                refs.require_file(owner, field, meta[field], {"raw"})
        if "unit_evidence_sha256" in meta:
            receipt = refs.require_file(owner, "unit_evidence_sha256", meta["unit_evidence_sha256"], {"raw"})
            evidence = read_json(root / receipt)
            if evidence.get("schema_version") != "financial-unit-evidence-1.0":
                raise ValueError("unknown financial unit evidence")
            for decision in evidence["decisions"]:
                refs.require_file(receipt, "raw_snapshot_sha256", decision["raw_snapshot_sha256"], {"raw"})
                for document in decision["references"]:
                    target = relative_target(receipt, document["path"])
                    refs.require_file(receipt, "reference_sha256", document["sha256"], {"raw"}, path=target)
        snapshots[sha] = (observed, recorded)
    if first_news and (not first_stock or first_news < first_stock):
        raise ValueError('news predates all registered stock history')
    return snapshots, news.news_hashes()


def observation_key(source_id, market, symbol, day, observed, raw, record, source, acquisition):
    return digest(canonical([source_id, market, symbol, day, observed, raw, record, source, acquisition]))


def price_receipt(root, member, refs, observations):
    owner = member["path"]
    document = read_json(root / owner)
    path = relative_target("prices/index", document["snapshot_path"])
    raw = document["raw_sha256"]
    early_latest = (Path(owner).match("latest-*.json") and "receipt_path" not in document
                    and "profile" not in document and "bytes" not in document)
    size = None if early_latest else document["bytes"]
    refs.require_file(owner, "raw_sha256", raw, {"price_snapshot"}, path=path, size=size)
    if Path(owner).parent == Path("prices/receipts"):
        if Path(owner).name != member["sha256"] + ".json":
            raise ValueError("price receipt checksum mismatch")
    elif not early_latest and ("receipt_path" in document or "profile_complete" in document["profile"]):
        receipt = relative_target(owner, document.pop("receipt_path"))
        document.pop("inserted_observations")
        checksum = digest(encode_json(document))
        if receipt != f"prices/receipts/{checksum}.json":
            raise ValueError("price receipt differs from latest")
        refs.require_file(owner, "receipt_path", checksum, {"price_snapshot"}, path=receipt)
        return
    # Pre-receipt latest reports can attest only the observations they actually list.
    for record in document["records"]:
        source = document["source"]
        key = observation_key(source["source_id"], source["market"], record["symbol"], record["trade_date"],
                              document["observed_at"], raw, record, source, document["acquisition"])
        observations[key] = member["sha256"], owner


def check_receipts(root, files, refs):
    observations = {}
    for member in files:
        owner = member["path"]
        kind, name = member["class"], Path(owner).name
        if kind not in ("raw", "price_snapshot"):
            continue
        if name == "retrieval_manifest.json" or (name.startswith("retrieval-") and name.endswith(".json")):
            document = read_json(root / owner)
            entries = list(document["datasets"])
            failure = document.get("failure")
            if failure:
                captured = failure.get("captured_sha256")
                whole = failure.get("sha256")
                if failure.get("path") is None:
                    if any(value is not None for value in (whole, captured, failure.get("bytes"), failure.get("body_truncated"))):
                        raise ValueError("missing path for captured response")
                else:
                    truncated = failure.get("body_truncated", False)
                    if (type(truncated) is not bool or type(failure.get("bytes")) is not int or
                            (truncated and (whole is not None or not captured)) or
                            (not truncated and (not whole or captured not in (None, whole)))):
                        raise ValueError("inconsistent failure capture receipt")
                    refs.require_file(owner, "captured_sha256" if truncated else "receipt_sha256",
                                      captured if truncated else whole, {kind},
                                      path=relative_target(owner, failure["path"]), size=failure["bytes"])
            for entry in entries:
                path = relative_target(owner, entry["path"])
                refs.require_file(owner, "receipt_sha256", entry["sha256"], {kind}, path=path, size=entry["bytes"])
        elif kind == "price_snapshot" and (Path(owner).parent == Path("prices/receipts")
                                           or Path(owner).match("latest-*.json")):
            price_receipt(root, member, refs, observations)
    return observations


def notice_sources(conn, root, refs, news_hashes):
    """Check even chains that postdate the newest saved research."""
    from .research_history import utc_now
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='market_price_notices'").fetchone():
        return
    cutoff = utc_now()
    feeds = {source_info(feed)["source_id"]: feed for feed in FEEDS}
    sql = """SELECT source_id,symbol,trade_date,count(*) FROM market_price_notices
             GROUP BY source_id,symbol,trade_date"""
    for source, symbol, day, count in conn.execute(sql):
        history = []
        read_prices(root / "prices.db", feeds[source], [symbol], day, cutoff, root / "prices",
                    budget=HistoryBudget(), notice_history=history)
        check_notice_evidence(history, news_hashes)
        if len(history) != count:
            raise ValueError("unresolved market notice")
        prefix = f"prices/{source}"
        for entry in history:
            notice = entry["notice"]
            evidence = notice["evidence_sha256"]
            refs.require_file("prices.db", "evidence_sha256", evidence, {"price_snapshot"},
                              path=f"{prefix}/notices/{evidence}.bin")
            replacement = notice["replacement_raw_sha256"]
            if replacement:
                refs.require_file("prices.db", "replacement_raw_sha256", replacement, {"price_snapshot"},
                                  path=f"{prefix}/{replacement}.csv")
            for proof in notice.get("replacement_unit_review", {}).get("evidence", []):
                refs.require_file("prices.db", "unit_evidence_sha256", proof["sha256"], {"raw", "price_snapshot"})


def price_sources(root, refs, observations, news_hashes):
    with closing(read_database(root / "prices.db")) as conn:
        notice_sources(conn, root, refs, news_hashes)
        rows = conn.execute("SELECT source_id, market, symbol, trade_date, observed_at, raw_sha256, record_json, "
                            "source_json, acquisition "
                            "FROM market_price_observations")
        for source, market, symbol, trade_date, observed, sha, text, source_json, acquisition in rows:
            refs.require_file("prices.db", "raw_sha256", sha, {"price_snapshot"}, path=f"prices/{source}/{sha}.csv")
            record = strict_json(text.encode())
            provenance = strict_json(source_json.encode())
            check_market_evidence(record, provenance, sha, news_hashes)
            key = observation_key(source, market, symbol, trade_date, observed, sha, record, provenance, acquisition)
            if key not in observations:
                raise ValueError("price observation lacks matching receipt or legacy report")
            refs.record("prices.db", "receipt_sha256", *observations[key])
            for proof in record.get("unit_review", {}).get("evidence", []):
                refs.require_file("prices.db", "unit_evidence_sha256", proof["sha256"], {"raw", "price_snapshot"})


def check_legacy_prices(root, bundle):
    """The graph records only the target day. Alerts can also cite earlier observations."""
    groups = defaultdict(dict)

    def require(row, symbol, day):
        identity = (row["raw_sha256"], row["observed_at"], row["acquisition"])
        expected = groups[row["source_id"], day]
        if expected.setdefault(symbol, identity) != identity:
            raise ValueError("conflicting saved price references")

    for row in bundle.report.get("market_observations", []):
        require(row, row["symbol"], row["trade_date"])
    if bundle.alerts:
        for sid, alert in bundle.alerts["stocks"].items():
            for check in alert["categories"]["price_volume"]:
                for row in check["evidence"]:
                    require(row, sid[3:], row["period"])
    feeds = {source_info(feed)["source_id"]: feed for feed in FEEDS}
    budget = HistoryBudget()
    for (source, day), expected in groups.items():
        with market_snapshot(root / "prices.db", budget) as db:
            prices = read_snapshot_prices(db, feeds[source], sorted(expected), day,
                                          bundle.report["known_at"], root / "prices", budget=budget,
                                          archived_times={(symbol, day): row[1] for symbol, row in expected.items()},
                                          legacy_latest="market_observation_policy" not in bundle.report["quality"])
        if len(prices) != len(expected):
            raise ValueError("legacy saved price missing from original")
        for price in prices:
            if expected[price["record"]["symbol"]] != (price["raw_sha256"], price["observed_at"], price["acquisition"]):
                raise ValueError("legacy saved price differs from original")


def check_bundle(root, bundle, conn, snapshots, refs):
    report = bundle.report
    owner = f"runs/{report['run']}/report.json"
    for document, name in ((report, Path(owner)), (bundle.manifest, Path(owner).parent / "data/manifest.json")):
        for field, sha, expected, _, _ in references(document, name):
            if expected is not None:
                refs.require_file(name.as_posix(), field, sha, {"research_bundle"}, path=expected)
    registered = report["registered_snapshot"]
    input_path = refs.require_file(owner, "input_sha256", report["input_sha256"], {"normalized_input"})
    sha = registered["sha256"]
    if snapshots.get(sha) != (registered["observed_at"], registered["recorded_at"]):
        raise ValueError("registered snapshot differs from ledger")
    original = read_json(root / input_path)
    if digest(canonical(original)) != sha:
        previous, = conn.execute("SELECT payload_json FROM research_snapshots WHERE sha256=?", (sha,)).fetchone()
        body = previous.encode()
        if announcement_receipt(original, conn):
            refs.require_capture(owner, original['metadata'])
        if registered["inserted"] or not matches_reobserved_revision(original, strict_json(body), body):
            raise ValueError("registered snapshot differs from original input")
    check_history(root, bundle, conn)
    for snapshot in report["quality"]["snapshots"]:
        sha = snapshot["sha256"]
        refs.record(owner, "snapshot_sha256", sha, f"ledger.db#{sha}")
    if bundle.facts:
        for entry in bundle.facts.get("market_notices", []):
            sha = entry["notice_sha256"]
            refs.record(owner, "notice_sha256", sha, f"prices.db#{sha}")


def check_history(root, bundle, conn):
    """Require the saved cutoff to replay before promotion and after restore."""
    report = bundle.report
    stock_ids = set(report["selection"]["stock_ids"])
    payload, quality = replay(conn, stock_ids, report["known_at"])
    indices = {s["sha256"]: s for s in report["quality"]["snapshots"]}
    for snapshot in quality["snapshots"]:
        sha = snapshot["sha256"]
        if "revision_payload" in snapshot and "revision_path" in indices.get(sha, {}):
            del snapshot["revision_payload"]
            snapshot["revision_path"] = f"revisions/{sha}.json"
    saved = report["quality"]["snapshots"]
    replayed = quality["snapshots"]
    legacy_keys = {"sha256", "observed_at", "recorded_at"}
    if bundle.facts is None and all(row.keys() == legacy_keys for row in saved):
        replayed = [{k: row[k] for k in legacy_keys} for row in replayed]
    if canonical(replayed) != canonical(saved):
        raise ValueError("historical ledger replay differs from saved research snapshots")
    if bundle.facts is None:
        check_legacy_prices(root, bundle)
        return
    scope = bundle.facts["scope"]["market"]
    prices = []
    if scope["included"]:
        notices = []
        archived_times = {(f["symbol"], f["trade_date"]): f["observed_at"] for f in bundle.facts["facts"]
                          if f["kind"] == "market_price" and "notice_sha256" not in f}
        prices = load_market_history(root / "prices.db", scope["market"], sorted(s[3:] for s in stock_ids),
                                     scope["trade_date"], report["known_at"], root / "prices", HistoryBudget(),
                                     notice_history=notices, archived_times=archived_times,
                                     legacy_latest="market_observation_policy" not in report["quality"])
        if canonical(notices) != canonical(bundle.facts.get("market_notices", [])):
            raise ValueError("historical market notice evidence mismatch")
        if notices:
            quality["market_notices"] = notices
    rebuilt = build_facts(payload, quality, stock_ids, report["known_at"], prices, scope["market"], scope["trade_date"])
    current = {record["id"]: record for record in rebuilt["facts"]}
    if current.keys() != {f["id"] for f in bundle.facts["facts"]}:
        raise ValueError("historical fact coverage mismatch")
    for fact in bundle.facts["facts"]:
        if any(canonical(current[fact["id"]][key]) != canonical(value) for key, value in fact.items()):
            raise ValueError("historical fact differs from restored sources")


def check_event(root, path, bundles, refs):
    event = read_json(root / path)
    # Reports written before later runs were created only name the catalog at their cutoff.
    replay_report(bundles.values(), event)
    selected = {row["run"] for row in event["inputs"] + event["excluded_inputs"]}
    cutoff = timestamp(event["analysis_at"])
    if any(run not in selected and timestamp(b.report["completed_at"]) <= cutoff for run, b in bundles.items()):
        raise ValueError("event omits a research version available at cutoff")
    for obj in objects(event):
        if "report_sha256" in obj:
            run = obj["run"]
            if run not in selected or bundles[run].report_sha256 != obj["report_sha256"]:
                raise ValueError("event reference checksum mismatch")
            refs.record(path, "report_sha256", obj["report_sha256"], f"runs/{run}/report.json")


def audit(root, files, *, max_runs, max_mib):
    summary, bundles = catalog(root / "runs", max_runs=max_runs, max_bytes=max_mib * 1024 * 1024)
    if not summary["latest_valid"] or summary["counts"]["invalid"] or summary["counts"]["staging_residues"]:
        raise ValueError("incomplete or invalid research catalog")
    refs = References(files)
    observations = check_receipts(root, files, refs)
    latest = summary["latest"]
    refs.record("runs/latest.json", "report_sha256", bundles[latest].report_sha256, f"runs/{latest}/report.json")
    with closing(read_database(root / "ledger.db")) as conn:
        snapshots, news_hashes = ledger_sources(root, conn, refs)
        if (root / "prices.db").exists():
            price_sources(root, refs, observations, news_hashes)
        for bundle in bundles.values():
            if news_hashes:
                exclude_news_references(bundle.graphs, bundle.manifest, bundle.facts, news_hashes)
            check_bundle(root, bundle, conn, snapshots, refs)
    events = [entry["path"] for entry in files if entry["class"] == "event_report"]
    for path in events:
        check_event(root, path, bundles, refs)
    return {"runs": len(bundles), "latest": summary["latest"], "events": len(events),
            "requirements": {run: bundle_requirements(b.report) for run, b in sorted(bundles.items())},
            "references": refs.report()}
