"""Synthetic source bytes through official import, research and bundle audit."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from local.collect_official import download
from local.official_import import main as import_main
from local.research import run
from local.bundle_audit import audit_bundle
from local.tests.quarterly_fixtures import research, stock_node
from local.research_history import canonical
from test_official_adapter import COMPANY, REVENUE, REGISTRY, WHEN

VERSION = 'official-monthly-twd-v1'


class FinancialUnitsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        with patch('local.collect_official.fetch_csv', side_effect=[COMPANY, REVENUE]), patch('local.collect_official.now',return_value=WHEN), patch('local.collect_official.time.sleep'):
            download(REGISTRY, self.root/'raw')
        proof = b'Synthetic independent statement: TWD thousands; consolidated monthly revenue.'
        (self.root/'statement.txt').write_bytes(proof)
        self.evidence = {'schema_version':'financial-unit-evidence-1.0', 'normalization_version':VERSION,
            'decisions':[{'source_id':'twse_monthly_revenue','stock_id':'TW:2330','period_end':'2026-10-31',
                'raw_snapshot_sha256':hashlib.sha256(REVENUE).hexdigest(), 'raw_unit':'TWD_thousands',
                'currency':'TWD','statement_scope':'consolidated','report_basis':'single_period',
                'references':[{'path':'statement.txt','sha256':hashlib.sha256(proof).hexdigest(),
                    'url':'https://example.org/independent-statement','locator':'monthly revenue table'}]}]}
        self.proof = self.root/'evidence.json';self.proof.write_bytes(canonical(self.evidence))

    def normalize(self, evidence=True):
        output = self.root/('v2.json' if evidence else 'v1.json')
        args = ['--snapshot-dir',str(self.root/'raw'),'--symbols','2330','--as-of','2026-11-15','--output',str(output)]
        if evidence:args += ['--unit-evidence',str(self.proof)]
        import_main(args)
        return output

    def test_news_index_cannot_verify_the_monthly_unit(self):
        self.evidence['decisions'][0]['references'][0]['url'] = 'https://data.gov.tw/dataset/11546'
        self.proof.write_bytes(canonical(self.evidence))
        output = self.root/'v2.json'
        output.write_bytes(b'previous input')
        with self.assertRaisesRegex(ValueError, 'news'):
            self.normalize()
        self.assertEqual(output.read_bytes(), b'previous input')

    def test_verified_units_preserve_raw_and_availability_through_audited_research(self):
        old = json.loads(self.normalize(False).read_text())
        path = self.normalize();new = json.loads(path.read_text())
        amount = next(r for r in new['financial_metrics'] if r['metric']=='monthly_revenue')
        self.assertEqual((amount['value'],amount['unit'],amount['currency']), (1000000,'TWD','TWD'))
        self.assertEqual((amount['raw_value'],amount['raw_unit']), (1000,'TWD_thousands'))
        self.assertEqual(amount['available_at'],WHEN)
        self.assertEqual(amount['normalization_version'],VERSION)
        self.assertEqual(old['financial_metrics'][0]['unit'],'source_reported')
        report = run(path,['2330'],history_db=self.root/'v2.db',output_root=self.root/'runs')
        audited = audit_bundle(self.root/'runs',report['run'])
        fact = next(f for f in audited.facts['facts'] if f['metric']=='monthly_revenue')
        self.assertEqual((fact['consolidation'],fact['value_basis']),('consolidated','single_period'))
        self.assertEqual(fact['value'],1000000)
        self.assertEqual(fact['normalization']['raw_snapshot_sha256'],hashlib.sha256(REVENUE).hexdigest())

    def test_new_unit_version_refuses_old_ledger_and_preserves_old_bundle(self):
        old = self.normalize(False)
        first = run(old,['2330'],history_db=self.root/'old.db',output_root=self.root/'old-runs')
        before = (self.root/'old-runs'/first['run']/'research-facts.json').read_bytes()
        pointer = (self.root/'old-runs'/'latest.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'normalization version.*separate ledger'):
            run(self.normalize(),['2330'],history_db=self.root/'old.db',output_root=self.root/'old-runs')
        self.assertEqual((self.root/'old-runs'/'latest.json').read_bytes(),pointer)
        self.assertEqual((self.root/'old-runs'/first['run']/'research-facts.json').read_bytes(),before)
        self.assertEqual(next(f for f in audit_bundle(self.root/'old-runs',first['run']).facts['facts'] if f['metric']=='monthly_revenue')['unit'],'source_reported')

    @staticmethod
    def amount(data):
        return next(row for row in data['financial_metrics'] if row['metric'] == 'monthly_revenue')

    def normalize_separate(self):
        self.evidence['decisions'][0]['statement_scope'] = 'separate'
        self.proof.write_bytes(canonical(self.evidence))
        return self.normalize()

    def normalize_quarter(self, observed='2020-11-10T06:00:00Z', *, dataset=94831, name='測試公司'):
        from local.tests.quarterly_fixtures import normalize_csv, save_csv
        row = {'出表日期': '1091110', '年度': '109', '季別': '3', '公司代號': '2330',
               '公司名稱': name, '資產總計': '80'}
        resource = {94831: 't187ap07_L_ci.csv', 91967: 't187ap07_O_ci.csv'}[dataset]
        save_csv(self.root, dataset, resource, row, observed=observed)
        balance = self.root/'balance.json'
        normalize_csv(self.root/'manifest.json', dataset, '2330', balance)
        return balance

    def test_later_quarter_keeps_the_company_source_and_industry(self):
        research(self.root, self.normalize(), '2330')
        balance = self.normalize_quarter('2026-11-16T08:00:00Z')
        combined = research(self.root, balance, '2330')
        stock = stock_node(combined, 'TW:2330')
        self.assertEqual((stock['label'], stock.get('industry'), stock.get('source_id')),
                         ('測試公司', '24', 'twse_companies'))

    def test_quarter_stock_cannot_add_provenance_to_displace_the_company(self):
        research(self.root, self.normalize(), '2330')
        quarter = self.normalize_quarter('2026-11-16T08:00:00Z', name='季報簡稱')
        data = json.loads(quarter.read_bytes())
        for extra in (dict(source_id=None), dict(source_id='mops_94831'), dict(industry='99')):
            with self.subTest(extra=extra):
                changed = copy.deepcopy(data)
                changed['stocks'][0].update(extra)
                self.assert_registration_rejected(changed, 'quarterly stock identity')
        node = stock_node(research(self.root, quarter, '2330'), 'TW:2330')
        self.assertEqual(node.get('source_id'), 'twse_companies')

    def test_newer_company_observation_supersedes_the_old_master_before_a_quarter(self):
        original = self.normalize(False)
        research(self.root, original, '2330')
        renamed = COMPANY.replace('測試公司,24'.encode(), '新版公司,25'.encode())
        with patch('local.collect_official.fetch_csv', side_effect=[renamed, REVENUE]), \
                patch('local.collect_official.now', return_value='2026-11-15T09:00:00Z'), \
                patch('local.collect_official.time.sleep'):
            download(REGISTRY, self.root/'updated')
        path = self.root/'updated.json'
        import_main(['--snapshot-dir', str(self.root/'updated'), '--symbols', '2330',
                     '--as-of', '2026-11-15', '--output', str(path)])
        research(self.root, path, '2330')
        current = research(self.root, self.normalize_quarter('2026-11-16T08:00:00Z'), '2330')
        stock = stock_node(current, 'TW:2330')
        self.assertEqual((stock['label'], stock['industry']), ('新版公司', '25'))

    def earlier_company_receipt(self):
        path = self.root/'raw/retrieval_manifest.json'
        manifest = json.loads(path.read_bytes())
        company, = [r for r in manifest['datasets'] if r['dataset_id'] == 'twse_companies']
        company['retrieved_at'] = '2026-11-15T07:59:00Z'
        path.write_bytes(canonical(manifest))
        return company['retrieved_at']

    def both_orders(self, master, other, label='case'):
        for first, second in ((master, other), (other, master)):
            root = self.root/f'{label}-{first.stem}'
            root.mkdir()
            yield root, first, second, master

    def plain_stock(self, name, observed):
        path = self.root/'plain.json'
        stock = dict(stock_id='TW:2330', market='TW', ticker='2330', name=name)
        path.write_bytes(canonical(dict(stocks=[stock], sources=[], metadata=dict(observed_at=observed))))
        return path

    def standalone_company(self, master):
        data = json.loads(master.read_bytes())
        company = self.root/'company.json'
        source, = [s for s in data['sources'] if s['source_id'] == 'twse_companies']
        receipt, = [r for r in data['metadata']['source_snapshots'] if r['dataset_id'] == 'twse_companies']
        company.write_bytes(canonical(dict(stocks=data['stocks'], sources=[source],
                                           metadata=dict(observed_at=WHEN, source_snapshots=[receipt]))))
        return company

    def test_standalone_company_requires_matching_receipts_when_listed(self):
        path = self.standalone_company(self.normalize())
        data = json.loads(path.read_bytes())
        receipt, = data['metadata']['source_snapshots']
        other = dict(receipt, dataset_id='tpex_companies')
        for receipts in ([], [other], [receipt, other], [dict(receipt, dataset_id='other')]):
            with self.subTest(sources=[r['dataset_id'] for r in receipts]):
                data['metadata']['source_snapshots'] = receipts
                self.assert_registration_rejected(data, 'company receipt sources')

    def test_company_receipt_needs_a_time_even_without_monthly_revenue(self):
        path = self.standalone_company(self.normalize())
        data = json.loads(path.read_bytes())
        receipt, = data['metadata']['source_snapshots']
        del receipt['retrieved_at']
        self.assert_registration_rejected(data, 'company receipt time')
        # Legacy direct normalization has no source receipts at all.
        del data['metadata']['source_snapshots']
        path.write_bytes(canonical(data))
        stock = stock_node(research(self.root, path, '2330'), 'TW:2330')
        self.assertEqual(stock['source_id'], 'twse_companies')

    def test_matching_plain_stock_between_company_receipt_and_revenue_preserves_master(self):
        self.earlier_company_receipt()
        master = self.normalize()
        plain = self.plain_stock('測試公司', '2026-11-15T07:59:30Z')
        quarter = self.normalize_quarter('2026-11-16T08:00:00Z', name='季報簡稱')
        for root, first, second, _ in self.both_orders(master, plain):
            with self.subTest(order=root.name):
                research(root, first, '2330')
                research(root, second, '2330')
                node = stock_node(research(root, quarter, '2330'), 'TW:2330')
                self.assertEqual((node['label'], node.get('industry'), node.get('source_id')),
                                 ('測試公司', '24', 'twse_companies'))

    def tied_inputs(self):
        for separate in (False, True):
            stamp = self.earlier_company_receipt() if separate else WHEN
            master = self.normalize()
            quarter = self.normalize_quarter(stamp, dataset=91967).rename(self.root/f'quarter-{separate}.json')
            yield from self.both_orders(master, quarter, f'quarter-{separate}')
            if separate:
                company = self.standalone_company(master)
                yield from self.both_orders(company, quarter, 'standalone')
                yield from self.both_orders(master, self.plain_stock('異名', stamp), 'plain')
                yield from self.both_orders(company, self.plain_stock('異名', WHEN), 'batch')

    def test_tied_plain_row_cannot_displace_company_before_a_later_quarter(self):
        quarter = self.normalize_quarter('2026-11-16T08:00:00Z')
        plain = self.plain_stock('測試公司', WHEN)
        for separate in (False, True):
            if separate:
                self.earlier_company_receipt()
            for root, first, second, _ in self.both_orders(self.normalize(), plain, f'plain-{separate}'):
                with self.subTest(order=root.name):
                    research(root, first, '2330')
                    current = research(root, second, '2330')
                    self.assertEqual(stock_node(current, 'TW:2330').get('source_id'), 'twse_companies')
                    node = stock_node(research(root, quarter, '2330'), 'TW:2330')
                    self.assertEqual(node.get('source_id'), 'twse_companies')

    def test_company_receipt_before_another_market_quarter_and_later_revenue(self):
        self.earlier_company_receipt()
        master = self.normalize()
        quarter = self.normalize_quarter('2026-11-15T07:59:30Z', dataset=91967, name='另一市場')
        for root, first, second, _ in self.both_orders(master, quarter):
            with self.subTest(order=root.name):
                research(root, first, '2330')
                node = stock_node(research(root, second, '2330'), 'TW:2330')
                self.assertEqual((node['label'], node.get('source_id')), ('另一市場', None))

    def test_tied_company_requires_consistent_identity_even_at_an_early_cutoff(self):
        for root, first, second, _ in self.tied_inputs():
            with self.subTest(order=root.name):
                prior = research(root, first, '2330')
                pointer = (root/'runs/latest.json').read_bytes()
                with self.assertRaisesRegex(ValueError, 'conflicting same-time revision'):
                    research(root, second, '2330', known_at=prior.report['known_at'])
                self.assertEqual((root/'runs/latest.json').read_bytes(), pointer)
                self.assertEqual(research(root, first, '2330').facts['facts'], prior.facts['facts'])

    def test_legacy_tied_company_conflict_is_rejected_only_once_both_are_visible(self):
        import sqlite3
        from local.research_history import TABLE
        # Older ledgers could register these two observations together.
        from local.dates import timestamp
        before, after = '2026-11-15T09:00:00Z', '2026-11-15T10:00:00Z'
        for root, first, second, master in self.tied_inputs():
            with self.subTest(order=root.name):
                ledger = sqlite3.connect(root/'ledger.db')
                self.addCleanup(ledger.close)
                with ledger:
                    ledger.execute(TABLE)
                    for path, recorded in ((first, before), (second, after)):
                        data = json.loads(path.read_bytes())
                        raw = canonical(data)
                        observed = timestamp(data['metadata']['observed_at']).isoformat(timespec='microseconds')
                        ledger.execute('INSERT INTO research_snapshots VALUES(?,?,?,?)',
                                       (hashlib.sha256(raw).hexdigest(), observed, recorded, raw.decode()))
                for path in (first, second):
                    prior = research(root, path, '2330', known_at=before)
                    self.assertFalse(prior.report['registered_snapshot']['inserted'])
                    stock = stock_node(prior, 'TW:2330')
                    self.assertEqual(stock.get('source_id'), 'twse_companies' if first == master else None)
                    with self.assertRaisesRegex(ValueError, 'conflicting same-time revision'):
                        research(root, path, '2330', known_at=after)

    def test_later_quarter_from_another_market_does_not_inherit_the_company(self):
        research(self.root, self.normalize(), '2330')
        path = self.normalize_quarter('2026-11-16T08:00:00Z', dataset=91967, name='另一市場')
        current = research(self.root, path, '2330')
        stock = stock_node(current, 'TW:2330')
        self.assertEqual((stock['label'], stock.get('industry'), stock.get('source_id')),
                         ('另一市場', None, None))

    def test_late_company_registration_does_not_rewrite_the_quarter_only_cutoff(self):
        balance = self.normalize_quarter('2026-11-16T08:00:00Z', name='季報簡稱')
        first = research(self.root, balance, '2330')
        current = research(self.root, self.normalize(), '2330')
        stock = stock_node(current, 'TW:2330')
        self.assertEqual((stock['label'], stock['industry'], stock['source_id']),
                         ('測試公司', '24', 'twse_companies'))
        self.assertEqual(len(current.facts['facts']), 4)
        early = research(self.root, balance, '2330', known_at=first.report['known_at'])
        self.assertEqual(early.facts, first.facts)
        earlier = stock_node(early, 'TW:2330')
        self.assertEqual(earlier['label'], '季報簡稱')
        self.assertNotIn('source_id', earlier)

    def test_reviewed_monthly_and_quarterly_share_ledger_without_rebasing_monthly(self):
        monthly = self.normalize()
        first = research(self.root, monthly, '2330')
        balance = self.normalize_quarter()
        combined = research(self.root, balance, '2330')
        self.assertEqual({r['source_id'] for r in combined.facts['facts']},
                         {'twse_monthly_revenue', 'mops_94831'})
        self.assertEqual(research(self.root, monthly, '2330', known_at=first.facts['scope']['known_at']).facts,
                         first.facts)
        with self.assertRaisesRegex(ValueError, 'normalization version.*separate ledger'):
            research(self.root, self.normalize(False), '2330')

    def test_monthly_fact_cannot_redeclare_another_version_under_same_policy(self):
        path = self.normalize()
        data = json.loads(path.read_bytes())
        data['financial_metrics'][0]['normalization_version'] = 'unreviewed-replacement'
        path.write_bytes(canonical(data))
        with self.assertRaisesRegex(ValueError, 'normalization version'):
            run(path, ['2330'], history_db=self.root/'ledger.db', output_root=self.root/'runs')

    def test_source_file_cannot_be_its_own_independent_evidence(self):
        decision = self.evidence['decisions'][0]
        (self.root/'statement.txt').write_bytes(REVENUE)
        decision['references'][0]['sha256'] = hashlib.sha256(REVENUE).hexdigest()
        self.proof.write_bytes(canonical(self.evidence))
        with self.assertRaisesRegex(ValueError, 'independent'):
            self.normalize()

    def test_empty_review_and_tampered_evidence_are_rejected(self):
        # Empty decisions are not a successful unit review.
        original = copy.deepcopy(self.evidence)
        self.evidence['decisions'] = []
        self.proof.write_bytes(canonical(self.evidence))
        with self.assertRaisesRegex(ValueError,'decisions'):
            self.normalize()
        self.proof.write_bytes(canonical(original))
        (self.root/'statement.txt').write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError,'checksum'):
            self.normalize()

    def test_evidence_is_bound_to_exact_raw_source_snapshot(self):
        self.evidence['decisions'][0]['raw_snapshot_sha256'] = '0'*64
        self.proof.write_bytes(canonical(self.evidence))
        with self.assertRaisesRegex(ValueError,'raw snapshot mismatch'):
            self.normalize()

    def test_official_converted_rows_cannot_drop_their_version(self):
        path = self.normalize()
        data = json.loads(path.read_bytes())
        del data['financial_metrics'][0]['normalization_version']
        path.write_bytes(canonical(data))
        with self.assertRaisesRegex(ValueError, 'normalization version'):
            research(self.root, path, '2330')

    def test_monthly_markets_use_one_policy_even_at_an_earlier_cutoff(self):
        path = self.normalize()
        first = research(self.root, path, '2330')
        pointer = (self.root / 'runs/latest.json').read_bytes()
        other = self.normalize(False)
        other.write_bytes(other.read_bytes().replace(b'twse_', b'tpex_'))
        with self.assertRaisesRegex(ValueError, 'normalization version.*separate ledger'):
            research(self.root, other, '2330', known_at=first.report['known_at'])
        self.assertEqual((self.root / 'runs/latest.json').read_bytes(), pointer)
        self.assertEqual(research(self.root, path, '2330').facts['facts'], first.facts['facts'])

    def test_source_adapter_change_is_not_hidden_by_an_earlier_cutoff(self):
        path = self.normalize()
        first = research(self.root, path, '2330')
        data = json.loads(path.read_bytes())
        data['metadata']['adapter_version'] = 'new-csv-adapter'
        path.write_bytes(canonical(data))
        with self.assertRaisesRegex(ValueError, 'normalization version.*separate ledger'):
            research(self.root, path, '2330', known_at=first.report['known_at'])

    def test_separate_official_decisions_do_not_force_unit_conversion_of_remaining_rows(self):
        path = self.normalize()
        data = json.loads(path.read_bytes())
        unverified = json.loads(self.normalize(False).read_bytes())
        data['financial_metrics'].extend(dict(row, period_end='2026-09-30')
                                         for row in unverified['financial_metrics'])
        path.write_bytes(canonical(data))
        facts = research(self.root, path, '2330').facts['facts']
        amounts = {r['period_end']: r for r in facts if r['metric'] == 'monthly_revenue'}
        self.assertEqual(amounts['2026-10-31']['unit'], 'TWD')
        self.assertEqual(amounts['2026-09-30']['unit'], 'source_reported')
        self.assertNotIn('normalization_version', amounts['2026-09-30'])

    def test_reviewed_monthly_source_requires_a_named_policy(self):
        path = self.normalize()
        original = json.loads(path.read_bytes())
        for bad in (False, 0, '', '  ', 'unknown-policy', None):
            with self.subTest(version=bad):
                data = copy.deepcopy(original)
                data['metadata']['normalization_version'] = bad
                for row in data['financial_metrics']:
                    row['normalization_version'] = bad
                self.assert_registration_rejected(data, 'normalization version')
        self.assertFalse((self.root / 'runs/latest.json').exists())

    def test_unreviewed_amount_cannot_adopt_the_policy_by_copying_its_version(self):
        data = json.loads(self.normalize(False).read_bytes())
        data['metadata']['normalization_version'] = VERSION
        for row in data['financial_metrics']:
            row['normalization_version'] = VERSION
        path = self.root / 'mislabelled.json'
        path.write_bytes(canonical(data))
        with self.assertRaisesRegex(ValueError, 'normalization version'):
            research(self.root, path, '2330')

    def test_quarterly_first_then_monthly_retains_each_unit_and_old_cutoff(self):
        quarter = self.normalize_quarter()
        first = research(self.root, quarter, '2330')
        monthly = self.normalize()
        mixed = research(self.root, monthly, '2330')
        fields = {f['metric']: f for f in mixed.facts['facts']}
        self.assertEqual(fields['monthly_revenue']['unit'], 'TWD')
        self.assertEqual(fields['total_assets']['unit'], 'source_reported')
        self.assertEqual(research(self.root, monthly, '2330', known_at=first.report['known_at']).facts, first.facts)

    def test_invalid_monthly_evidence_binding_cannot_enter_a_mixed_ledger(self):
        first = research(self.root, self.normalize_quarter(), '2330')
        path = self.normalize()
        original = json.loads(path.read_bytes())
        for field in ('source_digest', 'binding', 'invalid_digest', 'wrong_scale', 'wrong_unit', 'wrong_value'):
            with self.subTest(field=field):
                data = copy.deepcopy(original)
                amount = self.amount(data)
                if field == 'source_digest':
                    amount['normalization']['raw_snapshot_sha256'] = 'f' * 64
                elif field == 'binding':
                    amount['normalization']['evidence_manifest_sha256'] = 'f' * 64
                elif field == 'invalid_digest':
                    data['metadata']['unit_evidence_sha256'] = 'broken'
                    for row in data['financial_metrics']:
                        row['normalization']['evidence_manifest_sha256'] = 'broken'
                elif field == 'wrong_scale':
                    amount['normalization']['multiplier'] = 1
                elif field == 'wrong_unit':
                    amount['unit'] = 'source_reported'
                else:
                    amount['value'] += 1
                self.assert_registration_rejected(data, 'normalization version', known_at=first.report['known_at'])

    def test_malformed_receipt_or_no_review_cannot_claim_the_official_policy(self):
        path = self.normalize()
        original = json.loads(path.read_bytes())
        unverified = json.loads(self.normalize(False).read_bytes())
        for receipts in (None, [{}], [{'dataset_id': []}], 'unavailable', 'no_decisions'):
            with self.subTest(receipts=receipts):
                data = copy.deepcopy(original)
                if receipts == 'no_decisions':
                    data['financial_metrics'] = unverified['financial_metrics']
                else:
                    data['metadata']['source_snapshots'] = receipts
                self.assert_registration_rejected(data, 'normalization version')

    def test_unverified_monthly_rows_retain_only_raw_scale_in_a_mixed_batch(self):
        from local.financial_review import review
        path = self.normalize()
        reviewed = json.loads(path.read_bytes())
        subset = json.loads(self.normalize(False).read_bytes())
        subset['metadata'] = reviewed['metadata']
        for change in (dict(unit='TWD_thousands'), dict(unit='USD', currency='USD'), dict(currency='USD'),
                       dict(statement_scope='consolidated'), dict(unit='percent')):
            with self.subTest(change=change):
                data = copy.deepcopy(reviewed)
                amount = self.amount(subset)
                data['financial_metrics'].append(dict(amount, period_end='2026-09-30', **change))
                self.assert_registration_rejected(data, 'unreviewed monthly')
        result = review(subset, subset, ['2330'])
        statuses = {r['metric']: r['status'] for r in result['rows']}
        self.assertEqual(statuses['monthly_revenue'], 'unit_unverified')

    def test_reference_location_and_independent_hash_must_survive_normalization(self):
        path = self.normalize()
        original = json.loads(path.read_bytes())
        for problem in ('missing', 'empty', 'locator', 'url', 'same_source', 'invalid_digest', 'path', 'shape'):
            with self.subTest(problem=problem):
                data = copy.deepcopy(original)
                evidence = data['financial_metrics'][0]['normalization']
                ref = evidence['references'][0]
                if problem == 'missing':
                    del evidence['references']
                elif problem == 'empty':
                    evidence['references'] = []
                elif problem == 'shape':
                    evidence['references'] = [None]
                else:
                    ref.update({'locator': {'locator': ' '}, 'url': {'url': 'http://example.org'},
                                'same_source': {'sha256': evidence['raw_snapshot_sha256']},
                                'invalid_digest': {'sha256': '?'},
                                'path': {'path': '../other.txt'}}[problem])
                self.assert_registration_rejected(data, 'financial evidence')

    def test_one_source_stock_and_month_has_one_decision_across_amount_and_rates(self):
        path = self.normalize()
        reviewed = json.loads(path.read_bytes())
        unverified = json.loads(self.normalize(False).read_bytes())
        for problem in ('unreviewed_rate', 'scope', 'reference'):
            with self.subTest(problem=problem):
                data = copy.deepcopy(reviewed)
                rate = next(row for row in data['financial_metrics'] if row['metric'] == 'monthly_revenue_mom_pct')
                if problem == 'unreviewed_rate':
                    other = next(row for row in unverified['financial_metrics'] if row['metric'] == rate['metric'])
                    rate.clear()
                    rate.update(other)
                elif problem == 'scope':
                    rate.update(statement_scope='separate', consolidation='separate')
                else:
                    rate['normalization']['references'][0]['locator'] = 'another cell'
                self.assert_registration_rejected(data, 'monthly normalization version')

    def assert_registration_rejected(self, data, message, **options):
        path = self.root / 'rejected.json'
        path.write_bytes(canonical(data))
        with self.assertRaisesRegex(ValueError, message):
            research(self.root, path, '2330', **options)

    def test_monthly_identity_must_agree_with_the_source_and_calendar_month(self):
        original = json.loads(self.normalize().read_bytes())
        for problem in ('non_month_end', 'company_source', 'disguised_source', 'company_only'):
            with self.subTest(problem=problem):
                data = copy.deepcopy(original)
                amount = self.amount(data)
                if problem == 'non_month_end':
                    amount['period_end'] = '2026-10-30'
                else:
                    amount['source_id'] = 'twse_companies'
                    if problem == 'disguised_source':
                        del amount['normalization_version']
                    if problem == 'company_only':
                        data['financial_metrics'] = [amount]
                        data['documents'] = []
                        data['sources'] = [s for s in data['sources'] if s['source_id'] == amount['source_id']]
                self.assert_registration_rejected(data, 'monthly')
        self.assertFalse((self.root / 'runs/latest.json').exists())

    def test_undecided_rows_cannot_claim_a_different_raw_scale(self):
        for change in (dict(raw_value=111), dict(raw_unit='TWD_thousands')):
            with self.subTest(change=change):
                data = json.loads(self.normalize(False).read_bytes())
                amount = self.amount(data)
                amount.update(change)
                self.assert_registration_rejected(data, 'unreviewed monthly')

    def test_same_policy_withdrawal_and_redelivery_keep_the_quarter(self):
        path = self.normalize()
        original = research(self.root, path, '2330')
        prior = research(self.root, self.normalize_quarter(), '2330')
        pointer = (self.root / 'runs/latest.json').read_bytes()
        data = json.loads(path.read_bytes())
        row = self.amount(data)
        key = {k: row[k] for k in ('stock_id', 'metric', 'period_type', 'period_end')}
        stamp = '2026-11-16T08:00:00Z'
        notice = dict(schema_version='source-revision-1', action='withdraw', group='financial_metrics',
                      source_id=row['source_id'], key=key, source_reference='fixture', evidence='synthetic',
                      target_snapshot_sha256=original.report['registered_snapshot']['sha256'],
                      effective_at=stamp, published_at=stamp)
        source = next(s for s in data['sources'] if s['source_id'] == row['source_id'])
        data.update(metadata=dict(observed_at=stamp), sources=[source], documents=[], financial_metrics=[],
                    source_revision=notice)
        self.assert_registration_rejected(data, 'normalization version', enable_source_revisions=True)
        self.assertEqual((self.root / 'runs/latest.json').read_bytes(), pointer)
        data['metadata']['normalization_version'] = VERSION
        path.write_bytes(canonical(data))
        current = research(self.root, path, '2330', enable_source_revisions=True)
        metrics = {r['metric'] for r in current.facts['facts']}
        self.assertNotIn('monthly_revenue', metrics)
        self.assertIn('total_assets', metrics)
        repeated = research(self.root, path, '2330')
        self.assertEqual(repeated.facts['facts'], current.facts['facts'])
        self.assertEqual(audit_bundle(self.root / 'runs', prior.report['run']).facts, prior.facts)

    def test_same_time_decision_conflict_cannot_hide_behind_old_cutoff(self):
        path = self.normalize()
        old = research(self.root, path, '2330')
        latest = (self.root / 'runs/latest.json').read_bytes()
        changed = json.loads(self.normalize_separate().read_bytes())
        self.assert_registration_rejected(changed, 'conflicting same-time revision', known_at=old.report['known_at'])
        self.assertEqual((self.root / 'runs/latest.json').read_bytes(), latest)
        self.assertEqual(len(research(self.root, self.normalize_quarter(), '2330').facts['facts']), 4)

    def test_same_time_company_provenance_and_concise_quarterly_identity_can_coexist(self):
        first = research(self.root, self.normalize(), '2330')
        data = json.loads(self.normalize_quarter(WHEN).read_bytes())
        path = self.root / 'combined.json'
        path.write_bytes(canonical(data))
        self.assertEqual(len(research(self.root, path, '2330').facts['facts']), 4)
        self.assertEqual(research(self.root, path, '2330', known_at=first.report['known_at']).facts, first.facts)
        data['stocks'][0]['name'] = '另一家公司'
        self.assert_registration_rejected(data, 'conflicting same-time revision', known_at=first.report['known_at'])

    def test_unversioned_official_adapter_cannot_assign_monthly_money_to_another_feed(self):
        data = json.loads(self.normalize(False).read_bytes())
        data['sources'].append(dict(source_id='other', provider='other'))
        amount = self.amount(data)
        amount.update(source_id='other', unit='TWD')
        self.assert_registration_rejected(data, 'monthly')

    def test_early_cutoff_does_not_hide_conflicting_monthly_source_or_document(self):
        path = self.normalize()
        prior = research(self.root, path, '2330')
        original = json.loads(path.read_bytes())
        for group, field in [('sources', 'provider'), ('documents', 'title')]:
            with self.subTest(group=group):
                data = copy.deepcopy(original)
                data[group][0][field] = 'different'
                self.assert_registration_rejected(data, 'conflicting same-time revision',
                                                  known_at=prior.report['known_at'])

    def test_later_source_conflict_is_rejected_even_when_saving_an_earlier_view(self):
        path = self.normalize()
        first = research(self.root, path, '2330')
        latest = (self.root / 'runs/latest.json').read_bytes()
        cutoff = first.report['known_at']
        other = json.loads(path.read_bytes().replace(b'twse_', b'tpex_'))
        other['metadata']['observed_at'] = '2026-11-15T08:00:01Z'
        company = next(r for r in other['metadata']['source_snapshots'] if r['dataset_id'] == 'tpex_companies')
        company['retrieved_at'] = other['metadata']['observed_at']
        compact = {k: other['stocks'][0][k] for k in ('stock_id', 'name', 'ticker', 'market')}
        independent = dict(stocks=[compact], sources=[dict(source_id='other', provider='test')],
                           financial_metrics=[dict(stock_id='TW:2330', source_id='other', metric='monthly_revenue',
                              period_end='2026-10-31', period_type='month', value=10, unit='source_reported',
                              available_at='2026-11-16T08:00:00Z')],
                           metadata=dict(observed_at='2026-11-16T08:00:00Z'))
        for data in (other, independent):
            with self.subTest(source=data['sources'][0]['source_id']):
                self.assert_registration_rejected(data, 'reconciliation', known_at=cutoff)
                self.assertEqual((self.root / 'runs/latest.json').read_bytes(), latest)
        self.assertEqual(research(self.root, path, '2330').facts['facts'], first.facts['facts'])

    def test_two_sources_in_one_new_batch_cannot_bypass_the_earlier_cutoff(self):
        first = research(self.root, self.normalize_quarter(), '2330')
        original = self.normalize().read_bytes()
        data = json.loads(original)
        other = json.loads(original.replace(b'twse_', b'tpex_'))
        data['sources'].extend(other['sources'])
        data['metadata']['source_snapshots'].extend(other['metadata']['source_snapshots'])
        data['documents'].extend(other['documents'])
        data['financial_metrics'].extend(other['financial_metrics'])
        self.assert_registration_rejected(data, 'reconciliation', known_at=first.report['known_at'])

    def test_changed_review_cannot_shift_the_original_observation_by_one_second(self):
        first = research(self.root, self.normalize(), '2330')
        latest = (self.root / 'runs/latest.json').read_bytes()
        original = json.loads(self.normalize_separate().read_bytes())
        for group in ('financial_metrics', 'documents', 'metadata'):
            with self.subTest(group=group):
                data = copy.deepcopy(original)
                shifted = '2026-11-15T08:00:01Z'
                if group == 'metadata':
                    data[group]['observed_at'] = shifted
                else:
                    for row in data[group]:
                        row['available_at'] = shifted
                self.assert_registration_rejected(data, 'receipt time', known_at=first.report['known_at'])
                self.assertEqual((self.root / 'runs/latest.json').read_bytes(), latest)

    def test_only_a_declared_company_source_can_supply_the_full_stock_at_a_tie(self):
        first = research(self.root, self.normalize_quarter(WHEN), '2330')
        data = json.loads(self.normalize().read_bytes())
        data['sources'] = [s for s in data['sources'] if s['source_id'] != 'twse_companies']
        self.assert_registration_rejected(data, 'company source', known_at=first.report['known_at'])
        self.assertEqual(len(research(self.root, self.normalize(), '2330').facts['facts']), 4)

    def test_an_undeclared_receipt_cannot_move_the_monthly_observation(self):
        data = json.loads(self.normalize().read_bytes())
        metadata = data['metadata']
        metadata['observed_at'] = '2026-11-15T08:00:01Z'
        metadata['source_snapshots'].append(dict(metadata['source_snapshots'][0], dataset_id='extra',
                                                 retrieved_at=metadata['observed_at']))
        self.assert_registration_rejected(data, 'receipt sources')

    def test_a_company_receipt_cannot_rerank_a_changed_monthly_review(self):
        first = research(self.root, self.normalize(), '2330')
        latest = (self.root / 'runs/latest.json').read_bytes()
        data = json.loads(self.normalize_separate().read_bytes())
        metadata = data['metadata']
        metadata['observed_at'] = '2026-11-15T08:00:01Z'
        receipts = {r['dataset_id']: r for r in metadata['source_snapshots']}
        receipts['twse_companies']['retrieved_at'] = metadata['observed_at']
        for stamp in (WHEN, '2026-11-15T07:59:59Z'):
            with self.subTest(stamp=stamp):
                receipts['twse_monthly_revenue']['retrieved_at'] = stamp
                for row in data['financial_metrics'] + data['documents']:
                    row['available_at'] = stamp
                data['documents'][0]['published_at'] = stamp
                self.assert_registration_rejected(data, 'monthly revenue', known_at=first.report['known_at'])
                self.assertEqual((self.root / 'runs/latest.json').read_bytes(), latest)

    def test_company_feed_cannot_claim_a_monthly_document(self):
        first = research(self.root, self.normalize_quarter(), '2330')
        data = json.loads(self.normalize().read_bytes())
        data['documents'][0]['source_id'] = 'twse_companies'
        self.assert_registration_rejected(data, 'monthly document', known_at=first.report['known_at'])

    def test_earlier_batch_can_arrive_late_without_replacing_a_later_review(self):
        first = research(self.root, self.normalize(), '2330')
        path = self.normalize_separate()
        data = json.loads(path.read_bytes())
        earlier = '2026-11-15T07:59:59Z'
        data['metadata']['observed_at'] = earlier
        for receipt in data['metadata']['source_snapshots']:
            receipt['retrieved_at'] = earlier
        for row in data['financial_metrics'] + data['documents']:
            row['available_at'] = earlier
        data['documents'][0]['published_at'] = earlier
        path.write_bytes(canonical(data))
        late = research(self.root, path, '2330')
        self.assertEqual(late.facts['facts'], first.facts['facts'])

    def test_monthly_document_prefix_and_source_must_match_in_both_directions(self):
        path = self.normalize(False)
        first = research(self.root, path, '2330')
        original = json.loads(path.read_bytes())
        for sid, prefix in [('other', 'twse_monthly_revenue'), ('twse_monthly_revenue', 'tpex_monthly_revenue')]:
            with self.subTest(source=sid):
                stock = {k: original['stocks'][0][k] for k in ('stock_id', 'name', 'ticker', 'market')}
                doc = dict(original['documents'][0], source_id=sid, document_id=prefix + ':2330:2026-10')
                data = dict(stocks=[stock], sources=[dict(source_id=sid, provider='synthetic')],
                            metadata=dict(observed_at='2026-11-16T08:00:00Z'), documents=[doc])
                self.assert_registration_rejected(data, 'monthly document', known_at=first.report['known_at'])

    def test_reviewed_monthly_cells_must_match_the_source_document(self):
        first = research(self.root, self.normalize_quarter(), '2330')
        original = json.loads(self.normalize().read_bytes())
        for change in ('amount_month', 'document_month', 'different_symbol', 'no_document', 'identifier'):
            with self.subTest(change=change):
                data = copy.deepcopy(original)
                doc = data['documents'][0]
                if change == 'amount_month':
                    self.amount(data)['period_end'] = '2026-09-30'
                elif change == 'document_month':
                    doc['period_end'] = '2026-09-30'
                elif change == 'different_symbol':
                    data['stocks'].append(dict(data['stocks'][0], stock_id='TW:2222', ticker='2222'))
                    doc['stock_ids'] = ['TW:2222']
                elif change == 'no_document':
                    data['documents'] = []
                else:
                    doc['document_id'] = doc['document_id'].replace('2026-10', '2026-09')
                self.assert_registration_rejected(data, 'monthly document', known_at=first.report['known_at'])

    def test_missing_company_receipt_hash_preserves_the_last_restorable_run(self):
        first = research(self.root, self.normalize_quarter(), '2330')
        pointer = (self.root / 'runs/latest.json').read_bytes()
        path = self.normalize()
        data = json.loads(path.read_bytes())
        company = next(r for r in data['metadata']['source_snapshots'] if r['dataset_id'] == 'twse_companies')
        del company['sha256']
        self.assert_registration_rejected(data, 'source_snapshots', known_at=first.report['known_at'])
        self.assertEqual((self.root / 'runs/latest.json').read_bytes(), pointer)
        self.assertEqual(audit_bundle(self.root / 'runs', first.report['run']).facts, first.facts)
        self.assertEqual(len(research(self.root, path, '2330').facts['facts']), 4)
