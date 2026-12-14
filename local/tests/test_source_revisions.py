"""Synthetic source-issued notices through research and its saved bundle auditor."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from local.bundle_audit import audit_bundle
from local.research import run
from local.tests.test_research_history import T0, T1, T2, payload


class SourceRevisionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.runs = self.root / 'runs'
        self.base = payload()
        self.original = self.submit(self.base)

    def submit(self, data, **options):
        path = self.root / 'input.json'
        path.write_text(json.dumps(data))
        return run(path, options.pop('symbols', ['1000']), history_db=self.root / 'history.db', output_root=self.runs, **options)

    def notice(self, target, action='withdraw', *, observed=T1, value=2000, group='financial_metrics'):
        data = payload(observed, value)
        record = data[group][0]
        key = {field: record[field] for field in
               ('document_id', 'stock_id', 'metric', 'period_type', 'period_end', 'trade_date')
               if field in record and (group != 'documents' or field == 'document_id')}
        for name in ('documents', 'financial_metrics', 'chip_metrics'):
            data[name] = [record] if name == group and action != 'withdraw' else []
        data['stocks'] = data['stocks'][:1]
        data['source_revision'] = {
            'schema_version': 'source-revision-1', 'action': action, 'group': group, 'key': key,
            'source_id': 'synthetic', 'target_snapshot_sha256': target['registered_snapshot']['sha256'],
            'effective_at': observed, 'published_at': observed,
            'source_reference': 'fixture:notice/01', 'evidence': 'Synthetic notice with an explicit target and action.',
        }
        return data

    def values(self, report):
        bundle = audit_bundle(self.runs, report['run'])
        return [fact['value'] for fact in bundle.facts['facts']]

    def test_market_news_cannot_support_an_issuer_withdrawal(self):
        data = self.notice(self.original)
        data['source_revision']['source_reference'] = 'https://data.gov.tw/dataset/11546'
        with self.assertRaisesRegex(ValueError, 'news'):
            self.submit(data, enable_source_revisions=True)

    def test_withdrawal_replays_at_local_cutoff_and_old_bundle_remains_intact(self):
        old_report = self.runs / self.original['run'] / 'report.json'
        old_hash = hashlib.sha256(old_report.read_bytes()).hexdigest()
        data = self.notice(self.original)
        new = self.submit(data, enable_source_revisions=True)
        self.assertEqual(self.values(new), [])
        self.assertEqual(self.values(self.submit(data, known_at=self.original['known_at'])), [1000])
        self.assertEqual(self.values(self.original), [1000])
        self.assertEqual(hashlib.sha256(old_report.read_bytes()).hexdigest(), old_hash)
        entry, = new['quality']['source_revisions']
        self.assertEqual(entry['notice'], data['source_revision'])
        self.assertEqual(entry['recorded_at'], new['registered_snapshot']['recorded_at'])

    def test_correction_omission_late_input_withdrawal_and_republication(self):
        corrected = self.submit(self.notice(self.original, 'correct'), enable_source_revisions=True)
        self.assertEqual(self.values(corrected), [2000])
        omitted = payload(T2)
        omitted['financial_metrics'] = []
        self.assertEqual(self.values(self.submit(omitted)), [2000])
        withdraw = self.notice(corrected, observed=T2)
        gone = self.submit(withdraw)
        self.assertEqual(self.values(gone), [])
        repeated = self.submit(withdraw)
        self.assertFalse(repeated['registered_snapshot']['inserted'])
        self.assertEqual(repeated['registered_snapshot']['recorded_at'], gone['registered_snapshot']['recorded_at'])
        late = payload(T0)
        late['metadata']['note'] = 'late older copy'
        self.assertEqual(self.values(self.submit(late)), [])
        self.assertEqual(self.values(self.submit(payload('2020-01-10T00:00:00Z'))), [])
        restored = self.submit(self.notice(gone, 'republish', observed='2020-01-11T00:00:00Z', value=3500))
        self.assertEqual(self.values(restored), [3500])
        self.assertEqual(len(restored['quality']['source_revisions']), 3)

    def test_unresolved_targets_conflicts_and_unsupported_source_do_not_poison_retry(self):
        pointer = self.runs / 'latest.json'
        before = pointer.read_bytes()
        valid = self.notice(self.original)
        invalid = copy.deepcopy(valid)
        invalid['source_revision']['target_snapshot_sha256'] = '1' * 64
        with self.assertRaisesRegex(ValueError, 'target'):
            self.submit(invalid, enable_source_revisions=True)
        self.assertEqual(pointer.read_bytes(), before)
        wrong_source = copy.deepcopy(valid)
        wrong_source['source_revision']['source_id'] = wrong_source['sources'][0]['source_id'] = 'another'
        with self.assertRaisesRegex(ValueError, 'source|target'):
            self.submit(wrong_source, enable_source_revisions=True)
        bad_group = copy.deepcopy(valid)
        bad_group['source_revision']['group'] = 'market_price'
        with self.assertRaisesRegex(ValueError, 'unsupported'):
            self.submit(bad_group, enable_source_revisions=True)
        self.assertEqual(pointer.read_bytes(), before)
        first = self.submit(valid, enable_source_revisions=True)
        before = pointer.read_bytes()
        with self.assertRaisesRegex(ValueError, 'conflict|target'):
            self.submit(self.notice(self.original, 'correct'))
        self.assertEqual(pointer.read_bytes(), before)
        self.assertEqual(self.values(self.submit(valid)), [])
        self.assertEqual(self.values(first), [])

    def test_audit_rejects_falsified_notice_even_for_historical_unpinned_run(self):
        new = self.submit(self.notice(self.original), enable_source_revisions=True)
        path = self.runs / new['run'] / 'report.json'
        new = json.loads(path.read_bytes())
        new['quality']['source_revisions'][0]['notice']['evidence'] = 'unrelated text'
        path.write_text(json.dumps(new))
        with self.assertRaisesRegex(ValueError, 'revision'):
            audit_bundle(self.runs, new['run'])

    def test_document_and_chip_notices_keep_selection_and_original_evidence(self):
        base = payload(T1)
        base['chip_metrics'] = [{'stock_id': 'TW:1000', 'source_id': 'synthetic', 'metric': 'net_flow',
                                 'trade_date': '2020-01-02', 'value': 12, 'available_at': T1}]
        prior = self.submit(base)
        doc_notice = self.notice(prior, observed=T2, group='documents')
        gone = self.submit(doc_notice, enable_source_revisions=True)
        graph = audit_bundle(self.runs, gone['run']).graphs['TW:1000']
        self.assertFalse(any(node['type'] == 'financial' for node in graph['nodes']))
        chip_notice = copy.deepcopy(doc_notice)
        chip_notice['source_revision'].update(group='chip_metrics', key={
            'stock_id': 'TW:1000', 'metric': 'net_flow', 'trade_date': '2020-01-02'})
        removed = self.submit(chip_notice)
        self.assertEqual(self.values(removed), [1000])
        self.assertEqual(len(audit_bundle(self.runs, prior['run']).facts['facts']), 2)

    def test_migration_checks_legacy_bytes_and_does_not_rewrite_old_rows(self):
        import sqlite3
        with sqlite3.connect(self.root / 'history.db') as db:
            original_rows = list(db.execute('SELECT * FROM research_snapshots'))
        with self.assertRaisesRegex(ValueError, 'enable-source-revisions'):
            self.submit(self.notice(self.original))
        with sqlite3.connect(self.root / 'history.db') as db:
            db.execute("UPDATE research_snapshots SET payload_json=replace(payload_json, 'Synthetic A', 'Synthetic X')")
        with self.assertRaisesRegex(ValueError, 'legacy|prior snapshot'):
            self.submit(self.base, enable_source_revisions=True)
        with sqlite3.connect(self.root / 'history.db') as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 0)
            db.execute("UPDATE research_snapshots SET payload_json=?", (original_rows[0][3],))
        self.submit(self.base, enable_source_revisions=True)
        with sqlite3.connect(self.root / 'history.db') as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 1)
            self.assertEqual(list(db.execute('SELECT * FROM research_snapshots')), original_rows)

    def test_future_effective_withdrawal_keeps_current_value(self):
        data = self.notice(self.original)
        data['source_revision']['effective_at'] = '2099-01-02T00:00:00Z'
        new = self.submit(data, enable_source_revisions=True)
        self.assertEqual(self.values(new), [1000])
        self.assertEqual(new['quality']['source_revisions'], [])

    def test_restatement_cannot_change_source_provider_using_a_known_id(self):
        data = self.notice(self.original)
        data['sources'][0]['provider'] = 'Unrelated company'
        with self.assertRaisesRegex(ValueError, 'source'):
            self.submit(data, enable_source_revisions=True)

    def test_saved_event_keeps_its_first_baseline_after_source_withdrawal(self):
        from local.event_study import build
        from local.research_history import utc_now
        data = payload(T1)
        metric = dict(data['financial_metrics'][0], metric='monthly_revenue_yoy_pct', value=42, unit='percent')
        data['financial_metrics'].append(metric)
        trigger = self.submit(data, alerts=True)
        before = build(self.runs, utc_now())['categories']['monthly_revenue']['events']
        self.assertEqual(len(before), 1)
        withdrawal = self.notice(trigger, observed=T2)
        withdrawal['source_revision']['key']['metric'] = 'monthly_revenue_yoy_pct'
        self.submit(withdrawal, enable_source_revisions=True, alerts=True)
        after = build(self.runs, utc_now())['categories']['monthly_revenue']['events']
        self.assertEqual(after, before)

    def test_same_observation_and_registration_use_explicit_version_order(self):
        from unittest.mock import patch
        from local.research_history import canonical, utc_now
        clock = utc_now()
        with patch('local.research_history.utc_now', return_value=clock), patch('local.research.utc_now', return_value=clock):
            change = self.notice(self.original, 'correct', observed=T2)
            change['source_revision']['published_at'] = T1
            prior = self.submit(change, enable_source_revisions=True)
            withdrawal = self.notice(prior, observed=T2)
            # The child's content hash sorts before its causal parent.
            for n in range(1000):
                withdrawal['metadata']['fixture'] = n
                if hashlib.sha256(canonical(withdrawal)).hexdigest() < prior['registered_snapshot']['sha256']:
                    break
            self.assertEqual(self.values(self.submit(withdrawal)), [])

    def test_replacement_waits_until_document_publication(self):
        correction = self.notice(self.original, 'correct', group='documents')
        correction['documents'][0].update(title='Future correction', published_at='2099-01-01T00:00:00Z')
        saved = self.submit(correction, enable_source_revisions=True)
        bundle = audit_bundle(self.runs, saved['run'])
        doc, = [node for node in bundle.graphs['TW:1000']['nodes'] if node['id'] == 'doc:d1']
        self.assertEqual(doc['label'], 'Synthetic monthly report')
        self.assertEqual(saved['quality']['source_revisions'], [])

    def test_future_other_source_does_not_block_current_notice(self):
        future = payload(T1)
        future['sources'][0]['source_id'] = future['financial_metrics'][0]['source_id'] = 'other'
        future['documents'] = []
        future['financial_metrics'][0]['available_at'] = '2099-01-01T00:00:00Z'
        self.submit(future)
        result = self.submit(self.notice(self.original, observed=T2), enable_source_revisions=True)
        self.assertEqual(self.values(result), [])

    def test_unlinked_legacy_document_has_empty_revision_scope(self):
        unlinked = payload(T1)
        del unlinked['documents'][0]['stock_ids']
        prior = self.submit(unlinked)
        with self.assertRaisesRegex(ValueError, 'stock coverage'):
            self.submit(self.notice(prior, observed=T2, group='documents'), enable_source_revisions=True)

    def test_withdrawn_document_cannot_reappear_under_another_stock(self):
        self.submit(self.notice(self.original, group='documents'), enable_source_revisions=True)
        moved = payload(T2)
        moved['documents'][0]['stock_ids'] = ['TW:1001']
        result = self.submit(moved, symbols=['1001'])
        graph = audit_bundle(self.runs, result['run']).graphs['TW:1001']
        self.assertNotIn('doc:d1', [node['id'] for node in graph['nodes']])

    def test_multiple_large_corrections_can_be_archived_and_audited(self):
        from unittest.mock import patch
        # Exercise the per-file limit using smaller documents; each envelope fits.
        previous = self.original
        with patch('local.bundle_audit.MAX_INPUT_BYTES', 32768):
            for when in (T1, T2):
                data = self.notice(previous, 'correct', observed=when, group='documents')
                data['documents'][0]['content'] = when + 'x' * 20000
                previous = self.submit(data, enable_source_revisions=True)
                bundle = audit_bundle(self.runs, previous['run'])
                doc, = [n for n in bundle.graphs['TW:1000']['nodes'] if n['id'] == 'doc:d1']
                self.assertEqual(doc['description'], data['documents'][0]['content'][:240])

    def test_failed_staged_bundle_does_not_commit_new_notice(self):
        from unittest.mock import patch
        correction = self.notice(self.original, 'correct', group='documents')
        correction['documents'][0]['content'] = 'large revision' * 2000
        with patch('local.bundle_audit.MAX_INPUT_BYTES', 16000):
            with self.assertRaisesRegex(ValueError, 'size_budget'):
                self.submit(correction, enable_source_revisions=True)
        accepted = self.submit(correction, enable_source_revisions=True)
        self.assertTrue(accepted['registered_snapshot']['inserted'])
        self.assertEqual(self.values(accepted), [1000])

    def test_audit_rejects_stale_visible_document_after_withdrawal_or_correction(self):
        import shutil
        correction = self.notice(self.original, 'correct', group='documents')
        correction['documents'][0]['title'] = 'New title'
        changed = self.submit(correction, enable_source_revisions=True)
        gone = self.submit(self.notice(changed, group='documents', observed=T2))
        for saved in (changed, gone):
            with self.subTest(run=saved['run']):
                directory = self.runs / saved['run']
                shutil.copytree(self.runs / self.original['run'] / 'data', directory / 'data', dirs_exist_ok=True)
                saved['manifest_sha256'] = hashlib.sha256((directory / 'data/manifest.json').read_bytes()).hexdigest()
                (directory / 'report.json').write_text(json.dumps(saved))
                with self.assertRaisesRegex(ValueError, 'revision'):
                    audit_bundle(self.runs, saved['run'])

    def test_notice_updates_only_the_named_record(self):
        withdrawal = self.notice(self.original)
        withdrawal['stocks'][0]['name'] = 'Stale name copied on the notice'
        result = self.submit(withdrawal, enable_source_revisions=True)
        graph = audit_bundle(self.runs, result['run']).graphs['TW:1000']
        stock, = [node for node in graph['nodes'] if node['type'] == 'stock']
        original = audit_bundle(self.runs, self.original['run']).graphs['TW:1000']
        old_stock, = [node for node in original['nodes'] if node['type'] == 'stock']
        self.assertEqual(stock['label'], old_stock['label'])

    def test_same_notice_seen_again_keeps_first_registration_and_version(self):
        data = self.notice(self.original)
        first = self.submit(data, enable_source_revisions=True)
        repeated = copy.deepcopy(data)
        repeated["metadata"]["observed_at"] = T2
        second = self.submit(repeated)
        self.assertFalse(second["registered_snapshot"]["inserted"])
        for field in ("sha256", "observed_at", "recorded_at"):
            self.assertEqual(second["registered_snapshot"][field], first["registered_snapshot"][field])
        self.assertEqual(self.values(second), [])
        self.assertEqual(len(second["quality"]["source_revisions"]), 1)

    def test_replay_preserves_optional_period_type_of_existing_chip_rows(self):
        import sqlite3
        from local.research_history import record_snapshot, replay, utc_now

        data = payload()
        trade = {"stock_id":"TW:1000","source_id":"synthetic","metric":"shares",
                 "trade_date":"2019-12-31","unit":"share","available_at":T0}
        data["chip_metrics"] = [{**trade,"period_type":"day","value":10},
                               {**trade,"period_type":"month","value":100}]
        with sqlite3.connect(":memory:") as db:
            record_snapshot(db, data)
            rows, _ = replay(db, {"TW:1000"}, utc_now())
        self.assertEqual({row["period_type"]:row["value"] for row in rows["chip_metrics"]},
                         {"day":10,"month":100})

    def test_first_withdrawal_preserves_auditable_original_row_and_stock_scope(self):
        notice = self.notice(self.original)
        report = self.submit(notice, enable_source_revisions=True)
        target = self.original["registered_snapshot"]["sha256"]
        file = self.runs/report["run"]/"revision_parents"/(target+".json")
        self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(), target)
        self.assertEqual(json.loads(file.read_bytes()), self.base)
        bundle = audit_bundle(self.runs, report["run"])
        self.assertEqual(bundle.summary()["revision_parent_evidence"], "verified")

    def test_duplicate_migration_checks_size_before_reading_existing_body(self):
        import sqlite3
        from unittest.mock import patch
        from local.research_history import record_snapshot

        with sqlite3.connect(":memory:") as db:
            record_snapshot(db, self.base)
            queries = []
            db.set_trace_callback(queries.append)
            with patch("local.research_history.MAX_REPLAY_BYTES", 1):
                with self.assertRaisesRegex(ValueError, "budget"):
                    record_snapshot(db, self.base, enable_source_revisions=True)
            self.assertFalse(any("payload_json" in query and "SELECT" in query
                                 and "length(" not in query for query in queries))
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 0)

    def test_parent_index_must_declare_a_supported_evidence_format(self):
        path = self.runs/self.original["run"]/"report.json"
        report = json.loads(path.read_bytes())
        report["quality"]["revision_parent_evidence"] = None
        path.write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, "revision_parent"):
            audit_bundle(self.runs, self.original["run"])

    def test_archive_replays_reobserved_notice_and_preserves_each_original_input(self):
        from local.portable_backup import main
        notice = self.notice(self.original)
        source = self.root / 'input.json'
        source.rename(self.root / 'base.json')
        self.submit(notice, enable_source_revisions=True)
        source.rename(self.root / 'first.json')
        notice['metadata']['observed_at'] = T2
        self.submit(notice)
        bundle = self.root / 'backup'
        main(['create', '--ledger', str(self.root / 'history.db'), '--runs', str(self.runs),
              '--input', str(self.root / 'base.json'), '--input', str(self.root / 'first.json'),
              '--input', str(source), '--output', str(bundle)])
        main(['verify', '--bundle', str(bundle)])
        for name in ('base.json', 'first.json', 'input.json'):
            self.assertEqual((self.root / name).read_bytes(), (bundle / 'payload/inputs' / name).read_bytes())
