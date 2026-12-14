"""Private storage operator CLI acceptance, using real files and links."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


class StorageInventoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "source"
        self.root.mkdir()
        self.output = self.base / "inventory.json"

    def cli(self, *options, expected=0, output=None):
        result = subprocess.run(
            [sys.executable, "-m", "local.storage_inventory", "--root", str(self.root),
             "--output", str(output or self.output), *map(str, options)],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, result.stderr)

    def plan(self, output=None):
        return json.loads((output or self.output).read_bytes())["archive_plan"]

    def test_totals_are_reproducible_from_files_and_aliases(self):
        with sqlite3.connect(self.root / "history.db") as connection:
            connection.execute("CREATE TABLE observed (id INTEGER)")
        db_bytes = (self.root / "history.db").stat().st_size
        for name, size in {"history.db-wal": 5, "evidence/a.csv": 12, "runs/id/result": 1,
                           "backups/one/bad": 2, "models/weights": 3, "invalid": 7}.items():
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(bytes(size))
        os.link(self.root / "invalid", self.root / "invalid-copy")
        (self.root / "link").symlink_to(self.base, target_is_directory=True)
        self.cli("--class", "raw=evidence", "--budget", "raw=10")
        report = json.loads(self.output.read_bytes())
        self.assertEqual(report["bytes_by_category"], {
            "database": db_bytes + 5, "raw": 12, "bundle": 1, "backup": 2,
            "model": 3, "unknown": 7})
        self.assertEqual(report["total_bytes"], db_bytes + 30)
        self.assertEqual(report["total_bytes"], sum(e["counted_bytes"] for e in report["files"]))
        entries = {e["path"]: e for e in report["files"]}
        self.assertEqual(entries["link"]["type"], "symlink")
        self.assertEqual(entries["invalid-copy"]["same_file_as"], "invalid")
        self.assertEqual(report["budget_exceeded"], [
            {"category": "raw", "limit_bytes": 10, "observed_bytes": 12,
             "excess_bytes": 2, "paths": ["evidence/a.csv"]}])

    def test_growth_rejects_unrelated_baselines_and_never_overwrites(self):
        (self.root / "grow").write_bytes(b"12")
        (self.root / "gone").write_bytes(b"123")
        self.cli()
        before = self.output.read_bytes()
        (self.root / "grow").write_bytes(b"123456")
        (self.root / "gone").unlink()
        (self.root / "new").write_bytes(b"12")
        next_report = self.base / "second.json"
        self.cli("--previous", self.output, output=next_report)
        growth = json.loads(next_report.read_bytes())["growth"]
        self.assertEqual(growth["total_delta_bytes"], 3)
        self.assertEqual([(e["path"], e["change"], e["size_delta_bytes"]) for e in growth["files"]],
                         [("gone", "removed", -3), ("grow", "changed", 4), ("new", "added", 2)])
        self.cli(expected=2)
        self.assertEqual(self.output.read_bytes(), before)
        self.cli(output=self.root / "report.json", expected=2)
        self.assertFalse((self.root / "report.json").exists())
        self.root = self.base / "unrelated"
        self.root.mkdir()
        self.cli("--previous", self.output, output=self.base / "wrong.json", expected=2)
        self.assertFalse((self.base / "wrong.json").exists())

    def test_archive_plan_links_pointer_event_bundle_and_evidence_and_retains_unknown(self):
        from hashlib import sha256
        run = "a" * 32
        bundle = self.root / "runs" / run
        bundle.mkdir(parents=True)
        raw = self.root / "raw.csv"
        raw.write_bytes(b"test bytes")
        fixture = {"run": run, "engine": "private-research-1", "status": "complete",
                   "market_observations": [{"raw_sha256": sha256(raw.read_bytes()).hexdigest()}],
                   "input_sha256": "1" * 64}
        bundle_report = bundle / "report.json"
        bundle_report.write_text(json.dumps(fixture))
        pointer = {"run": run, "report_sha256": sha256(bundle_report.read_bytes()).hexdigest()}
        (bundle.parent / "latest.json").write_text(json.dumps(pointer))
        (self.root / "event-one.json").write_text(json.dumps({"inputs": [pointer]}))
        (self.root / "broken.json").write_text("{")
        self.cli()
        plan = self.plan()
        self.assertEqual(plan["originals"], "retain_all")
        target = str(bundle_report.relative_to(self.root))
        self.assertEqual(plan["bundle_copies"], [{"directory": f"runs/{run}", "report": target,
            "referenced_by": ["event-one.json", "runs/latest.json"]}])
        refs = plan["references"][target]
        self.assertEqual({r["field"]: r["status"] for r in refs},
                         {"input_sha256": "unresolved", "raw_sha256": "matched_bytes"})
        self.assertEqual(plan["content_paths"][fixture["market_observations"][0]["raw_sha256"]], ["raw.csv"])
        self.assertIn({"path": "broken.json", "reason": "invalid_json"}, plan["uninspected"])

    def test_growth_distinguishes_an_unreadable_directory_from_a_removal(self):
        if os.geteuid() == 0:
            self.skipTest("root can read mode-000 directories")
        locked = self.root / "restricted"
        locked.mkdir()
        (locked / "original").write_bytes(b"data")
        self.cli()
        locked.chmod(0)
        try:
            output = self.base / "partial.json"
            self.cli("--previous", self.output, output=output, expected=2)
            report = json.loads(output.read_bytes())
        finally:
            locked.chmod(0o700)
        self.assertFalse(report["size_complete"])
        self.assertEqual(report["scan_errors"][0]["path"], "restricted")
        self.assertEqual(report["growth"]["files"][0]["change"], "unobserved")
        self.assertIsNone(report["growth"]["total_delta_bytes"])

    def test_unknown_path_and_uninspected_content_are_retained(self):
        (self.root / "orphan.json").write_text('{"path":"../external.csv"}')
        (self.root / "weights.bin").write_bytes(bytes(200))
        (self.root / "bad.json").symlink_to(self.base / "missing")
        self.cli("--content-budget", 64)
        report = json.loads(self.output.read_bytes())
        self.assertEqual(report["total_bytes"], 226)
        plan = report["archive_plan"]
        self.assertEqual(plan["references"]["orphan.json"],
                         [{"field": "path", "declared_path": "../external.csv",
                           "sha256": None, "status": "unresolved"}])
        self.assertEqual(plan["uninspected"], [{"path": "bad.json", "reason": "symlink"},
                                               {"path": "weights.bin", "reason": "content_budget"}])

    def test_research_runs_root_is_recognized_without_a_wrapper(self):
        self.root = self.root / "research-runs"
        self.root.mkdir()
        (self.root / "latest.json").write_bytes(b"bad")
        self.cli()
        report = json.loads(self.output.read_bytes())
        self.assertEqual(report["bytes_by_category"]["bundle"], 3)

    def test_external_evidence_locator_can_match_bytes_in_another_directory(self):
        from hashlib import sha256
        (self.root / "registry").mkdir()
        (self.root / "registry" / "source.pdf").write_bytes(b"source")
        digest = sha256(b"source").hexdigest()
        (self.root / "research-facts.json").write_text(json.dumps({
            "evidence": {"path": "source.pdf", "sha256": digest}}))
        self.cli()
        plan = self.plan()
        self.assertEqual(plan["references"]["research-facts.json"], [
            {"field": "sha256", "sha256": digest, "declared_path": "source.pdf", "status": "matched_bytes"}])

    def test_bundle_directory_as_root_preserves_dependencies(self):
        run = 'a' * 32
        self.root = self.root/'runs'/run
        self.root.mkdir(parents=True)
        (self.root/'report.json').write_text(json.dumps({
            'engine': 'private-research-1', 'run': run, 'status': 'complete',
            'source_id': 'fixture', 'input_sha256': '1'*64}))
        self.cli()
        report = json.loads(self.output.read_bytes())
        plan = report['archive_plan']
        self.assertEqual(plan['bundle_copies'][0]['report'], 'report.json')
        self.assertEqual(plan['bundle_requirements']['report.json']['source_ids'], ['fixture'])
        self.assertEqual(plan['references']['report.json'][0]['status'], 'unresolved')
        self.assertEqual(report['bytes_by_category']['bundle'], report['total_bytes'])

    def test_copy_plan_preserves_declared_model_revision_and_source_identifiers(self):
        run = "b" * 32
        bundle = self.root / run
        bundle.mkdir()
        report = {"engine": "private-research-1", "run": run, "status": "complete",
                  "configuration": {"analysis": {"mode": "semantic", "model": "fixture", "revision": "rev"}},
                  "quality": {"snapshots": [{"sources": [{"source_id": "filing"}],
                            "metadata": {"source_snapshots": [{"dataset_id": "raw-filing"}]}}]},
                  "market_observations": [{"source_id": "market"}]}
        (bundle / "report.json").write_text(json.dumps(report))
        self.cli()
        plan = self.plan()
        self.assertEqual(plan["bundle_requirements"][f"{run}/report.json"],
                         {"source_ids": ["filing", "market"], "dataset_ids": ["raw-filing"],
                          "model": {"id": "fixture", "revision": "rev"}})

    def test_inconsistent_previous_accounting_cannot_report_spurious_growth(self):
        (self.root / "history.db").write_bytes(b"123")
        self.cli()
        previous = json.loads(self.output.read_bytes())
        for field, value in (("total_bytes", 0), ("files", previous["files"] * 2),
                             ("bytes_by_category", dict(previous["bytes_by_category"], database=0))):
            with self.subTest(field=field):
                bad = self.base / f"bad-{field}.json"
                bad.write_text(json.dumps(dict(previous, **{field: value})))
                output = self.base / f"next-{field}.json"
                self.cli("--previous", bad, output=output, expected=2)
                self.assertFalse(output.exists())

    def test_duplicate_bytes_elsewhere_cannot_replace_required_revision_files(self):
        from hashlib import sha256
        (self.root / "elsewhere").write_bytes(b"notice")
        (self.root / "another").write_bytes(b"parent")
        notice = sha256(b"notice").hexdigest()
        parent = sha256(b"parent").hexdigest()
        (self.root / "report.json").write_text(json.dumps({"quality": {
            "snapshots": [{"sha256": notice, "revision_path": f"revisions/{notice}.json"}],
            "revision_parent_evidence": {"version": 1, "snapshots": [parent]}}}))
        self.cli()
        plan = self.plan()
        self.assertEqual({ref.get("expected_path"): ref["status"] for ref in plan["references"]["report.json"]},
                         {f"revisions/{notice}.json": "unresolved", f"revision_parents/{parent}.json": "unresolved"})

    def test_invalid_json_cannot_hide_a_reference_with_duplicate_keys(self):
        path = self.root / "latest.json"
        path.write_text('{"run":"first","run":"second"}')
        self.cli()
        report = json.loads(self.output.read_bytes())
        self.assertEqual(report["total_bytes"], 30)
        self.assertIn({"path": "latest.json", "reason": "invalid_json"},
                      report["archive_plan"]["uninspected"])

    def test_invalid_run_id_cannot_match_a_pointer_to_another_directory(self):
        from hashlib import sha256
        report = self.root / "unrelated/bad/report.json"
        report.parent.mkdir(parents=True)
        report.write_text('{"run":"bad","engine":"private-research-1","status":"complete"}')
        (self.root / "latest.json").write_text(json.dumps({
            "run": "bad", "report_sha256": sha256(report.read_bytes()).hexdigest()}))
        self.cli()
        plan = self.plan()
        self.assertEqual(plan["references"]["latest.json"][0]["status"], "unresolved")
        self.assertEqual(plan["bundle_copies"], [])

    def test_unknown_report_engine_under_a_run_directory_is_disclosed(self):
        directory = self.root / "runs" / ("a" * 32)
        directory.mkdir(parents=True)
        report = directory / "report.json"
        report.write_text('{"engine":"unknown"}')
        self.cli()
        plan = self.plan()
        self.assertIn({"path": str(report.relative_to(self.root)), "reason": "unknown_bundle"},
                      plan["uninspected"])

    @unittest.skipIf(os.geteuid() == 0, "root can read mode-000 files")
    def test_unreadable_file_keeps_size_and_is_listed_in_the_plan(self):
        path = self.root / "report.json"
        path.write_bytes(b"{}")
        path.chmod(0)
        try:
            self.cli(expected=2)
            report = json.loads(self.output.read_bytes())
        finally:
            path.chmod(0o600)
        self.assertEqual(report["total_bytes"], 2)
        self.assertIn({"path": "report.json", "reason": "read_error"},
                      report["archive_plan"]["uninspected"])

    def test_parent_reference_count_is_distinct_per_owner(self):
        digest = "a" * 64
        (self.root / "report.json").write_text(json.dumps({"quality": {
            "revision_parent_evidence": {"version": 1, "snapshots": [digest, digest]}}}))
        self.cli()
        refs = self.plan()["references"]
        self.assertEqual(len(refs["report.json"]), 1)

    def test_market_receipts_require_their_original_snapshot_location(self):
        from hashlib import sha256
        digest = sha256(b"prices").hexdigest()
        snapshot = f"feed/{digest}.csv"
        (self.root / "copy.csv").write_bytes(b"prices")
        (self.root / "prices/receipts").mkdir(parents=True)
        owners = ["prices/latest-twse.json", "prices/receipts/receipt.json"]
        for owner in owners:
            (self.root / owner).write_text(json.dumps({"raw_sha256": digest, "snapshot_path": snapshot}))
        self.cli()
        refs = self.plan()["references"]
        for owner in owners:
            ref = refs[owner][0]
            self.assertEqual(ref["status"], "unresolved")
            self.assertEqual(ref["expected_path"], f"prices/{snapshot}")
        original = self.root / "prices" / snapshot
        original.parent.mkdir()
        original.write_bytes(b"prices")
        next_report = self.base / "next.json"
        self.cli(output=next_report)
        refs = self.plan(next_report)["references"]
        self.assertTrue(all(refs[owner][0]["status"] == "matched_bytes" for owner in owners))

    def test_market_pointer_requires_receipt_at_declared_path_with_filename_digest(self):
        from hashlib import sha256
        digest = sha256(b"{}").hexdigest()
        filename = f"receipts/{digest}.json"
        owner = self.root / "latest-twse.json"
        owner.write_text(json.dumps({"receipt_path": filename}))
        (self.root / "copy.json").write_bytes(b"{}")
        self.cli()
        refs = self.plan()["references"]
        self.assertEqual(refs[owner.name][0]["status"], "unresolved")
        self.assertEqual(refs[owner.name][0]["expected_path"], filename)
        (self.root / "receipts").mkdir()
        (self.root / filename).write_bytes(b"{}")
        output = self.base / "second.json"
        self.cli(output=output)
        refs = self.plan(output)["references"]
        self.assertEqual(refs[owner.name][0]["status"], "matched_bytes")

    def test_retrieval_manifests_require_the_csv_relative_to_each_manifest(self):
        from hashlib import sha256
        payload = {"datasets": [{"path": "raw/a.csv", "sha256": sha256(b"csv").hexdigest()}]}
        owners = ["batch/retrieval_manifest.json", "batch/retrieval-001.json"]
        (self.root / "batch").mkdir()
        for name in owners:
            (self.root / name).write_text(json.dumps(payload))
        (self.root / "a.csv").write_bytes(b"csv")
        self.cli()
        refs = self.plan()["references"]
        for name in owners:
            self.assertEqual(refs[name][0]["status"], "unresolved")
            self.assertEqual(refs[name][0]["expected_path"], "batch/raw/a.csv")

    def test_event_named_latest_can_reference_runs_in_another_directory(self):
        from hashlib import sha256
        run = "b" * 32
        folder = self.root / "runs" / run
        folder.mkdir(parents=True)
        report = folder / "report.json"
        report.write_text(json.dumps({"engine": "private-research-1", "status": "complete", "run": run}))
        event = self.root / "events/latest.json"
        event.parent.mkdir()
        event.write_text(json.dumps({"inputs": [{"run": run, "report_sha256": sha256(report.read_bytes()).hexdigest()}]}))
        self.cli()
        self.assertEqual(self.plan()["bundle_copies"][0]["referenced_by"], ["events/latest.json"])

    def test_receipts_directory_name_cannot_change_the_snapshot_root(self):
        from hashlib import sha256
        digest = sha256(b"prices").hexdigest()
        snapshot = f"feed/{digest}.csv"
        market = self.root / "receipts"
        receipts = market / "receipts"
        receipts.mkdir(parents=True)
        payload = json.dumps({"snapshot_path": snapshot, "raw_sha256": digest})
        (market / "latest-twse.json").write_text(payload)
        (receipts / "receipt.json").write_text(payload)
        (self.root / "feed").mkdir()
        (self.root / snapshot).write_bytes(b"prices")
        (receipts / "feed").mkdir()
        (receipts / snapshot).write_bytes(b"prices")
        self.cli()
        refs = self.plan()["references"]
        self.assertEqual(refs["receipts/latest-twse.json"][0]["status"], "unresolved")
        self.root = receipts
        output = self.base / "receipt-only.json"
        self.cli(output=output)
        self.assertEqual(self.plan(output)["references"]["receipt.json"][0]["status"], "unresolved")

    def test_damaged_evidence_references_remain_visible(self):
        (self.root / "report.json").write_text(json.dumps({"quality": {
            "snapshots": [{"revision_path": "revisions/missing.json"}],
            "revision_parent_evidence": {"version": 1, "snapshots": ["bad"]}}}))
        (self.root / "prices.json").write_text('{"snapshot_path":"missing.csv"}')
        self.cli()
        refs = self.plan()["references"]
        self.assertEqual({row["field"] for rows in refs.values() for row in rows},
                         {"snapshot_path", "revision_path", "target_snapshot_sha256"})
        self.assertTrue(all(row["status"] == "unresolved" for rows in refs.values() for row in rows))

    def test_database_in_another_backup_cannot_satisfy_a_missing_database(self):
        from hashlib import sha256
        (self.root / "backups/a").mkdir(parents=True)
        (self.root / "backups/b").mkdir()
        (self.root / "backups/b/database.sqlite").write_bytes(b"db")
        manifest = {"schema_version": "private-sqlite-backup-1", "sha256": sha256(b"db").hexdigest()}
        (self.root / "backups/a/manifest.json").write_text(json.dumps(manifest))
        self.cli()
        ref = self.plan()["references"]["backups/a/manifest.json"][0]
        self.assertEqual(ref["status"], "unresolved")
        self.assertEqual(ref["expected_path"], "backups/a/database.sqlite")

    def test_single_backup_directory_enforces_backup_budget(self):
        self.root = self.root / "backups" / ("f" * 32)
        self.root.mkdir(parents=True)
        (self.root / "database.sqlite").write_bytes(b"db")
        (self.root / "manifest.json").write_bytes(b"{}")
        self.cli("--budget", "backup=0")
        report = json.loads(self.output.read_bytes())
        self.assertEqual(report["bytes_by_category"]["backup"], 4)
        self.assertEqual(report["budget_exceeded"][0]["excess_bytes"], 4)

    def test_missing_version_hash_and_null_receipt_still_have_unresolved_references(self):
        run = "a" * 32
        (self.root / "latest.json").write_text(json.dumps({"run": run}))
        (self.root / "events.json").write_text(json.dumps({"inputs": [{"run": run}]}))
        (self.root / "latest-twse.json").write_text('{"receipt_path":null}')
        self.cli()
        refs = self.plan()["references"]
        self.assertEqual(set(refs), {"latest.json", "events.json", "latest-twse.json"})
        for rows in refs.values():
            self.assertEqual(rows[0]["status"], "unresolved")

    def test_hash_without_a_required_location_never_matches_a_copy(self):
        from hashlib import sha256
        (self.root / "copy.csv").write_bytes(b"prices")
        digest = sha256(b"prices").hexdigest()
        (self.root / "retrieval_manifest.json").write_text(json.dumps({"datasets": [{"sha256": digest}]}))
        (self.root / "latest-twse.json").write_text(json.dumps({"snapshot_path": None, "raw_sha256": digest}))
        self.cli()
        plan = self.plan()
        self.assertTrue(all(row["status"] == "unresolved"
                            for rows in plan["references"].values() for row in rows))
        self.assertEqual(plan["content_paths"][digest], ["copy.csv"])

    def test_fixed_bundle_files_keep_their_locations_even_if_path_field_is_missing(self):
        from hashlib import sha256
        (self.root / "copy.json").write_bytes(b"{}")
        checksum = sha256(b"{}").hexdigest()
        (self.root / "report.json").write_text(json.dumps({
            "research_facts": {"sha256": checksum}, "research_alerts": {"sha256": checksum}}))
        self.cli()
        refs = self.plan()["references"]["report.json"]
        self.assertEqual({ref.get("expected_path"): ref["status"] for ref in refs},
                         {"alerts.json": "unresolved", "research-facts.json": "unresolved"})

    def test_revision_path_takes_precedence_over_general_path(self):
        from hashlib import sha256
        (self.root / "copy.json").write_bytes(b"{}")
        sha = sha256(b"{}").hexdigest()
        (self.root / "report.json").write_text(json.dumps({"quality": {"snapshots": [
            {"sha256": sha, "path": "copy.json", "revision_path": f"revisions/{sha}.json"}]}}))
        self.cli()
        ref = self.plan()["references"]["report.json"][0]
        self.assertEqual(ref["status"], "unresolved")

    def test_direct_scan_of_data_requires_the_graph_in_its_original_location(self):
        from hashlib import sha256
        self.root = self.root / "data"
        self.root.mkdir()
        (self.root / "copy.json").write_bytes(b"{}")
        manifest = {"stocks": [{"path": "data/stocks/1000/graph.json", "sha256": sha256(b"{}").hexdigest()}]}
        (self.root / "manifest.json").write_text(json.dumps(manifest))
        self.cli()
        ref = self.plan()["references"]["manifest.json"][0]
        self.assertEqual(ref["status"], "unresolved")
        self.assertEqual(ref["expected_path"], "stocks/1000/graph.json")

    def test_event_json_without_a_filename_extension_keeps_its_inputs(self):
        pointer = {"run": "a" * 32, "report_sha256": "1" * 64}
        (self.root / "study-001").write_text(json.dumps({"inputs": [pointer]}))
        self.cli()
        ref = self.plan()["references"]["study-001"][0]
        self.assertEqual(ref["run"], pointer["run"])
        self.assertEqual(ref["status"], "unresolved")

    def test_extensionless_json_over_parse_budget_is_disclosed(self):
        report = self.root / "study-002"
        report.write_bytes(b" " * (1024 * 1024) + b'{"notes":"' + b"x" * (8 * 1024 * 1024) + b'"}')
        self.cli()
        self.assertEqual(self.plan()["uninspected"], [{"path": "study-002", "reason": "json_size_budget"}])

    def test_report_and_facts_resolve_the_same_revision_only_in_their_bundle(self):
        from hashlib import sha256
        sha = sha256(b"{}").hexdigest()
        snapshot = {"sha256": sha, "revision_path": f"revisions/{sha}.json"}
        (self.root / "report.json").write_text(json.dumps({"quality": {"snapshots": [snapshot]}}))
        (self.root / "research-facts.json").write_text(json.dumps({"normalized_snapshots": [snapshot]}))
        (self.root / "copy.json").write_bytes(b"{}")
        self.cli()
        (self.root / "revisions").mkdir()
        (self.root / snapshot["revision_path"]).write_bytes(b"{}")
        output = self.base / "complete.json"
        self.cli(output=output)
        for owner in ("report.json", "research-facts.json"):
            self.assertEqual(self.plan()["references"][owner][0]["status"], "unresolved")
            self.assertEqual(self.plan(output)["references"][owner][0]["status"], "matched_bytes")

    def test_nested_notices_and_report_share_the_version_parent_index(self):
        from hashlib import sha256
        parent = sha256(b"{}").hexdigest()
        (self.root / "copy.json").write_bytes(b"{}")
        (self.root / "revisions").mkdir()
        snapshots = []
        for target in (parent, "previous"):
            if target == "previous":
                target = snapshots[0]["sha256"]
            body = json.dumps({"source_revision": {"target_snapshot_sha256": target}}).encode()
            digest = sha256(body).hexdigest()
            filename = f"revisions/{digest}.json"
            snapshots.append({"sha256": digest, "revision_path": filename})
            (self.root / filename).write_bytes(body)
        report = {"quality": {"snapshots": snapshots,
                              "revision_parent_evidence": {"version": 1, "snapshots": [parent]},
                              "source_revisions": [{"notice": {"target_snapshot_sha256": parent}}]}}
        (self.root / "report.json").write_text(json.dumps(report))
        self.cli()
        refs = self.plan()["references"]
        targets = [r for r in refs["report.json"] if r["field"] == "target_snapshot_sha256"]
        self.assertEqual([r["status"] for r in targets], ["unresolved"])
        self.assertEqual(refs[snapshots[0]["revision_path"]], targets)
        self.assertEqual(refs[snapshots[1]["revision_path"]][0]["expected_path"], snapshots[0]["revision_path"])
        self.assertEqual(refs[snapshots[1]["revision_path"]][0]["status"], "matched_bytes")

    def test_previous_errors_cannot_be_hidden_by_a_complete_flag(self):
        self.cli()
        previous = json.loads(self.output.read_bytes())
        previous["scan_errors"] = [{"path": "missing"}]
        self.output.write_text(json.dumps(previous))
        self.cli("--previous", self.output, output=self.base / "second.json", expected=2)

    def test_snapshot_aliases_cannot_substitute_other_versions_for_indexed_evidence(self):
        from hashlib import sha256
        parent = sha256(b"{}").hexdigest()
        notice = sha256(b"[]").hexdigest()
        (self.root / "parent.json").write_bytes(b"{}")
        (self.root / "notice.json").write_bytes(b"[]")
        snapshots = [{"sha256": parent}, {"sha256": notice, "revision_path": f"revisions/{notice}.json"}]
        report = {"quality": {"snapshots": snapshots, "source_revisions": [{"snapshot_sha256": notice}],
                              "revision_parent_evidence": {"version": 1, "snapshots": [parent]}}}
        facts = {"normalized_snapshots": snapshots, "facts": [{"input_snapshot_sha256": notice}]}
        (self.root / "report.json").write_text(json.dumps(report))
        (self.root / "research-facts.json").write_text(json.dumps(facts))
        self.cli()
        for owner in ("report.json", "research-facts.json"):
            refs = self.plan()["references"][owner]
            self.assertTrue(all(ref["status"] == "unresolved" for ref in refs))
            self.assertEqual({ref["expected_path"] for ref in refs},
                             {f"revision_parents/{parent}.json", f"revisions/{notice}.json"})

    def test_financial_review_preserves_each_original_file_hash(self):
        from hashlib import sha256
        body = b"{}\n"
        digest = sha256(body).hexdigest()
        (self.root / "original.json").write_bytes(body)
        (self.root / "review.json").write_text(json.dumps({
            "raw_file_sha256": {"input": digest, "reference": "0" * 64}}))
        self.cli()
        refs = self.plan()["references"]["review.json"]
        self.assertEqual({r["field"]: r["status"] for r in refs},
                         {"raw_file_sha256.input": "matched_bytes", "raw_file_sha256.reference": "unresolved"})

    def test_growth_requires_consistent_sizes_for_files_and_aliases(self):
        (self.root / "a").write_bytes(b"123")
        os.link(self.root / "a", self.root / "b")
        self.cli()
        body = self.output.read_bytes()
        for index, size in ((0, None), (0, -1), (0, 4), (1, 0)):
            with self.subTest(index=index, size=size):
                report = json.loads(body)
                row = report["files"][index]
                if size is None:
                    del row["size_bytes"]
                else:
                    row["size_bytes"] = size
                self.output.write_text(json.dumps(report))
                self.cli("--previous", self.output, output=self.base / f"{index}-{size}.json", expected=2)

    def test_model_provenance_requires_the_snapshot_file_under_the_cache(self):
        from hashlib import sha256
        (self.root / "other.json").write_bytes(b"{}")
        files = {"1_Pooling/config.json": {"sha256": sha256(b"{}").hexdigest()}}
        (self.root / "model-provenance.json").write_text(json.dumps({"files": files}))
        self.cli()
        ref = self.plan()["references"]["model-provenance.json"][0]
        self.assertEqual(ref["status"], "unresolved")
        self.assertEqual(ref["expected_path"], "snapshot/1_Pooling/config.json")

    def test_universe_keeps_each_input_hash(self):
        inputs = {"TW50": "a" * 64, "ETF:009816": "b" * 64}
        (self.root / "universe.json").write_text(json.dumps({"input_sha256": inputs}))
        self.cli()
        refs = self.plan()["references"]["universe.json"]
        self.assertEqual({r["field"]: r["sha256"] for r in refs},
                         {"input_sha256.TW50": "a" * 64, "input_sha256.ETF:009816": "b" * 64})

    def test_evidence_indexes_match_their_own_relative_files(self):
        from hashlib import sha256
        (self.root / "other.csv").write_bytes(b"evidence")
        entry = {"path": "source.csv", "sha256": sha256(b"evidence").hexdigest()}
        cases = {"market-reference-1.0": {"evidence": [entry]},
                 "financial-unit-evidence-1.0": {"decisions": [{"references": [entry]}]},
                 "market-calendar-1": {"entries": [entry]}, "market-gap-evidence-1": {"entries": [entry]}}
        for name, data in cases.items():
            (self.root / name).write_text(json.dumps(dict(data, schema_version=name)))
        (self.root / "actions.json").write_text(json.dumps([{"id": 11633, "sha256": entry["sha256"]}]))
        self.cli()
        refs = self.plan()["references"]
        for name in cases:
            self.assertEqual(refs[name][0]["status"], "unresolved")
            self.assertEqual(refs[name][0]["expected_path"], "source.csv")
        self.assertEqual(refs["actions.json"][0]["expected_path"], "11633.response")

    def test_overflow_in_model_metadata_does_not_break_capacity_accounting(self):
        run = "a" * 32
        (self.root / run).mkdir()
        data = ('{"engine":"private-research-1","status":"complete","run":"' + run +
                '","configuration":{"analysis":{"mode":"semantic","revision":1e999}}}')
        (self.root / run / "report.json").write_text(data)
        self.cli()
        self.assertEqual(json.loads(self.output.read_bytes())["total_bytes"], len(data))
        self.assertIn({"path": f"{run}/report.json", "reason": "invalid_json"}, self.plan()["uninspected"])

    def test_prior_report_cannot_reassign_file_categories_and_hide_the_change(self):
        (self.root / "history.db").write_bytes(b"123")
        self.cli()
        previous = json.loads(self.output.read_bytes())
        previous["files"][0]["category"] = "raw"
        previous["bytes_by_category"].update(database=0, raw=3)
        self.output.write_text(json.dumps(previous))
        self.cli("--previous", self.output, output=self.base / "second.json", expected=2)

    def test_truncated_response_hash_requires_its_captured_fragment(self):
        from hashlib import sha256
        fragment = sha256(b"partial").hexdigest()
        (self.root / "copy.csv").write_bytes(b"partial")
        (self.root / "retrieval-failure-001.json").write_text(json.dumps({"failure": {
            "path": "failures/fragment", "captured_sha256": fragment, "sha256": None}}))
        self.cli()
        refs = self.plan()["references"]["retrieval-failure-001.json"]
        self.assertEqual({r["field"]: r["status"] for r in refs}["captured_sha256"], "unresolved")
