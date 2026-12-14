"""Offline capacity diagnostics through the research and benchmark interfaces."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from local.model_check import fixture
from local.research import run
from local.tests.test_model_check import Encoder


def cold_run(root):
    from local.capacity_benchmark import measure_phase, write_workload
    digest = write_workload(root/'input.json', 6, 20261119)
    row = measure_phase(root, max_pairs=15, encoder_loader=lambda *args: Encoder())
    return dict(row, input_sha256=digest)


class CapacityTests(unittest.TestCase):
    def test_research_reports_only_work_performed_in_this_run(self):
        ticks = [0.]

        class TimedEncoder(Encoder):
            def encode(self, texts, batch_size):
                ticks[0] += 3
                return super().encode(texts, batch_size)

        def load(name, revision):
            ticks[0] += 7
            return TimedEncoder()

        with TemporaryDirectory() as directory, patch('time.perf_counter', lambda: ticks[0]):
            root = Path(directory)
            source = root / 'input.json'
            source.write_text(json.dumps(fixture()))
            options = dict(history_db=root / 'ledger.db', output_root=root / 'runs',
                           analysis='semantic', revision='test', encoder_loader=load)
            cold = run(source, ['1000', '1001', '1002'], **options)['analysis']
            hot = run(source, ['1000', '1001', '1002'], **options)['analysis']
            self.assertEqual((cold['model_load_seconds'], cold['encode_seconds']), (7, 3))
            self.assertGreaterEqual(cold['pair_cpu_seconds'], 0)
            self.assertEqual((hot['model_load_seconds'], hot['encode_seconds'], hot['pair_cpu_seconds']), (0, 0, 0))

    def test_full_sort_verifier_detects_missing_extra_and_wrong_score(self):
        from local.capacity_benchmark import compare_exact
        import numpy as np

        # A and C are orthogonal. B lies halfway between them; A wins its tie.
        vectors = np.array([[1., 0.], [1., 1.], [0., 1.]])
        observed = {('A', 'B'): .70, ('A', 'C'): .25}
        result = compare_exact(['A', 'B', 'C'], vectors, observed, top_k=1, threshold=.1)
        self.assertEqual((result['expected_pairs'], result['missing_pairs'], result['extra_pairs']), (2, 1, 1))
        self.assertEqual(result['recall'], .5)
        self.assertAlmostEqual(result['max_absolute_score_error'], 2**-.5 - .70)
        self.assertFalse(result['passed'])

    def test_invalid_vector_cannot_pass_as_an_empty_baseline(self):
        from local.capacity_benchmark import compare_exact

        with self.assertRaisesRegex(ValueError, 'invalid baseline'):
            compare_exact(['A', 'B'], [[0., 0.], [1., 0.]], {}, top_k=1, threshold=1.)

    def test_saved_workload_and_phase_measurements_reproduce_cold_and_hot_search(self):
        from local.capacity_benchmark import write_workload, measure_phase, verify_phase

        with TemporaryDirectory() as directory:
            root = Path(directory)
            checksum = write_workload(root / 'input.json', 12, 20261119)
            self.assertEqual(write_workload(root / 'repeat.json', 12, 20261119), checksum)
            for mode, encoded, hits, pairs in [('cold', 12, 0, 66), ('hot', 0, 12, 0)]:
                row = measure_phase(root, max_pairs=66, encoder_loader=lambda *args: Encoder())
                exact = verify_phase(root, row, size=12, mode=mode)
                self.assertEqual((row['analysis']['encoded'], row['analysis']['cache_hits'],
                                  row['analysis']['pairs_evaluated']), (encoded, hits, pairs))
                self.assertEqual(exact['recall'], 1.)
                self.assertTrue(exact['passed'])
                self.assertGreater(row['peak_rss_bytes'], 0)
                self.assertGreater(row['bundle_json_bytes'], row['display_json_bytes'])

    def test_benchmark_refuses_any_overbudget_size_before_model_io_or_output(self):
        from local.capacity_benchmark import main

        with TemporaryDirectory() as directory:
            output = Path(directory) / 'new-results'
            with self.assertRaisesRegex(ValueError, '6 candidate pairs exceed budget 3'):
                main(['--sizes', '3', '4', '--max-pairs', '3', '--output', str(output),
                      '--model-cache', str(Path(directory) / 'absent')])
            self.assertFalse(output.exists())

    def test_cli_requires_new_private_destination_and_verified_offline_weights(self):
        from local.capacity_benchmark import main

        with TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / 'previous'
            old.mkdir()
            sentinel = old / 'latest.json'
            sentinel.write_bytes(b'preserve')
            options = ['--sizes', '3', '--model-cache', str(root / 'missing-cache'), '--output']
            with self.assertRaises(FileExistsError):
                main([*options, str(old)])
            self.assertEqual(sentinel.read_bytes(), b'preserve')
            with self.assertRaises(FileNotFoundError):
                main([*options, str(root / 'new')])


    def test_nonfinite_score_cannot_hide_behind_an_equal_pair(self):
        from local.capacity_benchmark import compare_exact
        result = {('A', 'B'): 1., ('A', 'C'): float('nan'), ('B', 'C'): 1.}
        with self.assertRaisesRegex(ValueError, 'score'):
            compare_exact(['A', 'B', 'C'], [[1., 0.]]*3, result, top_k=2, threshold=.5)

    def test_saved_phase_rejects_database_outside_the_audited_bundle(self):
        from local.capacity_benchmark import verify_phase
        with TemporaryDirectory() as directory:
            root = Path(directory)
            row = cold_run(root)
            with (root/'runs'/row['run']/'graph.db').open('ab') as db:
                db.write(b'changed')
            with self.assertRaisesRegex(ValueError, 'database_checksum_mismatch'):
                verify_phase(root, row, size=6, mode='cold')

    def test_browser_input_requires_cold_and_hot_for_each_requested_size(self):
        from local.capacity_benchmark import hot_bundles
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'summary.json').write_text(json.dumps({'passed': True, 'sizes': [3], 'phases': []}))
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                hot_bundles(root)

    def test_oversized_research_preserves_existing_benchmark_without_loading(self):
        from local.bundle_audit import audit_bundle
        from local.capacity_benchmark import write_workload
        from local.model_check import REVISION
        with TemporaryDirectory() as directory:
            root = Path(directory)
            original = cold_run(root)
            latest = root/'runs/latest.json'
            before = latest.read_bytes()
            write_workload(root/'larger.json', 7, 20261119)
            with self.assertRaisesRegex(ValueError, '21 candidate pairs exceed budget 15'):
                run(root/'larger.json', ['1000', '1001', '1002'], history_db=root/'ledger.db',
                    output_root=root/'runs', analysis='semantic', revision=REVISION,
                    max_pairs=15, encoder_loader=lambda *args: self.fail('loaded model despite pair budget'))
            self.assertEqual(latest.read_bytes(), before)
            audit_bundle(root/'runs', original['run'], expected_report_sha=original['report_sha256'])

    def test_browser_rejects_a_cold_run_presented_as_hot(self):
        from local.capacity_benchmark import hot_bundles, verify_phase
        with TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root/'6'
            folder.mkdir()
            row = cold_run(folder)
            exact = verify_phase(folder, row, size=6, mode='cold')
            phases = [dict(row, documents=6, mode=mode, exact=exact)
                      for mode in ('cold', 'hot')]
            (root/'summary.json').write_text(json.dumps(dict(passed=True, phases=phases, seed=20261119, sizes=[6])))
            with self.assertRaisesRegex(ValueError, 'hot cache work differs'):
                hot_bundles(root)

    def test_pair_override_does_not_bypass_the_research_input_limit(self):
        from local.capacity_benchmark import main
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(ValueError, 'workload.*input budget'):
                main(['--sizes', '1000000', '--max-pairs', '500000000000',
                      '--output', str(root/'bench'), '--model-cache', str(root/'not-loaded')])
            self.assertFalse((root/'bench').exists())

    def test_new_output_under_another_research_catalog_is_not_a_private_destination(self):
        from local.capacity_benchmark import main
        with TemporaryDirectory() as directory:
            root = Path(directory)
            phase = cold_run(root)
            catalog = root/'runs'
            for target in [catalog/'new', catalog/phase['run']/'data'/'new']:
                with self.subTest(target=target), self.assertRaisesRegex(ValueError, 'research catalog'):
                    main(['--sizes', '3', '--model-cache', str(root/'unused'), '--output', str(target)])
                self.assertFalse(target.exists())

    def test_measurements_cannot_add_files_to_a_different_model_snapshot(self):
        from local.capacity_benchmark import main
        with TemporaryDirectory() as directory:
            root = Path(directory)
            snapshot = root/'other'/'snapshot'
            snapshot.mkdir(parents=True)
            (snapshot.parent/'model-provenance.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, 'model cache'):
                main(['--sizes', '3', '--model-cache', str(root/'unused'),
                      '--output', str(snapshot/'benchmark')])
            self.assertEqual(list(snapshot.iterdir()), [])
