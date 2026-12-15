"""Balance-sheet cells through normalization, the private ledger and bundle audit."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from local.bundle_audit import audit_bundle, catalog
from local.tests.quarterly_fixtures import HEADERS, normalize_csv, research, save_csv


GENERAL_HEADER = HEADERS['94831']


class BalanceImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.manifest = self.root / 'manifest.json'
        self.output = self.root / 'normalized.json'
        self.dataset = 94831
        self.resource = 't187ap07_L_ci.csv'
        self.row = {'出表日期': '1091110', '年度': '109', '季別': '3', '公司代號': '1234',
                    '公司名稱': '合成企業', '流動資產': '--', '資產總計': '40', '負債總計': '0',
                    '權益總計': '40', '歸屬於母公司業主之權益合計': '-6', '每股參考淨值': '-0.35'}

    def save(self, columns=GENERAL_HEADER, observed='2020-11-10T06:00:00Z'):
        self.entry = save_csv(self.root, self.dataset, self.resource, self.row,
                              columns=columns, observed=observed)

    def normalize(self, *args):
        return normalize_csv(self.manifest, self.dataset, '1234', self.output, *args)

    def research(self):
        return research(self.root, self.output, '1234')

    def test_sector_balance_rejects_wrong_statement_resource_and_column_drift(self):
        self.dataset = 94832
        resource = 't187ap07_L_fh.csv'
        header = HEADERS['94832']
        changed = ['歸屬於母公司業主之權益合計' if c == '歸屬於母公司業主之權益' else c
                   for c in header]
        for filename, columns, error in (
            ('t187ap07_L_basi.csv', header, 'unapproved resource'),
            (resource, HEADERS['91999'], 'missing quarterly fields'),
            (resource, changed, 'missing quarterly fields'),
            (resource, [*header, '新欄'], 'unknown quarterly fields'),
        ):
            with self.subTest(filename=filename, error=error, width=len(columns)):
                self.resource = filename
                self.save(columns)
                with self.assertRaisesRegex(ValueError, error):
                    self.normalize()
                self.assertFalse(self.output.exists())

    def test_sector_balance_preserves_exact_parent_column_and_period_end_values(self):
        self.check_sector_balance(
            dataset=94830, filename='t187ap07_L_bd.csv', market='TWSE', sector='securities_futures',
            parent='歸屬於母公司業主權益合計', column='流動資產', metric='current_assets')
        self.check_sector_balance(
            dataset=91966, filename='t187ap07_O_bd.csv', market='TPEx', sector='securities_futures',
            parent='歸屬於母公司業主權益合計', column='流動資產', metric='current_assets')
        self.check_sector_balance(
            dataset=94832, filename='t187ap07_L_fh.csv', market='TWSE', sector='financial_holding',
            parent='歸屬於母公司業主之權益', column='現金及約當現金', metric='cash_and_cash_equivalents')
        self.check_sector_balance(
            dataset=94834, filename='t187ap07_L_mim.csv', market='TWSE', sector='mixed_industry',
            parent='歸屬於母公司業主之權益合計', column='流動資產', metric='current_assets')

    def check_sector_balance(self, *, dataset, filename, market, sector, parent, column, metric):
        with self.subTest(dataset=dataset):
            root = self.root / str(dataset)
            root.mkdir()
            output = root / 'normalized.json'
            row = {**self.row, parent: '-7', column: '3', '每股參考淨值': '--'}
            save_csv(root, dataset, filename, row)
            payload = normalize_csv(root / 'manifest.json', dataset, '1234', output)
            source, = payload['sources']
            self.assertEqual((source['market'], source['sector'], source['statement']),
                             (market, sector, 'balance'))
            missing, = payload['metadata']['missing_values']
            self.assertEqual(missing['source_field'], '每股參考淨值')
            facts = research(root, output, '1234').facts['facts']
            self.assertEqual({f['source_field']: (f['metric'], f['value']) for f in facts}, {
                '資產總計': ('total_assets', 40), '負債總計': ('total_liabilities', 0),
                '權益總計': ('total_equity', 40), column: (metric, 3),
                parent: ('equity_attributable_to_owners_of_parent', -7),
            })
            for fact in facts:
                self.assertEqual((fact['period_end'], fact['report_basis'], fact['unit']),
                                 ('2020-09-30', 'point_in_time', 'source_reported'))

    def test_equity_parent_equity_and_book_value_are_separate_period_end_observations(self):
        self.save()
        payload = self.normalize()
        bundle = self.research()
        facts = {f['metric']: f for f in bundle.facts['facts']}
        self.assertEqual({k: f['value'] for k, f in facts.items()},
                         {'total_assets': 40, 'total_liabilities': 0, 'total_equity': 40,
                          'equity_attributable_to_owners_of_parent': -6, 'book_value_per_share': -0.35})
        self.assertEqual(facts['book_value_per_share']['measure'], 'per_share')
        for fact in facts.values():
            self.assertEqual(fact['period_end'], '2020-09-30')
            self.assertEqual(fact['report_basis'], 'point_in_time')
            self.assertEqual(fact['unit'], 'source_reported')
            self.assertIsNone(fact['statement_scope'])
        self.assertEqual(payload['documents'][0]['stock_ids'], ['TW:1234'])
        self.assertEqual(payload['metadata']['missing_values'][0]['source_field'], '流動資產')

    def test_other_reviewed_resources_use_their_own_market_and_sector_headers(self):
        for dataset, filename, market, sector, column, metric in (
            (91967, 't187ap07_O_ci.csv', 'TPEx', 'general', '流動資產', 'current_assets'),
            (94829, 't187ap07_L_basi.csv', 'TWSE', 'financial', '貼現及放款－淨額', 'net_loans_and_discounts'),
            (94833, 't187ap07_L_ins.csv', 'TWSE', 'insurance', '保險合約資產', 'insurance_contract_assets'),
        ):
            with self.subTest(dataset=dataset):
                self.dataset, self.resource = dataset, filename
                self.output = self.root / f'normalized-{dataset}.json'
                self.row[column] = '1.5'
                self.save(HEADERS[str(dataset)])
                payload = self.normalize()
                source, = payload['sources']
                self.assertEqual((source['market'], source['sector'], source['statement']),
                                 (market, sector, 'balance'))
                cell, = [r for r in payload['financial_metrics'] if r['source_field'] == column]
                self.assertEqual((cell['metric'], cell['value']), (metric, 1.5))

    def review_file(self, basis):
        review = self.root / 'review.json'
        review.write_text(json.dumps(dict(
            schema_version='quarterly-review-v1', dataset=self.dataset, raw_sha256=self.entry['sha256'],
            reviewed_at='2020-11-11T12:00:00Z', rows=[
                dict(stock_id='TW:1234', period_end='2020-09-30', source_field='資產總計',
                     raw_unit='TWD_thousands', reference_unit='TWD_thousands', reference_value='40',
                     statement_scope='consolidated', report_basis=basis,
                     reference_url='https://issuer.example/report.pdf', locator='p4')
            ])))
        return review

    def test_partial_sector_schema_or_flow_review_preserves_successful_output(self):
        self.save()
        self.normalize()
        before = self.output.read_bytes()
        review = self.review_file('cumulative')
        with self.assertRaisesRegex(ValueError, 'basis'):
            self.normalize('--review', str(review))
        for label, columns, error in (
            ('new insurance field', [*GENERAL_HEADER, '保險合約資產'], 'unknown quarterly fields'),
            ('missing unselected column', [c for c in GENERAL_HEADER if c != '股本'], 'missing published fields'),
            ('changed selected column', ['權益總額' if c == '權益總計' else c for c in GENERAL_HEADER],
             'missing quarterly fields'),
        ):
            with self.subTest(label=label):
                self.save(columns)
                with self.assertRaisesRegex(ValueError, error):
                    self.normalize()
        self.assertEqual(self.output.read_bytes(), before)

    def test_conflicting_filings_preserve_prior_pointer_and_audited_facts(self):
        self.save()
        self.normalize()
        initial = self.research()
        pointer = self.root / 'runs/latest.json'
        original = pointer.read_bytes()
        self.row['權益總計'] = '42'
        self.save()
        self.output = self.root / 'conflicting.json'
        self.normalize()
        with self.assertRaisesRegex(ValueError, 'conflicting same-time revision'):
            self.research()
        self.assertEqual(pointer.read_bytes(), original)
        self.assertEqual(audit_bundle(self.root / 'runs', initial.report['run']).facts, initial.facts)

    def test_late_filings_do_not_replace_current_equity(self):
        self.save()
        self.normalize()
        self.research()
        for label, observed, equity in (
            ('corrected', '2020-11-12T06:00:00Z', '42'),
            ('late', '2020-11-11T06:00:00Z', '41'),
        ):
            self.row['權益總計'] = equity
            self.save(observed=observed)
            self.output = self.root / f'{label}.json'
            self.normalize()
            corrected, = [f for f in self.research().facts['facts'] if f['metric'] == 'total_equity']
            self.assertEqual(corrected['value'], 42)

    def test_repeat_keeps_one_fact_per_metric(self):
        self.save()
        self.normalize()
        previous = self.research()
        self.assertEqual(self.research().facts['facts'], previous.facts['facts'])

    def test_source_identity_and_period_basis_are_validated_before_registration(self):
        self.save()
        self.normalize()
        original = self.output.read_bytes()
        for name, value in [('market', 'TPEx'), ('sector', 'insurance'), ('statement', 'income'),
                            ('resource_url', 'https://mopsfin.twse.com.tw/opendata/t187ap07_O_ci.csv'),
                            ('url', 'https://data.gov.tw/dataset/91967'),
                            ('report_basis', 'cumulative')]:
            with self.subTest(name=name):
                data = json.loads(original)
                group = 'financial_metrics' if name == 'report_basis' else 'sources'
                data[group][0][name] = value
                self.output.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, 'quarterly'):
                    self.research()

    def notice(self, metric='total_equity'):
        self.save()
        data = self.normalize()
        initial = self.research()
        fact = next(f for f in initial.facts['facts'] if f['metric'] == metric)
        key = {k: fact[k] for k in ('stock_id', 'metric', 'period_end', 'period_type')}
        when = '2020-11-15T08:00:00Z'
        notice = dict(schema_version='source-revision-1', action='correct', group='financial_metrics',
                      key=key, source_id=fact['source_id'], target_snapshot_sha256=fact['input_snapshot_sha256'],
                      effective_at=when, published_at=when, source_reference='fixture:notice',
                      evidence='Synthetic correction of quarter-end value')
        replacement = dict(key, source_id=fact['source_id'], value=42, unit='source_reported',
                           available_at=when, report_basis='point_in_time')
        self.output = self.root / 'notice.json'
        return dict(stocks=data['stocks'], sources=data['sources'], metadata=dict(observed_at=when),
                    source_revision=notice, financial_metrics=[replacement])

    def submit(self, payload):
        self.output.write_text(json.dumps(payload))
        return research(self.root, self.output, '1234', enable_source_revisions=True)

    def test_notice_retains_balance_basis_without_inheriting_issuer_evidence(self):
        payload = self.notice()
        for basis in (None, 'cumulative'):
            with self.subTest(basis=basis):
                payload['financial_metrics'][0]['report_basis'] = basis
                with self.assertRaisesRegex(ValueError, 'quarterly'):
                    self.submit(payload)
        payload['financial_metrics'][0]['report_basis'] = 'point_in_time'
        result = self.submit(payload)
        row, = [f for f in result.facts['facts'] if f['metric'] == 'total_equity']
        self.assertEqual((row['value'], row['report_basis']), (42, 'point_in_time'))
        self.assertNotIn('issuer_review', row)

    def test_correction_cannot_change_market(self):
        payload = self.notice()
        payload['sources'][0]['market'] = 'TPEx'
        with self.assertRaises(ValueError):
            self.submit(payload)

    def test_republication_cannot_change_sector_or_measure(self):
        payload = self.notice('book_value_per_share')
        replacement = payload.pop('financial_metrics')[0]
        notice = payload['source_revision']
        notice['action'] = 'withdraw'
        withdrawal = self.submit(payload)
        latest = self.root / 'runs/latest.json'
        prior = latest.read_bytes()
        later = '2020-11-16T08:00:00Z'
        payload['metadata']['observed_at'] = later
        notice.update(action='republish', effective_at=later, published_at=later,
                      target_snapshot_sha256=withdrawal.report['registered_snapshot']['sha256'])
        payload['financial_metrics'] = [dict(replacement, available_at=later, measure='per_share')]
        for group, name, value in [('sources', 'sector', 'insurance'), ('financial_metrics', 'measure', 'amount')]:
            with self.subTest(name=name):
                invalid = json.loads(json.dumps(payload))
                invalid[group][0][name] = value
                with self.assertRaises(ValueError):
                    self.submit(invalid)
                self.assertEqual(latest.read_bytes(), prior)
        result = self.submit(payload)
        row, = [f for f in result.facts['facts'] if f['metric'] == 'book_value_per_share']
        self.assertEqual((row['measure'], row['value']), ('per_share', 42))

    def test_rehashed_replacement_facts_must_match_quarterly_notice(self):
        payload = self.notice('book_value_per_share')
        payload['financial_metrics'][0].update(measure='per_share', raw_value='42.00')
        result = self.submit(payload)
        for field, value in [('measure', 'amount'), ('raw_value', '43'), ('source_record', 1),
                             ('issuer_review', {'status': 'equal'}), ('raw_value', 42)]:
            with self.subTest(field=field):
                self.assert_rejected_edit(result, {field: value})

    def assert_rejected_edit(self, result, changes):
        run = result.report['run']
        facts = json.loads(json.dumps(result.facts))
        row, = [f for f in facts['facts'] if f['metric'] == 'book_value_per_share']
        row.update(changes)
        self.write_facts(result, facts)
        with self.assertRaisesRegex(ValueError, 'revision|quarterly'):
            audit_bundle(self.root / 'runs', run)

    def write_facts(self, result, facts):
        directory = self.root / 'runs' / result.report['run']
        body = json.dumps(facts).encode()
        (directory / 'research-facts.json').write_bytes(body)
        report = result.report
        report['research_facts'].update(sha256=hashlib.sha256(body).hexdigest(), size_bytes=len(body))
        (directory / 'report.json').write_text(json.dumps(report))

    def test_imported_facts_are_audited_against_the_statement_mapping(self):
        self.save()
        self.normalize()
        result = self.research()
        for changes in [dict(report_basis='cumulative', value_basis='cumulative'), dict(measure='amount'),
                        dict(raw_value='0'), dict(source_quarter='1'), dict(raw_sha256='0'*64),
                        dict(source_record=0), dict(source_report_date='2020-09-29'),
                        dict(unit='TWD_per_share'), dict(source_record=2),
                        dict(source_report_date='2020-11-09')]:
            with self.subTest(changes=changes):
                self.assert_rejected_edit(result, changes)

    def test_visible_facts_match_their_archived_parent_or_specific_notice(self):
        result = self.submit(self.notice())
        revised, = [row for row in result.facts['facts'] if row['metric'] == 'total_equity']
        link = {key: revised[key] for key in ('input_snapshot_sha256', 'registered_at', 'recorded_at',
                                              'observed_at', 'available_at', 'source_available_at')}
        for changes in [dict(value=1, raw_value='1'), link]:
            with self.subTest(changes=changes):
                self.assert_rejected_edit(result, changes)

    def test_malformed_raw_value_only_invalidates_one_version(self):
        self.save()
        self.normalize()
        earlier = self.research()
        current = self.research()
        self.assert_rejected_edit(earlier, dict(raw_value=-0.35))
        summary, valid = catalog(self.root / 'runs')
        self.assertEqual(list(valid), [current.report['run']])
        self.assertEqual(summary['counts']['invalid'], 1)

    def test_optional_period_fields_must_agree_with_revised_quarter(self):
        payload = self.notice()
        row = payload['financial_metrics'][0]
        row.update(source_year='109', source_quarter='3', period_end_basis='calendar_quarter_end')
        for key, value in [('source_year', '108'), ('source_quarter', '2'), ('period_end_basis', 'custom')]:
            with self.subTest(key=key):
                invalid = dict(payload, financial_metrics=[{**row, key: value}])
                with self.assertRaisesRegex(ValueError, 'quarterly'):
                    self.submit(invalid)
        result = self.submit(payload)
        fact, = [f for f in result.facts['facts'] if f['metric'] == 'total_equity']
        self.assertEqual((fact['source_year'], fact['source_quarter']), ('109', '3'))

    def test_malformed_review_or_missing_cell_does_not_block_valid_versions(self):
        self.save()
        self.normalize('--review', str(self.review_file('point_in_time')))
        older, newer, current = self.research(), self.research(), self.research()
        reviewed, = [f for f in older.facts['facts'] if 'issuer_review' in f]
        reviewed['issuer_review']['reference_url'] = 1
        self.write_facts(older, older.facts)
        for snapshots in (newer.facts['normalized_snapshots'], newer.report['quality']['snapshots']):
            snapshots[0]['metadata']['missing_values'] = [None]
        self.write_facts(newer, newer.facts)
        summary, valid = catalog(self.root / 'runs')
        self.assertEqual(list(valid), [current.report['run']])
        self.assertEqual(summary['counts']['invalid'], 2)

    def test_reviewed_fact_audit_requires_dated_review_and_receipt_evidence(self):
        self.save()
        self.normalize('--review', str(self.review_file('point_in_time')))
        result = self.research()
        for field in ('review_sha256', 'reviewed_at', 'resource_url'):
            with self.subTest(field=field):
                facts = json.loads(json.dumps(result.facts))
                metadata = facts['normalized_snapshots'][0]['metadata']
                if field == 'resource_url':
                    metadata['source_snapshots'][0][field] = 'https://example.org/another.csv'
                elif field == 'reviewed_at':
                    metadata[field] = '2020-11-09T03:00:00+00:00'
                    reviewed, = [f for f in facts['facts'] if 'issuer_review' in f]
                    reviewed['issuer_review'][field] = reviewed['source_available_at'] = metadata[field]
                else:
                    del metadata[field]
                result.report['quality']['snapshots'] = facts['normalized_snapshots']
                self.write_facts(result, facts)
                with self.assertRaisesRegex(ValueError, 'quarterly'):
                    audit_bundle(self.root / 'runs', result.report['run'])

    def test_fact_cannot_cite_a_pending_correction(self):
        payload = self.notice('book_value_per_share')
        future = '2099-01-01T00:00:00Z'
        payload['source_revision']['effective_at'] = future
        payload['financial_metrics'][0]['available_at'] = future
        result = self.submit(payload)
        pending, = [s for s in result.facts['normalized_snapshots'] if 'revision_path' in s]
        stamp = pending['recorded_at']
        self.assert_rejected_edit(result, dict(input_snapshot_sha256=pending['sha256'],
                                              observed_at=pending['observed_at'], available_at=stamp,
                                              recorded_at=stamp, registered_at=stamp))

    def test_consistent_but_wrong_resource_cannot_change_market(self):
        self.save()
        data = self.normalize()
        wrong = 'https://mopsfin.twse.com.tw/opendata/t187ap07_O_ci.csv'
        data['sources'][0]['resource_url'] = wrong
        data['metadata']['source_snapshots'][0]['resource_url'] = wrong
        self.output.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'quarterly'):
            self.research()

    def test_hidden_review_cannot_postdate_the_snapshot(self):
        self.save()
        self.normalize()
        older = self.research()
        current = self.research()
        for when in ('2099-01-01T00:00:00Z', '9999-12-31T23:59:59-12:00'):
            with self.subTest(when=when):
                for snapshots in (older.facts['normalized_snapshots'], older.report['quality']['snapshots']):
                    snapshots[0]['metadata'].update(reviewed_at=when, review_sha256='1' * 64)
                self.write_facts(older, older.facts)
                self.assertEqual(list(catalog(self.root / 'runs')[1]), [current.report['run']])

    def test_audit_rejects_an_old_fact_superseded_by_an_explicit_missing_cell(self):
        for field in ('資產總計', '負債總計', '每股參考淨值', '歸屬於母公司業主之權益合計'):
            self.row[field] = '--'
        self.save()
        self.normalize()
        old = self.research()
        self.row.update(資產總計='41', 權益總計='--')
        self.save(observed='2020-11-12T06:00:00Z')
        self.output = self.root / 'later.json'
        self.normalize()
        latest = self.research()
        self.assertEqual([f['metric'] for f in latest.facts['facts']], ['total_assets'])
        self.write_facts(latest, dict(latest.facts, facts=old.facts['facts']))
        with self.assertRaisesRegex(ValueError, 'quarterly'):
            audit_bundle(self.root / 'runs', latest.report['run'])

    def test_audit_rejects_mixed_acquisition_times_for_one_company_quarter(self):
        self.save()
        self.normalize()
        earlier = self.research()
        self.row['權益總計'] = '42'
        self.save(observed='2020-11-12T06:00:00Z')
        self.output = self.root / 'later.json'
        self.normalize()
        latest = self.research()
        old, = [f for f in earlier.facts['facts'] if f['metric'] == 'total_equity']
        current, = [f for f in latest.facts['facts'] if f['metric'] == 'total_equity']
        current.update(old)
        self.write_facts(latest, latest.facts)
        with self.assertRaisesRegex(ValueError, 'quarterly'):
            audit_bundle(self.root / 'runs', latest.report['run'])

    def test_audit_checks_receipts_even_if_every_value_is_missing(self):
        self.save()
        self.normalize()
        self.research()
        for field in GENERAL_HEADER[5:]:
            self.row[field] = '--'
        self.save(observed='2020-11-12T06:00:00Z')
        self.output = self.root / 'missing.json'
        self.normalize()
        result = self.research()
        self.assertFalse(result.facts['facts'])
        for issue in ['period', 'simultaneous', 'adapter']:
            with self.subTest(issue=issue):
                facts = json.loads(json.dumps(result.facts))
                first, last = facts['normalized_snapshots']
                metadata = last['metadata']
                if issue == 'period':
                    for cell in metadata['missing_values']:
                        cell['period_end'] = '2020-09-29'
                else:
                    last['observed_at'] = metadata['observed_at'] = first['observed_at']
                    metadata['source_snapshots'][0]['retrieved_at'] = first['observed_at']
                    if issue == 'adapter':
                        del metadata['adapter_version']
                result.report['quality']['snapshots'] = facts['normalized_snapshots']
                self.write_facts(result, facts)
                with self.assertRaisesRegex(ValueError, 'quarterly'):
                    audit_bundle(self.root / 'runs', result.report['run'])

    def test_hidden_parent_proves_newer_observation_before_notice_activates(self):
        self.row['流動資產'] = '2'
        self.row['權益總計'] = '39'
        self.save(observed='2020-11-10T04:00:00Z')
        self.normalize()
        old = self.research()
        self.row['權益總計'] = '40'
        self.output = self.root / 'newer.json'
        payload = self.notice()
        future = '2099-01-01T00:00:00Z'
        payload['source_revision']['effective_at'] = future
        payload['financial_metrics'][0]['available_at'] = future
        latest = self.submit(payload)
        self.write_facts(latest, dict(latest.facts, facts=old.facts['facts']))
        with self.assertRaisesRegex(ValueError, 'quarterly'):
            audit_bundle(self.root / 'runs', latest.report['run'])

    def test_catalog_rejects_inline_parent_even_without_notice(self):
        self.save()
        self.normalize()
        old = self.research()
        current = self.research()
        for snapshots in (old.facts['normalized_snapshots'], old.report['quality']['snapshots']):
            snapshots[0]['parent_payload'] = None
        self.write_facts(old, old.facts)
        self.assertEqual(list(catalog(self.root / 'runs')[1]), [current.report['run']])

    def test_pending_parent_proves_review_of_same_raw_cell(self):
        payload = self.notice('total_assets')
        self.output = self.root / 'normalized.json'
        earlier = self.research()
        self.output = self.root / 'reviewed.json'
        self.normalize('--review', str(self.review_file('point_in_time')))
        reviewed = self.research()
        future = '2099-01-01T00:00:00Z'
        payload['source_revision'].update(effective_at=future,
                                          target_snapshot_sha256=reviewed.report['registered_snapshot']['sha256'])
        payload['financial_metrics'][0]['available_at'] = future
        self.output = self.root / 'pending.json'
        latest = self.submit(payload)
        self.write_facts(latest, dict(latest.facts, facts=earlier.facts['facts']))
        with self.assertRaisesRegex(ValueError, 'quarterly'):
            audit_bundle(self.root / 'runs', latest.report['run'])
