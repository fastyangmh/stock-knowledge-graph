"""Synthetic, offline notes exercise the reviewed issuer layout through CLI and audit."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from local.bundle_audit import audit_bundle
from local.tests.quarterly_fixtures import research, stock_node


class CashflowTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.notes = self.root / 'notes.json'
        self.output = self.root / 'normalized.json'
        prefix = ('https://www.sas-globalwafers.com/wp-content/uploads/2025/11/'
                  'GlobalWafers_2025Q3-consolidated-financial-statement_')
        self.data = dict(schema_version='issuer-cashflow-notes-v1', symbol='6488',
                         period_end='2025-09-30', observed_at='2025-11-20T08:00:00Z', editions=[])
        for language, values in [('CN', ['(1,234)', '0', '--', '35', '19', '(16)']),
                                 ('EN', ['-1234', '0', '-', '35', '19', '-16'])]:
            metrics = ['operating_cash_flow', 'investing_cash_flow', 'financing_cash_flow',
                       'opening_cash_equivalents', 'closing_cash_equivalents', 'net_change_cash_equivalents']
            cells = {metric: dict(locator=f'page 7, test column, {metric}', raw_value=value)
                     for metric, value in zip(metrics, values, strict=True)}
            self.data['editions'].append(dict(
                url=prefix+language+'.pdf', cells=cells, retrieved_at='2025-11-18T08:00:00Z',
                view_sha256=('a' if language == 'CN' else 'b') * 64,
                context=dict(period_start='2025-01-01', period_end='2025-09-30', unit='TWD_thousands',
                             statement_scope='consolidated', report_basis='cumulative')))

    def normalize(self):
        from local.quarterly_cashflow import main
        body = json.dumps(self.data).encode()
        self.notes.write_bytes(body)
        main(['--notes', str(self.notes), '--sha256', hashlib.sha256(body).hexdigest(),
              '--output', str(self.output)])

    def test_review_checks_note_definition_even_when_both_sources_agree(self):
        from local.financial_review import review
        self.normalize()
        original = json.loads(self.output.read_bytes())
        self.assertEqual(review(original, original, ['6488'])['counts'], {'equal': 5})
        for fields in (dict(period_start='2025-07-01'), dict(period_type='month'),
                       dict(statement_scope='separate'), dict(unit='TWD'), dict(period_end='2025-06-30')):
            with self.subTest(fields=fields):
                data = copy.deepcopy(original)
                data['financial_metrics'][0].update(fields)
                self.assertEqual(review(data, data, ['6488'])['counts'],
                                 {'equal': 4, 'statement_definition_unverified': 1})

    def test_review_rejects_missing_or_conflicting_row_version_in_note_snapshot(self):
        from local.financial_review import review
        self.normalize()
        for version in (None, 'unrelated'):
            with self.subTest(version=version):
                data = json.loads(self.output.read_bytes())
                row = data['financial_metrics'][0]
                row['period_start'] = '2025-07-01'
                if version is None:
                    del row['normalization_version']
                else:
                    row['normalization_version'] = version
                self.assertEqual(review(data, data, ['6488'])['counts'],
                                 {'equal': 4, 'normalization_version_mismatch': 1})

    def test_review_requires_explicit_comparison_version_for_reused_note_source(self):
        from local.financial_review import review
        self.normalize()
        data = json.loads(self.output.read_bytes())
        del data['metadata']['adapter_version']
        row = data['financial_metrics'][0]
        del row['normalization_version']
        self.assertEqual(review(data, data, ['6488'])['counts'],
                         {'equal': 4, 'normalization_version_mismatch': 1})
        row['normalization_version'] = 'explicit-comparison-v1'
        self.assertEqual(review(data, data, ['6488'])['counts'], {'equal': 5})

    def test_review_checks_each_note_source_against_its_period(self):
        from local.financial_review import review
        self.normalize()
        original = json.loads(self.output.read_bytes())
        misplaced = copy.deepcopy(original)
        for row in misplaced['sources'] + misplaced['documents'] + misplaced['financial_metrics']:
            row['source_id'] = 'issuer_cashflow_notes_6488_2026-09-30'
        for left, right in [(original, misplaced), (misplaced, original), (misplaced, misplaced)]:
            with self.subTest(left=left is misplaced, right=right is misplaced):
                self.assertEqual(review(left, right, ['6488'])['counts'],
                                 {'statement_definition_unverified': 5})

    def set_investing_flow(self, value):
        for edition in self.data['editions']:
            edition['cells']['investing_cash_flow']['raw_value'] = value

    def research(self, **options):
        return research(self.root, self.output, '6488', **options)

    def test_later_cashflow_notes_keep_the_tpex_company_identity(self):
        company = self.root / 'master.json'
        company.write_text(json.dumps(dict(
            metadata=dict(observed_at='2025-11-17T01:00:00Z'),
            sources=[dict(source_id='tpex_companies', provider='synthetic')],
            stocks=[dict(stock_id='TW:6488', ticker='6488', market='TW', name='主檔簡稱',
                         industry='24', source_id='tpex_companies')],
        )))
        research(self.root, company, '6488')
        self.normalize()
        current = self.research()
        stock = stock_node(current, 'TW:6488')
        self.assertEqual((stock['label'], stock['industry'], stock['source_id']),
                         ('主檔簡稱', '24', 'tpex_companies'))
        self.assertEqual(len(current.facts['facts']), 5)

    def test_signed_flows_and_balance_boundaries_survive_research_and_audit(self):
        self.normalize()
        bundle = self.research()
        facts = {f['metric']: f for f in bundle.facts['facts']}
        self.assertEqual(len(facts), 5)
        self.assertEqual(facts['investing_cash_flow']['value'], 0)
        flow = facts['operating_cash_flow']
        self.assertEqual((flow['value'], flow['report_basis'], flow['period_start'], flow['unit']),
                         (-1234, 'cumulative', '2025-01-01', 'TWD_thousands'))
        self.assertEqual((flow['source']['market'], flow['currency'], flow['statement_scope']),
                         ('TPEx', 'TWD', 'consolidated'))
        self.assertEqual(flow['note_sha256'], hashlib.sha256(self.notes.read_bytes()).hexdigest())
        self.assertEqual(facts['opening_cash_equivalents']['instant_date'], '2025-01-01')
        self.assertEqual(facts['closing_cash_equivalents']['instant_date'], '2025-09-30')
        self.assertEqual(facts['closing_cash_equivalents']['report_basis'], 'point_in_time')
        payload = json.loads(self.output.read_bytes())
        self.assertEqual(payload['metadata']['missing_values'][0]['metric'], 'financing_cash_flow')
        self.assertEqual(payload['documents'][0]['stock_ids'], ['TW:6488'])
        self.assertNotIn('raw_sha256', flow)

    def test_rejected_notes_preserve_previous_output_and_audit(self):
        self.normalize()
        bundle = self.research()
        valid = copy.deepcopy(self.data)
        good_path = self.output
        before = good_path.read_bytes()
        self.output = self.root / 'rejected.json'
        latest = (self.root/'runs/latest.json').read_bytes()
        for problem in ('empty locator', 'changed field', 'unsupported issuer', 'unexpected unit',
                        'same document', 'different values', 'too early', 'empty parentheses'):
            with self.subTest(problem=problem):
                self.data = copy.deepcopy(valid)
                primary, reference = self.data['editions']
                cell = primary['cells']['operating_cash_flow']
                if problem == 'empty locator':
                    cell['locator'] = '  '
                elif problem == 'changed field':
                    primary['cells']['profit'] = primary['cells'].pop('operating_cash_flow')
                elif problem == 'unsupported issuer':
                    self.data['symbol'] = '1234'
                elif problem == 'unexpected unit':
                    reference['context']['unit'] = 'USD'
                elif problem == 'same document':
                    reference['url'] = primary['url']
                elif problem == 'different values':
                    cell['raw_value'] = '999'
                elif problem == 'too early':
                    self.data['observed_at'] = '2025-10-01T00:00:00Z'
                else:
                    for edition in self.data['editions']:
                        edition['cells']['operating_cash_flow']['raw_value'] = '()'
                with self.assertRaises(ValueError):
                    self.normalize()
                self.assertFalse(self.output.exists())
                self.assertEqual(before, good_path.read_bytes())
                self.assertEqual(latest, (self.root/'runs/latest.json').read_bytes())
        self.assertEqual(audit_bundle(self.root/'runs', bundle.report['run']).facts, bundle.facts)

    def test_changed_note_or_simultaneous_revision_preserves_prior_bundle(self):
        from local.quarterly_cashflow import main
        self.normalize()
        first = self.research()
        before = (self.root/'runs/latest.json').read_bytes()
        self.output = self.root/'second.json'
        with self.assertRaisesRegex(ValueError, 'checksum'):
            main(['--notes', str(self.notes), '--sha256', '0'*64, '--output', str(self.output)])
        self.assertFalse(self.output.exists())
        self.set_investing_flow('2')
        self.normalize()
        with self.assertRaisesRegex(ValueError, 'conflicting same-time revision'):
            self.research()
        self.assertEqual(before, (self.root/'runs/latest.json').read_bytes())
        self.assertEqual(first.facts, audit_bundle(self.root/'runs', first.report['run']).facts)

    def test_source_marked_missing_can_replace_prior_cashflow_cells(self):
        self.normalize()
        previous = self.research()
        self.data['observed_at'] = '2025-11-21T08:00:00Z'
        for edition in self.data['editions']:
            for cell in edition['cells'].values():
                cell['raw_value'] = '--'
        self.output = self.root/'missing.json'
        self.normalize()
        self.assertEqual(self.research().facts['facts'], [])
        self.assertEqual(self.research(known_at=previous.facts['scope']['known_at']).facts, previous.facts)

    def test_conflicting_note_cannot_enter_ledger_through_an_earlier_cutoff(self):
        self.normalize()
        original = self.research()
        cutoff = original.facts['scope']['known_at']
        before = (self.root/'runs/latest.json').read_bytes()
        self.set_investing_flow('2')
        self.output = self.root/'conflict.json'
        self.normalize()
        with self.assertRaisesRegex(ValueError, 'conflicting same-time revision'):
            self.research(known_at=cutoff)
        self.assertEqual(before, (self.root/'runs/latest.json').read_bytes())

    def test_later_recheck_supersedes_earlier_observation(self):
        self.normalize()
        old = self.research()
        self.set_investing_flow('2')
        self.output = self.root/'later.json'
        self.data['observed_at'] = '2025-11-21T08:00:00Z'
        self.normalize()
        new = self.research()
        fact = next(f for f in new.facts['facts'] if f['metric'] == 'investing_cash_flow')
        self.assertEqual(fact['value'], 2)
        first = next(f for f in old.facts['facts'] if f['metric'] == 'investing_cash_flow')
        self.assertEqual(first['value'], 0)

    def test_unbalanced_cash_and_invalid_edition_evidence_stop_before_output(self):
        original = copy.deepcopy(self.data)
        for problem in ('arithmetic', 'view_hash', 'same_digest', 'future', 'invalid_grouping', 'float'):
            with self.subTest(problem=problem):
                self.data = copy.deepcopy(original)
                primary, other = self.data['editions']
                if problem == 'arithmetic':
                    for edition in self.data['editions']:
                        edition['cells']['closing_cash_equivalents']['raw_value'] = '18'
                elif problem == 'view_hash':
                    primary['view_sha256'] = 'invalid'
                elif problem == 'same_digest':
                    other['view_sha256'] = primary['view_sha256']
                elif problem == 'future':
                    self.data['observed_at'] = '9999-12-31T23:59:00Z'
                else:
                    for edition in self.data['editions']:
                        edition['cells']['investing_cash_flow']['raw_value'] = '1,1' if problem == 'invalid_grouping' else '0.0'
                with self.assertRaises(ValueError):
                    self.normalize()
                self.assertFalse(self.output.exists())

    def test_two_filing_periods_and_repeated_input_have_distinct_evidence(self):
        self.normalize()
        first = self.research()
        repeat = self.research()
        self.assertEqual(first.facts['facts'], repeat.facts['facts'])
        self.assertEqual(len(repeat.facts['normalized_snapshots']), 1)
        self.data.update(period_end='2026-09-30', observed_at='2026-11-11T12:30:00Z')
        for i, edition in enumerate(self.data['editions']):
            edition['retrieved_at'] = '2026-11-09T08:00:00Z'
            edition['context'].update(period_start='2026-01-01', period_end='2026-09-30')
            edition['url'] = edition['url'].replace('2025/11', '2026/05').replace('2025Q3', '2026Q3')
            if i:
                edition['context']['statement_scope'] = 'not_stated'
                edition['url'] = edition['url'].replace('consolidated', 'concise')
        self.output = self.root / 'second.json'
        self.normalize()
        facts = self.research().facts['facts']
        self.assertEqual(len(facts), 10)
        self.assertEqual(len({f['source']['url'] for f in facts}), 2)
        self.assertEqual({f['source']['cross_check'] for f in facts},
                         {'same_issuer_translation', 'same_issuer_concise'})

    def test_normalized_cells_must_match_the_hashed_note_even_on_initial_registration(self):
        self.normalize()
        original = json.loads(self.output.read_bytes())
        for problem in ('market', 'time', 'checksum', 'quantity', 'missing', 'adapter', 'extra', 'stock'):
            with self.subTest(problem=problem):
                data = copy.deepcopy(original)
                if problem == 'market':
                    data['sources'][0]['market'] = 'TWSE'
                elif problem == 'time':
                    data['metadata']['observed_at'] = '2025-12-10T08:00:00Z'
                elif problem == 'checksum':
                    data['metadata']['note_sha256'] = '0' * 64
                elif problem == 'quantity':
                    data['financial_metrics'][0]['value'] += 1
                elif problem == 'missing':
                    data['metadata']['missing_values'] = []
                elif problem == 'adapter':
                    del data['metadata']['adapter_version']
                elif problem == 'extra':
                    data['financial_metrics'][0]['raw_sha256'] = 'f' * 64
                else:
                    data['stocks'][0]['name'] = 'unknown'
                self.output.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, 'cash-flow'):
                    self.research()
                self.assertFalse((self.root / 'runs/latest.json').exists())

    def test_audit_rebuilds_the_cashflow_from_the_note(self):
        self.normalize()
        result = self.research()
        directory = self.root / 'runs' / result.report['run']
        for change in [dict(instant_date='2025-09-30'), dict(currency='USD'), dict(value=42),
                       dict(raw_sha256='0' * 64), dict(reference_locator='wrong'), dict(official_bytes_archived=0)]:
            with self.subTest(change=change):
                facts = copy.deepcopy(result.facts)
                opening = next(row for row in facts['facts'] if row['metric'] == 'opening_cash_equivalents')
                if 'official_bytes_archived' in change:
                    opening['source'].update(change)
                else:
                    opening.update(change)
                body = json.dumps(facts).encode()
                (directory / 'research-facts.json').write_bytes(body)
                report = result.report
                report['research_facts'].update(sha256=hashlib.sha256(body).hexdigest(), size_bytes=len(body))
                (directory / 'report.json').write_text(json.dumps(report))
                with self.assertRaisesRegex(ValueError, 'cash-flow'):
                    audit_bundle(self.root / 'runs', result.report['run'])

    def test_oversized_and_deeply_nested_notes_fail_without_replacing_previous_output(self):
        from local.quarterly_cashflow import main
        self.normalize()
        original = self.output.read_bytes()
        for body in (b' ' * 32768 + self.notes.read_bytes(), b'[' * 3000 + b']' * 3000):
            with self.subTest(length=len(body)):
                self.notes.write_bytes(body)
                with self.assertRaises(ValueError):
                    main(['--notes', str(self.notes), '--sha256', hashlib.sha256(body).hexdigest(),
                          '--output', str(self.output)])
                self.assertEqual(self.output.read_bytes(), original)

    def test_generic_notices_cannot_change_a_private_review(self):
        self.normalize()
        original = self.research()
        data = json.loads(self.output.read_bytes())
        row = data['financial_metrics'][0]
        key = {k: row[k] for k in ('stock_id', 'metric', 'period_end', 'period_type')}
        stamp = '2025-12-03T06:00:00Z'
        data.update(documents=[], financial_metrics=[], metadata={'observed_at': stamp}, source_revision=dict(
            schema_version='source-revision-1', action='withdraw', group='financial_metrics', key=key,
            target_snapshot_sha256=original.report['registered_snapshot']['sha256'], effective_at=stamp,
            published_at=stamp, source_id=row['source_id'], source_reference='fixture', evidence='synthetic'))
        self.output.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'cash-flow'):
            self.research(enable_source_revisions=True)
        self.assertEqual(audit_bundle(self.root / 'runs', original.report['run']).facts, original.facts)

    def test_other_sources_can_still_record_private_notes_in_metadata(self):
        from local.tests.test_research_history import payload
        data = payload()
        data['metadata'].update(note_text='fixture', note_sha256=hashlib.sha256(b'fixture').hexdigest())
        self.output.write_text(json.dumps(data))
        bundle = research(self.root, self.output, '1000')
        self.assertTrue(bundle.facts['facts'])

    def test_explicit_note_version_cannot_be_relabelled_as_a_generic_source(self):
        self.normalize()
        payload = json.loads(self.output.read_text())
        del payload['metadata']['adapter_version']
        for row in payload['sources'] + payload['documents'] + payload['financial_metrics']:
            row['source_id'] = 'synthetic'
        payload['financial_metrics'][0]['value'] = 77
        self.output.write_text(json.dumps(payload))
        with self.assertRaisesRegex(ValueError, 'cash-flow'):
            self.research()

    def test_note_bundle_cannot_downgrade_to_a_legacy_display_graph(self):
        self.normalize()
        original = self.research()
        self.research()
        run = original.report['run']
        directory = self.root / 'runs' / run
        report = original.report
        del report['research_facts']
        (directory / 'report.json').write_text(json.dumps(report))
        (directory / 'research-facts.json').unlink()
        with self.assertRaisesRegex(ValueError, 'cashflow_facts_missing'):
            audit_bundle(self.root / 'runs', run)
        report['quality']['snapshots'][0]['metadata'] = None
        (directory / 'report.json').write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, 'cashflow_facts_missing'):
            audit_bundle(self.root / 'runs', run)

    def test_acquisition_dates_are_bound_to_each_edition_before_review(self):
        for stamp in ('2025-11-03T12:00:00Z', '2025-11-21T08:00:00Z', None):
            with self.subTest(stamp=stamp):
                self.data['editions'][1]['retrieved_at'] = stamp
                with self.assertRaisesRegex(ValueError, 'cash-flow acquisition'):
                    self.normalize()
                self.assertFalse(self.output.exists())

    def test_withdrawal_mislabelled_as_a_note_fails_even_with_old_cutoff(self):
        from local.tests.test_research_history import payload, T1
        original = payload()
        self.output.write_text(json.dumps(original))
        first = research(self.root, self.output, '1000')
        row = original['financial_metrics'][0]
        key = {k: row[k] for k in ('stock_id', 'metric', 'period_end', 'period_type')}
        notice = dict(schema_version='source-revision-1', action='withdraw', group='financial_metrics', key=key,
                      target_snapshot_sha256=first.report['registered_snapshot']['sha256'], effective_at=T1,
                      published_at=T1, source_id=row['source_id'], source_reference='fixture', evidence='test')
        data = dict(original, stocks=original['stocks'][:1], documents=[], financial_metrics=[], source_revision=notice,
                    metadata=dict(observed_at=T1, adapter_version='issuer-cashflow-notes-v1'))
        self.output.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'cash-flow'):
            research(self.root, self.output, '1000', enable_source_revisions=True, known_at=first.report['known_at'])
        self.output.write_text(json.dumps(original))
        self.assertEqual(research(self.root, self.output, '1000').facts['facts'], first.facts['facts'])

    def test_unpruned_display_preserves_evidence_that_a_facts_file_is_required(self):
        from local.research import run
        self.normalize()
        root = self.root / 'runs'
        original = run(self.output, ['6488'], history_db=self.root / 'ledger.db', output_root=root)
        directory = root / original['run']
        report = json.loads((directory / 'report.json').read_bytes())
        self.assertTrue(json.loads((directory / 'data/manifest.json').read_bytes())['sources'])
        del report['quality']['snapshots'], report['research_facts']
        (directory / 'report.json').write_text(json.dumps(report))
        (directory / 'research-facts.json').unlink()
        with self.assertRaisesRegex(ValueError, 'cashflow_facts_missing'):
            audit_bundle(root, original['run'])

    def test_snapshot_source_types_in_the_report_must_match_facts(self):
        self.normalize()
        report = self.research().report
        directory = self.root / 'runs' / report['run']
        report['quality']['snapshots'][0]['sources'][0]['official_bytes_archived'] = 0
        (directory / 'report.json').write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, 'snapshot_provenance'):
            audit_bundle(self.root / 'runs', report['run'])
