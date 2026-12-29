"""Read-only validation of private research bundles and bounded catalog discovery.

Hashes establish internal consistency, not authenticity, source rights or market
truth. Only the latest report has a pointer hash anchor; older reports are not
signed. No source download, database SQL execution, repair, deletion or Git IO.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import tempfile

from .alerts import validate as validate_alert, policy
from .news_index import audit_news
from .daily_audit import DAILY_DIRS, audit_daily, daily_node, daily_snapshot
from .dates import timestamp
from .quarterly_observations import cashflow_snapshot
from .research_history import canonical, strict_json, MAX_INPUT_BYTES
from .research import ENGINE_VERSION, guarded
from .validate_release import validate_data_dir

VERSION = "research-catalog-1.0"
MAX_BUNDLE_BYTES = 256 * 1024 * 1024
MAX_FILES = 2000
MANUAL_STAGE_PREFIX = ".research-stage-manual-"
RUN = re.compile(r"[0-9a-f]{32}")
SHA = re.compile(r"[0-9a-f]{64}")


class AuditError(ValueError):
    """A stable, safe error code (no private file contents/paths in HTTP output)."""


@dataclass
class Bundle:
    report: dict
    report_sha256: str
    manifest: dict
    graphs: dict[str, dict]
    data_files: dict[str, bytes]
    alerts: dict | None
    size_bytes: int
    anchored: bool
    facts: dict | None = None
    revision_parent_evidence: str = "not_applicable"
    pending_revisions: tuple[dict, ...] = ()

    def summary(self):
        return {"run": self.report["run"], "status": "valid",
                "known_at": self.report["known_at"], "completed_at": self.report["completed_at"],
                "stock_ids": self.report["selection"]["stock_ids"],
                "counts": self.report["counts"], "size_bytes": self.size_bytes,
                "report_sha256": self.report_sha256, "latest_pointer_anchored": self.anchored,
                "warnings": self.report["quality"]["warnings"],
                "revision_parent_evidence": self.revision_parent_evidence,
                "analysis_mode": self.report.get("configuration", {}).get("analysis", {}).get("mode", self.report["analysis"].get("mode", "unknown")),
                "alerts_enabled": self.alerts is not None,
                "fact_scope": "unpruned_facts" if self.facts is not None else "display_graph_only",
                "triggered_by_category": self.report.get("research_alerts", {}).get("triggered_by_category", {})}


def _require(condition, code):
    if not condition:
        raise AuditError(code)


def _hash(body):
    return hashlib.sha256(body).hexdigest()


def pending_pointer(root, run_id):
    return guarded(root / (MANUAL_STAGE_PREFIX + run_id))


def _stable_read(path, limit, error):
    before = path.stat()
    _require(path.is_file() and before.st_size <= limit, error)
    with path.open("rb") as stream:
        body = stream.read(before.st_size + 1)
    after = path.stat()
    _require(len(body) == before.st_size and
             (before.st_ino, before.st_size, before.st_mtime_ns) ==
             (after.st_ino, after.st_size, after.st_mtime_ns), "file_changed_during_audit")
    return body


def manual_pointer(path, *, pending=False):
    path = guarded(path)
    marker = strict_json(_stable_read(path, 65536, "invalid_pending_pointer"))
    keys = {"run", "engine", "report_sha256"}
    if pending:
        keys.add("previous_run")
        previous = marker.get("previous_run")
        _require(previous is None or isinstance(previous, str) and RUN.fullmatch(previous),
                 "invalid_pending_baseline")
    _require(set(marker) == keys
             and isinstance(marker["run"], str) and RUN.fullmatch(marker["run"])
             and marker["engine"] == ENGINE_VERSION
             and isinstance(marker["report_sha256"], str) and SHA.fullmatch(marker["report_sha256"]),
             "invalid_pending_pointer")
    return marker


def audit_bundle(root, run_id, *, expected_report_sha=None, max_bytes=MAX_BUNDLE_BYTES, allow_pending=False):
    """Validate a captured bundle. SQLite is hashed as bytes, never opened as SQL."""
    _require(isinstance(run_id, str) and RUN.fullmatch(run_id), "invalid_run_id")
    _require(type(max_bytes) is int and max_bytes > 0, "invalid_size_budget")
    root = guarded(root)
    _require(allow_pending or not pending_pointer(root, run_id).exists(), "unpublished_manual_run")
    bundle = guarded(root/run_id)
    _require(bundle.is_dir(), "bundle_not_found")
    expected = {"report.json", "graph.db", "data/manifest.json"}
    count, total, found = 0, 0, set()
    for path in bundle.rglob("*"):
        count += 1
        _require(count <= MAX_FILES, "too_many_bundle_entries")
        _require(not path.is_symlink(), "bundle_symlink")
        if path.is_file():
            relative = path.relative_to(bundle).as_posix()
            _require(relative in expected or relative in ("alerts.json", "research-facts.json") or
                     re.fullmatch(r"(?:revisions|revision_parents|chips|announcements|industry|news)/[a-f0-9]{64}\.json", relative) or
                     re.fullmatch(r"data/stocks/[A-Za-z0-9_.-]+/graph\.json", relative), "unexpected_bundle_file")
            if relative != "graph.db":
                _require(path.stat().st_size <= MAX_INPUT_BYTES, "json_size_budget_exceeded")
            total += path.stat().st_size
            _require(total <= max_bytes, "bundle_size_budget_exceeded")
            found.add(relative)
        else:
            _require(path.is_dir(), "non_regular_bundle_entry")
    _require(expected.issubset(found), "incomplete_bundle")
    captured, digests, read_bytes = {}, {}, 0
    for relative in sorted(found):
        path = bundle/relative
        _require(not path.is_symlink(), "bundle_symlink")
        before = path.stat()
        digest, parts, file_bytes = hashlib.sha256(), [], 0
        with path.open("rb") as stream:
            for part in iter(lambda: stream.read(1024*1024), b""):
                read_bytes += len(part)
                file_bytes += len(part)
                _require(read_bytes <= max_bytes, "bundle_size_budget_exceeded")
                digest.update(part)
                if relative != "graph.db":
                    _require(file_bytes <= MAX_INPUT_BYTES, "json_size_budget_exceeded")
                    parts.append(part)
        after = path.stat()
        _require((before.st_ino, before.st_size, before.st_mtime_ns) ==
                 (after.st_ino, after.st_size, after.st_mtime_ns), "file_changed_during_audit")
        digests[relative] = digest.hexdigest()
        if relative != "graph.db":
            captured[relative] = b"".join(parts)
    report = strict_json(captured["report.json"])
    _require(report.get("engine") == ENGINE_VERSION and report.get("status") == "complete" and
             report.get("run") == run_id and report.get("public_publish") is False, "invalid_bundle_report")
    cutoff = timestamp(report["known_at"])
    _require(cutoff <= timestamp(report["completed_at"]), "future_knowledge_cutoff")
    _require(report.get("graph_db_sha256") == digests["graph.db"], "database_checksum_mismatch")
    _require(report.get("manifest_sha256") == digests["data/manifest.json"], "manifest_checksum_mismatch")
    if expected_report_sha is not None:
        _require(isinstance(expected_report_sha, str) and SHA.fullmatch(expected_report_sha) and
                 expected_report_sha == digests["report.json"], "report_pointer_checksum_mismatch")
    selection = report.get("selection", {})
    stock_ids = selection.get("stock_ids")
    _require(isinstance(stock_ids, list) and stock_ids and len(stock_ids) <= 500 and
             all(isinstance(s, str) and re.fullmatch(r"TW:[0-9]{4}", s) for s in stock_ids) and
             stock_ids == sorted(set(stock_ids)), "invalid_bundle_selection")
    warnings = report.get("quality", {}).get("warnings")
    _require(isinstance(warnings, list) and all(isinstance(s, str) for s in warnings), "invalid_quality_warnings")
    _require(isinstance(report.get("analysis"), dict), "invalid_analysis_metadata")
    data_files = {name: body for name, body in captured.items() if name.startswith("data/")}
    # Reuse the exact release validator on the captured bytes, not a second read
    # of files that an uncooperative writer may have replaced in the meantime.
    with tempfile.TemporaryDirectory(prefix="stock-bundle-audit-") as temporary:
        base = Path(temporary)
        for relative, body in data_files.items():
            target = base/relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        validate_data_dir(base/"data")
    manifest = strict_json(captured["data/manifest.json"])
    graphs = {}
    for entry in manifest["stocks"]:
        _require(isinstance(entry.get("sha256"), str) and SHA.fullmatch(entry["sha256"]), "missing_graph_checksum")
        graph = strict_json(captured[entry["path"]])
        sid = graph["stock_id"]
        _require(sid not in graphs and entry.get("stock_id") == sid, "duplicate_or_mismatched_stock")
        graphs[sid] = graph
    _require(set(graphs) == set(stock_ids) and report.get("counts", {}).get("graphs") == len(graphs), "bundle_coverage_mismatch")
    _require(set(data_files) ==
             {"data/manifest.json"} | {s["path"] for s in manifest["stocks"]}, "unlisted_bundle_graph")
    alert_index = report.get("research_alerts")
    alerts = None
    if alert_index is not None:
        _require(isinstance(alert_index, dict) and alert_index.get("enabled") is True and
                 alert_index.get("combined_score") is False and alert_index.get("path") == "alerts.json", "invalid_alert_report")
        _require("alerts.json" in captured and digests["alerts.json"] == alert_index.get("sha256"), "alert_checksum_mismatch")
        alerts = strict_json(captured["alerts.json"])
        _require(alerts.get("schema_version") == "research-alerts-1.0" and
                 isinstance(alerts.get("stocks"), dict) and set(alerts["stocks"]) == set(stock_ids), "alert_coverage_mismatch")
        config = policy(alert_index["config"])
        triggered = {"price_volume": 0, "monthly_revenue": 0}
        for sid, alert in alerts["stocks"].items():
            validate_alert(alert, sid)
            _require(timestamp(alert["known_at"]) == cutoff and policy(alert["config"]) == config, "alert_context_mismatch")
            _require(graphs[sid].get("research_alerts") == alert, "graph_alert_mismatch")
            for category, checks in alert["categories"].items():
                triggered[category] += sum(c["status"] == "triggered" for c in checks)
        _require(triggered == alert_index.get("triggered_by_category"), "alert_summary_mismatch")
    else:
        _require("alerts.json" not in captured and all("research_alerts" not in g for g in graphs.values()), "unlisted_alerts")
    facts = None
    visible_daily_source = daily_snapshot(manifest) or any(
        daily_node(node) for g in graphs.values() for node in g['nodes'])
    parent_evidence = "not_applicable"
    pending_revisions = ()
    if "research_facts" in report:
        index = report["research_facts"]
        _require(isinstance(index, dict), "invalid_facts_index")
        _require("research-facts.json" in captured and index.get("path") == "research-facts.json" and
                 digests.get("research-facts.json") == index.get("sha256"), "facts_checksum_mismatch")
        _require(type(index.get("size_bytes")) is int and index["size_bytes"] == len(captured["research-facts.json"]), "facts_size_mismatch")
        facts = strict_json(captured["research-facts.json"])
        from .research_facts import validate_facts
        snapshots = report['quality']['snapshots']
        paths = {s['revision_path'] for s in snapshots if 'revision_path' in s}
        _require(paths == {p for p in captured if p.startswith('revisions/')}, 'revision_file_set_mismatch')
        archived = []
        for snapshot in snapshots:
            _require(isinstance(snapshot, dict) and 'parent_payload' not in snapshot,
                     'unexpected_inline_revision_parent')
            if 'revision_path' in snapshot:
                path = snapshot['revision_path']
                sha = snapshot['sha256']
                _require('revision_payload' not in snapshot and path == f'revisions/{sha}.json'
                         and digests[path] == sha, 'revision_file_mismatch')
                snapshot = {**snapshot, 'revision_payload': strict_json(captured[path])}
            archived.append(dict(snapshot))
        parent_files = {name for name in captured if name.startswith("revision_parents/")}
        parent_index = report["quality"].get("revision_parent_evidence")
        if "revision_parent_evidence" in report["quality"]:
            notices = {item["sha256"]: item["revision_payload"] for item in archived if "revision_payload" in item}
            roots = sorted({p["source_revision"]["target_snapshot_sha256"] for p in notices.values()} - notices.keys())
            _require(parent_index == {"version": 1, "snapshots": roots} and bool(notices), "revision_parent_index_mismatch")
            _require(parent_files == {"revision_parents/"+sha+".json" for sha in roots}, "revision_parent_file_set_mismatch")
            for item in archived:
                sha = item["sha256"]
                name = "revision_parents/"+sha+".json"
                if name in parent_files:
                    _require(digests[name] == sha, "revision_parent_checksum_mismatch")
                    item["parent_payload"] = strict_json(captured[name])
            parent_evidence = "verified"
        else:
            _require(not parent_files, "unlisted_revision_parent_evidence")
            if any("revision_payload" in item for item in archived):
                parent_evidence = "unavailable_legacy"
        market_items = validate_facts(facts, report, archived_snapshots=archived, graphs=graphs)
        # Reuse only the captured, validated bytes. Never reread notice files after audit.
        from .source_revisions import activation, revision_entry
        pending_revisions = tuple(
            revision_entry(item, stock_ids) for item in archived
            if "revision_payload" in item and activation(item["revision_payload"]) > cutoff
        )
        if "market_notices" in facts:
            from .market_notices import audit_bundle_prices
            audit_bundle_prices(market_items, facts["scope"]["market"]["trade_date"], report, graphs, alerts)
        _require(not visible_daily_source or any(daily_snapshot(s) for s in snapshots), 'daily_chip_or_announcement_facts_missing')
        audit_daily(report, facts, captured, digests, graphs, manifest)
    else:
        _require("research-facts.json" not in captured, "unlisted_facts")
        _require("market_observation_policy" not in report["quality"], "market_notice_facts_missing")
        _require(not any(p.startswith(DAILY_DIRS) for p in captured)
                 and not any(daily_snapshot(s) for s in report['quality'].get('snapshots', []))
                 and not visible_daily_source,
                 'daily_chip_or_announcement_facts_missing')
        _require(not cashflow_snapshot(manifest)
                 and not any(cashflow_snapshot(s) for s in report['quality'].get('snapshots', []))
                 and not any(cashflow_snapshot({'sources': graph['nodes']}) for graph in graphs.values()),
                 'cashflow_facts_missing')
        _require(not any(p.startswith(("revisions/", "revision_parents/")) for p in captured) and
                 "revision_parent_evidence" not in report.get("quality", {}) and
                 not report.get('quality', {}).get('source_revisions') and
                 not any('revision_payload' in s or 'revision_path' in s
                         for s in report['quality'].get('snapshots', [])), 'revision_facts_missing')
    if not facts or "market_notices" not in facts:
        _require("market_notices" not in report["quality"] and
                 not any("notice_sha256" in row for alert in (alerts or {}).get("stocks", {}).values()
                         for check in alert["categories"]["price_volume"] for row in check["evidence"]) and
                 not any("notice_sha256" in row for row in report.get("market_observations", []))
                 and not any("notice_sha256" in n for graph in graphs.values() for n in graph["nodes"]),
                 "market_notice_facts_missing")
    audit_news(report['quality'], facts, captured, digests, graphs, manifest)
    return Bundle(report, digests["report.json"], manifest, graphs, data_files,
                  alerts, read_bytes, expected_report_sha is not None, facts, parent_evidence, pending_revisions)


def check_catalog_entries(count, max_runs=50):
    _require(count <= max_runs + 100, "too_many_root_entries")


def catalog(root, *, max_runs=50, max_bytes=MAX_BUNDLE_BYTES):
    """Return summaries and the validated in-memory bundles; corrupt runs stay disabled."""
    _require(type(max_runs) is int and 1 <= max_runs <= 500, "invalid_run_budget")
    _require(type(max_bytes) is int and max_bytes > 0, "invalid_size_budget")
    root = guarded(root)
    _require(root.is_dir(), "research_root_not_found")
    entries = []
    leftovers = 0
    disk_budget = 0
    pending_marker = None
    root_entries = 0
    for path in root.iterdir():
        root_entries += 1
        check_catalog_entries(root_entries, max_runs)
        if RUN.fullmatch(path.name):
            pending = pending_pointer(root, path.name)
            if pending.exists():
                _require(pending_marker is None, "multiple_pending_versions")
                pending_marker = marker = manual_pointer(pending, pending=True)
                _require(marker["run"] == path.name, "invalid_pending_pointer")
                report_path = guarded(path / "report.json")
                _require(report_path.is_file(), "invalid_pending_report")
                size = report_path.stat().st_size
                disk_budget += size
                _require(disk_budget <= max_bytes, "catalog_size_budget_exceeded")
                body = _stable_read(report_path, min(size, MAX_INPUT_BYTES), "invalid_pending_report")
                _require(_hash(body) == marker["report_sha256"], "invalid_pending_report")
                continue
            entries.append(path.name)
            _require(len(entries) <= max_runs, "run_budget_exceeded")
        elif path.name.startswith(".research-stage-"):
            leftovers += 1
            if path.name.startswith(MANUAL_STAGE_PREFIX):
                run = path.name.removeprefix(MANUAL_STAGE_PREFIX)
                _require(RUN.fullmatch(run), "invalid_pending_pointer")
                if not (root/run).exists():
                    _require(pending_marker is None, "multiple_pending_versions")
                    pending_marker = manual_pointer(path, pending=True)
                    _require(pending_marker["run"] == run, "invalid_pending_pointer")
        elif path.name != "latest.json":
            raise AuditError("unexpected_research_root_entry")
    _require(bool(entries), "no_research_runs")
    # Count invalid bundles too: repeated bad files may not evade the total budget.
    for name in entries:
        directory = root/name
        if directory.is_symlink() or not directory.is_dir():
            continue
        visited = 0
        for path in directory.rglob("*"):
            visited += 1
            _require(visited <= MAX_FILES, "too_many_bundle_entries")
            if not path.is_symlink() and path.is_file():
                disk_budget += path.stat().st_size
                _require(disk_budget <= max_bytes, "catalog_size_budget_exceeded")
    pointer = None
    if (root/"latest.json").exists() or (root/"latest.json").is_symlink():
        path = root/"latest.json"
        _require(not path.is_symlink() and path.stat().st_size <= 65536, "invalid_latest_pointer")
        pointer = strict_json(_stable_read(path, 65536, "invalid_latest_pointer"))
        _require(pointer.get("engine") == ENGINE_VERSION and pointer.get("run") in entries and
                 isinstance(pointer.get("report_sha256"), str) and SHA.fullmatch(pointer["report_sha256"]), "invalid_latest_pointer")
    if pending_marker is not None:
        _require(pointer and pointer["run"] == pending_marker["previous_run"], "stale_pending_marker")
    valid, rows, used = {}, [], 0
    # max_bytes applies to the WHOLE catalog, not separately to every run.
    for name in sorted(entries):
        try:
            bundle = audit_bundle(root, name, expected_report_sha=pointer["report_sha256"]
                                  if pointer and pointer["run"] == name else None, max_bytes=max_bytes-used)
            used += bundle.size_bytes
            valid[name] = bundle
            rows.append(bundle.summary())
        except (ValueError, OSError, KeyError, TypeError, UnicodeError) as exc:
            code = str(exc) if isinstance(exc, AuditError) else "invalid_bundle_content"
            if code in ("invalid_size_budget", "bundle_size_budget_exceeded"):
                raise AuditError("catalog_size_budget_exceeded") from exc
            rows.append({"run": name, "status": "invalid", "error": code})
    # A lost interruption marker must not turn a staged manual report into
    # a published version. Only the chain rooted in latest was committed.
    manual = {name: b.report["manual_previous_run"] for name, b in valid.items()
              if "manual_previous_run" in b.report}
    cursor = pointer and pointer["run"]
    if cursor in manual:
        _require("previous_run" in pointer and pointer["previous_run"] == manual[cursor],
                 "invalid_pointer_manual_predecessor")
    visited_manual = set()
    while cursor in manual:
        visited_manual.add(cursor)
        cursor = manual.pop(cursor)
        _require(cursor is None or isinstance(cursor, str) and cursor in valid and cursor not in visited_manual,
                 "invalid_catalog_manual_predecessor")
    _require(not manual, "unpublished_manual_run")
    rows.sort(key=lambda row: (timestamp(row["known_at"]).isoformat() if row.get("known_at") else "",
                               timestamp(row["completed_at"]).isoformat() if row.get("completed_at") else "", row["run"]))
    return {"schema_version": VERSION, "latest": pointer["run"] if pointer else None,
            "latest_valid": bool(pointer and pointer["run"] in valid), "runs": rows,
            "counts": {"valid": len(valid), "invalid": len(rows)-len(valid), "staging_residues": leftovers},
            "validated_bytes": used, "no_automatic_cleanup": True,
            "scope": "local saved research versions, not signed evidence or a complete market history"}, valid


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--max-runs", type=int, default=50)
    parser.add_argument("--max-mib", type=int, default=256)
    args = parser.parse_args(argv)
    _require(1 <= args.max_mib <= 4096, "invalid_size_budget")
    summary, _ = catalog(args.root, max_runs=args.max_runs, max_bytes=args.max_mib*1024*1024)
    print(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False))
    return 1 if summary["counts"]["invalid"] or not summary["latest_valid"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
