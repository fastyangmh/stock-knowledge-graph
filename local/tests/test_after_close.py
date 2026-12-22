import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, time, timedelta
from pathlib import Path
from unittest.mock import patch

from local.run_after_close import TZ, main, ready


class AfterCloseTests(unittest.TestCase):
    def test_cutoff_and_holiday(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"calendar.csv"
            p.write_text("date,is_open\n2026-11-16,1\n2026-11-17,0\n")
            with self.assertRaises(RuntimeError):ready(p,"2026-11-16",time(16,0))
            self.assertTrue(ready(p,"2026-11-16",time(18,30)))
            self.assertFalse(ready(p,"2026-11-17",time(18,30)))

    def test_publish_flag_fails_closed_before_pipeline(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            calendar=p/"calendar.csv"
            calendar.write_text("date,is_open\n2026-11-16,1\n")
            normalized=p/"normalized.json"
            normalized.write_text("{}")
            universe=p/"tw50.csv"
            universe.write_text("stock_id,effective_from,effective_to\nTW:2330,2026-01-01,\n")
            class Clock:
                def date(self):return type("Date",(),{"isoformat":lambda self:"2026-11-16"})()
                def time(self):return time(19,0)
            class FakeDateTime:
                @staticmethod
                def now(tz):return Clock()
            with patch("local.run_after_close.datetime",FakeDateTime):
                with self.assertRaisesRegex(RuntimeError,"not enabled"):
                    main_args=["--calendar",str(calendar),"--input",str(normalized),
                               "--universe",str(universe),"--publish"]
                    with patch("sys.argv",["after-close"]+main_args):
                        main()


class PreviewCoverageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.preview = self.root / "preview"
        self.input = self.root / "input.json"
        self.calendar = self.root / "calendar.csv"
        self.members = self.root / "members.csv"
        self.members.write_text("stock_id,effective_from,effective_to\n"
                                "TW:1000,2020-01-01,\nTW:1001,2020-01-01,\n"
                                "TW:1002,2020-01-01,2020-12-31\n")
        self.stocks = [dict(stock_id=f"TW:{n}", ticker=str(n), market="TW", name=f"Demo {n}")
                       for n in (1000, 1001, 1002)]

    def preview_run(self, payload, *, database=None):
        today = datetime.now(TZ).date()
        tomorrow = today + timedelta(days=1)
        self.calendar.write_text(f"date,is_open\n{today},1\n{tomorrow},1\n")
        self.input.write_text(json.dumps(payload))
        return subprocess.run([
            sys.executable, "-m", "local.run_after_close", "--cutoff", "00:00",
            "--calendar", str(self.calendar), "--input", str(self.input),
            "--universe", str(self.members), "--db", str(database or self.root / "preview.db"),
            "--preview-output", str(self.preview),
        ], capture_output=True, text=True)

    def preview_files(self):
        return {p.relative_to(self.preview): p.read_bytes()
                for p in self.preview.rglob("*") if p.is_file()}

    def check_active_stocks(self, manifest):
        self.assertEqual({s["stock_id"] for s in manifest["stocks"]}, {"TW:1000", "TW:1001"})

    def create_preview(self):
        initial = self.preview_run({"stocks": self.stocks})
        self.assertEqual(initial.returncode, 0, initial.stderr)

    def check_rejected_update(self, payload, message, *, database=None):
        self.create_preview()
        before = self.preview_files()
        self.check_active_stocks(json.loads(before[Path("manifest.json")]))

        result = self.preview_run(payload, database=database)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(message, result.stderr)
        self.assertEqual(self.preview_files(), before)

    def test_empty_input_cannot_reexport_old_stocks(self):
        self.check_rejected_update({}, "empty")

    def test_partial_input_cannot_borrow_a_missing_member_from_the_database(self):
        changed = dict(self.stocks[0], name="New name")
        self.check_rejected_update({"stocks": [changed, self.stocks[2]]}, "missing")

    def test_duplicate_active_stock_is_rejected(self):
        result = self.preview_run({"stocks": self.stocks + [dict(self.stocks[0], name="Conflict")]})
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("duplicate", result.stderr)
        self.assertFalse(self.preview.exists())

    def test_coverage_mode_requires_explicit_input_and_universe_for_all(self):
        for args in (["all", "--universe", str(self.members)],
                     ["all", "--input", str(self.input)],
                     ["export", "--universe", str(self.members), "--input", str(self.input)]):
            with self.subTest(args=args):
                db = self.root / "forbidden.db"
                result = subprocess.run([
                    sys.executable, "-m", "local.pipeline", *args, "--require-input-coverage",
                    "--db", str(db), "--output", str(self.preview),
                ], text=True, capture_output=True)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("--require-input-coverage", result.stderr)
                self.assertFalse(db.exists())

    def test_regular_pipeline_all_still_accepts_incremental_input(self):
        api = [sys.executable, "-m", "local.pipeline"]
        input_and_db_args = ["--db", str(self.root / "history.db"), "--input", str(self.input)]
        self.input.write_text(json.dumps({"stocks": self.stocks[:1]}))
        subprocess.run([*api, "import", *input_and_db_args], check=True, capture_output=True)
        self.input.write_text(json.dumps({"stocks": self.stocks[1:2]}))
        subprocess.run([*api, "all", *input_and_db_args, "--universe", str(self.members),
                        "--output", str(self.preview)], check=True, capture_output=True)
        self.check_active_stocks(json.loads((self.preview / "manifest.json").read_bytes()))

    def test_direct_coverage_mode_rejects_public_paths_before_opening_database(self):
        from local.pipeline import main as pipeline

        public = self.root / "data"
        public.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(public, target_is_directory=True)
        private = self.root / "local/private"
        private.mkdir(parents=True)
        (private / "alias").symlink_to(private / "other", target_is_directory=True)
        self.input.write_text(json.dumps({"stocks": self.stocks}))
        args = ["all", "--require-input-coverage", "--input", str(self.input),
                "--universe", str(self.members), "--db", str(private / "db")]
        with patch("local.pipeline.ROOT", self.root), patch("local.safety.ROOT", self.root):
            for paths in ([], ["--output", str(public)], ["--output", str(alias / "out")],
                          ["--output", str(private / "preview"), "--db", str(public / "db")],
                          ["--output", str(private / "missing/../alias")]):
                with self.subTest(paths=paths):
                    with self.assertRaises(ValueError):
                        pipeline(args + paths)
                    self.assertEqual(list(private.iterdir()), [private / "alias"])
                    self.assertEqual(list(public.iterdir()), [])

    def test_database_cannot_add_files_to_a_previous_preview(self):
        self.check_rejected_update({}, "database", database=self.preview / "history.db")

    def test_database_does_not_create_intermediate_directories_in_preview(self):
        path = self.preview / "unused/../../preview.db"
        self.check_rejected_update({}, "empty", database=path)
        self.assertFalse((self.preview / "unused").exists())

    def test_database_hard_link_into_preview_cannot_modify_files(self):
        self.create_preview()
        (self.preview / "aliased.db").hardlink_to(self.root / "preview.db")
        before = self.preview_files()
        result = self.preview_run({})
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(before == self.preview_files(), "preview database changed through hard link")
        self.assertIn("hard link", result.stderr)

    def test_preview_rejects_linked_sqlite_sidecars_before_opening(self):
        self.create_preview()
        before = self.preview_files()
        for suffix in ("-wal", "-shm", "-journal"):
            with self.subTest(suffix=suffix):
                db = self.root / ("other" + suffix + ".db")
                sidecar = db.with_name(db.name + suffix)
                sidecar.hardlink_to(self.preview / "manifest.json")
                result = self.preview_run({}, database=db)
                self.assertFalse(db.exists())
                self.assertIn("hard link", result.stderr)
                self.assertEqual(before, self.preview_files())
