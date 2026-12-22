"""Describe the six saved alert rules in one audited private research catalog."""
import argparse
import csv
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

from .alerts import CAVEATS, RULES, STATUSES, definition_number, number
from .calendar_archive import MIB
from .calendar_coverage import audited_bundles, calendar_day, load_calendar
from .dates import analysis_cutoff, iso_date, timestamp
from .event_study import save_report
from .market_notices import notice_statuses
from .market_units import DEFINITION_KEYS as PRICE_KEYS
from .price_action_review import ACTION_TYPES
from .tpex_action_evidence import read_capture
from .research_compare import CONFIG_KEYS, EVALUATED, missing_market_basis, unknown_label
from .research_history import canonical

# price_window_limits uses the volume window to bound both rules' history.
QUALITY_KEYS = {**CONFIG_KEYS, "price_change": (*CONFIG_KEYS["price_change"], "volume_window")}
FINANCIAL_KEYS = ("normalization_version", "statement_scope", "report_basis", "currency")


def empty_counts():
    return {**dict.fromkeys(sorted(STATUSES | {"total", "evaluable", "unavailable"}), 0), "reasons": Counter()}


def tally_check(group, check):
    status = check["status"]
    group["reasons"][check["reason"]] += 1
    group["total"] += 1
    group[status] += 1
    group["evaluable" if status in EVALUATED else "unavailable"] += 1


def evidence_period(row):
    return row.get("period", row.get("period_end"))


def definition(alert, check):
    rule = check["rule_id"]
    if check["category"] == "price_volume":
        fields = ("market", *PRICE_KEYS, "field_scopes")
    else:
        fields = ("metric", "unit", *FINANCIAL_KEYS)
    sources, periods = {}, {}
    for row in check["evidence"]:
        source = {field: row.get(field) for field in ("source_id", "source_url", *fields)}
        key = canonical(source)
        sources[key] = source
        periods[evidence_period(row) or ""] = key
    keys = sorted(sources)
    index = {key: i for i, key in enumerate(keys)}
    target = periods.get(check.get("target_period"))
    window = {"target_source_index": index[target] if target and not unknown_label(sources[target]["source_id"]) else None}
    if len(keys) > 1:
        # Mixed windows must retain which definition belongs to each observation.
        window["source_by_period"] = {day: index[key] for day, key in periods.items()}
    config = alert.get("config") or {}
    settings = {k: definition_number(k, config[k]) if k in config else None for k in QUALITY_KEYS[rule]}
    threshold = check.get("threshold")
    if threshold is not None and rule != "revenue_yoy_trend":
        threshold = float(number(threshold))
    return {"version": alert["schema_version"], "settings": settings,
            "formula": check.get("formula"), "threshold": threshold, "unit": check.get("unit"),
            "sources": [sources[key] for key in keys], **window}


def evidence_values(check):
    field = {"price_change": "close", "volume_ratio": "volume_shares"}.get(check["rule_id"], "value")
    return {(evidence_period(row), row.get("source_id"), row.get("metric")):
            number(row[field]) if row.get(field) is not None else None for row in check["evidence"]}


def change_since(previous, current):
    before, after = evidence_values(previous), evidence_values(current)
    if any(before[k] != after[k] for k in before.keys() & after.keys()):
        return "value_revised"
    if before.keys() != after.keys():
        return "observation_set_changed"
    if any(previous.get(k) != current.get(k) for k in ("value", "status", "reason", "baseline", "direction")):
        return "evaluation_changed"
    if previous["evidence"] != current["evidence"]:
        return "provenance_changed"
    return "repeat"


def identifiable(check, basis):
    target = check.get("target_period")
    periods = [evidence_period(row) for row in check["evidence"]]
    if not target or basis["target_source_index"] is None or not all(periods):
        return False
    if not all(basis[key] for key in ("formula", "threshold", "unit")) or None in basis["settings"].values():
        return False
    for row in basis["sources"]:
        if unknown_label(row["source_id"]):
            return False
    return check["category"] != "price_volume" or not missing_market_basis(check)


def record(cases, run, stock, alert, check, inputs):
    labels = {"stock_id": stock, "category": check["category"], "rule_id": check["rule_id"],
              "target_period": check.get("target_period"), "definition": definition(alert, check)}
    if not identifiable(check, labels["definition"]):
        labels["unidentified_in_run"] = run
    key = sha256(canonical(labels)).hexdigest()
    case = cases.setdefault(key, {**labels, "case_id": key, "captures": []})
    captures = case["captures"]
    change = "first_saved"
    if captures:
        previous = captures[-1]
        change = change_since(previous["check"], check)
        if (change not in ("repeat", "provenance_changed") and
                timestamp(inputs[previous["run"]]["completed_at"]) == timestamp(inputs[run]["completed_at"])):
            raise ValueError("conflicting same-time saved alert evaluations")
    capture = {"run": run, "change": change, "check": check}
    captures.append(capture)
    return capture


@dataclass
class PriceEvidence:
    calendar: list
    actions: dict
    witnesses: dict
    budget: dict


def market_witnesses(bundle):
    """Use only the run being described. A different stock can contradict a closure."""
    result = {}
    run = bundle.report["run"]
    if bundle.facts is not None:
        for fact in bundle.facts["facts"]:
            if fact["kind"] == "market_price":
                result.setdefault((fact["market"], fact["trade_date"]),
                                  {"stock_id": fact["stock_id"], "id": fact["id"], "run": run})
    else:
        for stock, alert in bundle.alerts["stocks"].items():
            for check in alert["categories"]["price_volume"]:
                for row in check["evidence"]:
                    result.setdefault((row.get("market"), evidence_period(row)),
                                      {"stock_id": stock, "alert_id": check["id"], "run": run})
    return result


def price_context(check, sid, review):
    calendar, actions, budget = review.calendar, review.actions, review.budget
    evidence = check["evidence"]
    dates = sorted({evidence_period(row) for row in evidence if evidence_period(row)})
    markets = {row.get("market") for row in evidence}
    warnings = ["action_coverage_unknown", "observation_window_not_verified_exchange_sessions"]
    if missing_market_basis(check) or any(unknown_label(row.get(k)) for row in evidence for k in PRICE_KEYS):
        warnings.append("price_definition_unknown")
    context = {"warnings": warnings, "actions": [], "unknown_interval_coverage": list(ACTION_TYPES),
               "open_without_window_observation": [], "calendar_status_counts": {},
               "calendar_conflicts": [], "conflicting_observations": {}, "calendar_evidence_ids": []}
    if not dates or any(not evidence_period(row) for row in evidence):
        warnings.append("price_window_or_market_unavailable")
        return context
    start, end = dates[0], dates[-1]
    first, last = iso_date(start), iso_date(end)
    day_count = (last - first).days + 1
    context["calendar_status_counts"] = {"unknown": day_count}
    if len(markets) != 1 or not markets <= {"TWSE", "TPEX"}:
        warnings.append("price_window_or_market_unavailable")
        return context
    market = next(iter(markets))
    if market == "TPEX":
        context["actions"] = [row for row in actions.get(sid, ()) if start < row["effective_date"] <= end]
        if context["actions"]:
            warnings.append("action_in_price_interval")
    if not calendar:
        warnings.append("calendar_evidence_unavailable_at_cutoff")
        return context
    budget["days"] -= day_count
    budget["calendar_visits"] -= day_count * len(calendar)
    if min(budget.values()) < 0:
        raise ValueError("quality calendar window budget exceeded")
    present, statuses, ids = set(dates), Counter(), set()
    for offset in range(day_count):
        day = first + timedelta(days=offset)
        entry = calendar_day(calendar, market.lower(), day)
        status, date = entry["market_status"], day.isoformat()
        ids.update(entry["evidence_ids"])
        witness = review.witnesses.get((market, date))
        if status == "closed" and (witness or date in present):
            status = "conflict"
            if witness:
                context["conflicting_observations"][date] = witness
        statuses[status] += 1
        if status == "open" and date not in present:
            context["open_without_window_observation"].append(date)
        if status == "conflict":
            context["calendar_conflicts"].append(date)
    context.update(calendar_status_counts=dict(statuses), calendar_evidence_ids=sorted(ids))
    return context


def archived_provenance(bundle):
    report = bundle.report
    quality = report["quality"]
    sources = {}
    for snapshot in quality.get("snapshots", []):
        receipts = snapshot.get("metadata", {}).get("source_snapshots", [])
        if isinstance(receipts, list):
            sources[snapshot["sha256"]] = [
                {k: row[k] for k in ("dataset_id", "resource_url", "retrieved_at", "sha256", "bytes") if k in row}
                for row in receipts if isinstance(row, dict) and "sha256" in row]
    notices = []
    effective = quality.get("source_revisions", [])
    replaced = {row["notice"]["target_snapshot_sha256"] for row in effective}
    pending = {row["snapshot_sha256"] for row in bundle.pending_revisions}
    for entry in (*effective, *bundle.pending_revisions):
        notice = entry["notice"]
        if notice["group"] == "financial_metrics" and notice["key"].get("metric") in (
            "monthly_revenue", "monthly_revenue_yoy_pct", "monthly_revenue_mom_pct"
        ):
            sha = entry["snapshot_sha256"]
            status = "pending_effective" if sha in pending else "superseded" if sha in replaced else "active"
            notices.append({"status": status} | {k: notice[k] for k in ("action", "key", "source_id", "target_snapshot_sha256",
                            "effective_at", "published_at", "source_reference")} |
                           {k: entry[k] for k in ("snapshot_sha256", "observed_at", "recorded_at")})
    for entry, status in notice_statuses(quality.get("market_notices", []), timestamp(report["known_at"])):
        notice = entry["notice"]
        notices.append({k: notice[k] for k in ("action", "market", "symbol", "trade_date", "source_id", "observed_at",
                        "effective_at", "published_at", "target_raw_sha256", "replacement_raw_sha256",
                        "evidence_sha256", "evidence_url", "locator")} |
                       {k: entry[k] for k in ("notice_sha256", "recorded_at")} | {"status": status})
    return {"raw_sources": sources, "revision_notices": notices}


def summarize(cases):
    rules = {rule: {"category": category, "first_saved": empty_counts(), "saved": empty_counts()}
             for rule, (category, _, _) in RULES.items()}
    definitions = {}
    for case in cases:
        rule = case["rule_id"]
        labels = {"category": case["category"], "rule_id": rule, "definition": case["definition"]}
        identity = sha256(canonical(labels)).hexdigest()
        case["definition_id"] = identity
        group = definitions.setdefault(identity, {**labels, "definition_id": identity,
                                                  "first_saved": empty_counts(), "saved": empty_counts()})
        case["saved"] = empty_counts()
        for bucket in (group, rules[rule]):
            tally_check(bucket["first_saved"], case["captures"][0]["check"])
        for capture in case["captures"]:
            for bucket in (group["saved"], rules[rule]["saved"], case["saved"]):
                tally_check(bucket, capture["check"])
    return rules, list(definitions.values())


def capture_run(bundle, inputs, cases, calendar_entries, all_actions, budget):
    report = bundle.report
    run = report["run"]
    info = inputs[run]
    known = timestamp(report["known_at"])
    eligible_calendar = [row for row in calendar_entries if timestamp(row["saved_at"]) <= known]
    actions = defaultdict(list)
    for action in all_actions:
        if timestamp(action["observed_at"]) <= known:
            actions[action["stock_id"]].append(action)
    review = PriceEvidence(eligible_calendar, actions, market_witnesses(bundle), budget)
    info.update(archived_provenance(bundle))
    info["config"] = report["research_alerts"]["config"]
    for stock, alert in bundle.alerts["stocks"].items():
        for checks in alert["categories"].values():
            for check in checks:
                capture = record(cases, run, stock, alert, check, inputs)
                if check["category"] == "price_volume":
                    capture["price_context"] = price_context(check, stock, review)


def build(root, as_of, *, calendar=None, manifests=()):
    cutoff = analysis_cutoff(as_of)
    bundles = audited_bundles(root, 50, 256 * MIB)
    if len(manifests) > 32:
        raise ValueError("action receipt count exceeds budget")
    calendar_entries = load_calendar(calendar, cutoff, 32 * MIB)[0] if calendar else []
    selection = {stock for bundle in bundles if timestamp(bundle.report["completed_at"]) <= cutoff
                 for stock in bundle.report["selection"]["stock_ids"]}
    sources, all_actions = [], []
    for manifest in manifests:
        source, actions = read_capture(manifest, cutoff, selection)
        if source and source not in sources:
            sources.append(source)
            all_actions.extend(actions)
    budget = {"days": 50000, "calendar_visits": 1000000}
    inputs, cases = {}, {}
    for bundle in sorted(bundles, key=lambda b: (timestamp(b.report["completed_at"]), b.report["run"])):
        report = bundle.report
        run = report["run"]
        info = inputs[run] = {k: report[k] for k in ("known_at", "completed_at", "selection")}
        info["report_sha256"] = bundle.report_sha256
        info["fact_scope"] = "unpruned_facts" if bundle.facts is not None else "display_graph_only"
        if timestamp(report["completed_at"]) > cutoff:
            info["status"] = "after_analysis_cutoff"
            continue
        if bundle.alerts is None:
            info["status"] = "alerts_not_computed"
            continue
        info["status"] = "included"
        capture_run(bundle, inputs, cases, calendar_entries, all_actions, budget)
    rules, definitions = summarize(cases.values())
    scope = "saved_alerts" if cases else "no_alerts_computed"
    if all(info["status"] == "after_analysis_cutoff" for info in inputs.values()):
        scope = "no_saved_run_by_cutoff"
    return {"schema_version": "alert-quality-2", "definition_groups": definitions, "scope_status": scope, "as_of": cutoff.isoformat(),
            "calendar_evidence": [{k: row[k] for k in ("id", "market", "start", "end", "sha256", "saved_at", "source_url")}
                                  for row in calendar_entries], "action_sources": sources,
            "rules": rules, "cases": list(cases.values()), "inputs": inputs, "warnings": CAVEATS}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--as-of", required=True, help="Include bundles saved by this timestamp with timezone")
    parser.add_argument("--output", type=Path, required=True, help="Private JSON report outside the runs directory")
    parser.add_argument("--calendar", type=Path, help="Private market-calendar-1 manifest")
    parser.add_argument("--action-manifest", type=Path, action="append", default=[], help="Saved 11633 receipt")
    args = parser.parse_args(argv)
    try:
        report = build(args.root, args.as_of, calendar=args.calendar, manifests=args.action_manifest)
        save_report(report, args.output, args.root)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, csv.Error) as exc:
        parser.error(str(exc))
    print("Saved rule results:", sum(rule["saved"]["total"] for rule in report["rules"].values()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
