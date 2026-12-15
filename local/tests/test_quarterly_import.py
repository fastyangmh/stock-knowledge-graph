"""Private quarterly CSV -> normalized input -> SQLite research and audited facts."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from local.bundle_audit import audit_bundle
from local.tests.quarterly_fixtures import HEADERS, normalize_csv, quarterly_row, research, save_csv


class QuarterlyImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.manifest = self.root / 'manifest.json'
        self.output = self.root / 'input.json'
        self.columns = '出表日期,年度,季別,公司代號,公司名稱,營業收入,營業利益（損失）,本期淨利（淨損）,基本每股盈餘（元）'
        self.row = '1091110,109,3,1234,測試企業,0,-123,--,-0.1'
        self.raw = self.root / '91998.response'
        self.save(self.columns, self.row)

    def save(self, columns, row):
        selected = {
            '91995': ('利息淨收益', '本期稅後淨利（淨損）', '基本每股盈餘（元）'),
            '92000': ('保險服務結果', '本期淨利（淨損）', '基本每股盈餘'),
        }.get(self.raw.stem, self.columns.split(',')[5:])
        unused = [h for h in HEADERS[self.raw.stem] if h not in (*self.columns.split(',')[:5], *selected)]
        columns = columns + ',' + ','.join(unused)
        row = '\n'.join(line + ',' * len(unused) for line in row.splitlines())
        raw = (columns + '\n' + row + '\n').encode('utf-8-sig')
        self.raw.write_bytes(raw)
        self.entry = dict(id=91998, url='https://mopsfin.twse.com.tw/opendata/t187ap06_L_ci.csv',
                          catalog='https://data.gov.tw/dataset/91998', status='200', exit=0,
                          received_at='2020-11-10T02:00:00+00:00', bytes=len(raw),
                          sha256=hashlib.sha256(raw).hexdigest())
        self.manifest.write_text(json.dumps([self.entry]))

    def normalize(self, *options):
        return normalize_csv(self.manifest, 91998, '1234', self.output, *options)

    def research(self, **options):
        return research(self.root, self.output, '1234', **options)

    def test_securities_subtotal_difference_does_not_confirm_the_reported_income(self):
        row = quarterly_row('測試證券', {'收益': '150', '營業利益': '-10'})
        receipt = save_csv(self.root, 91996, 't187ap06_L_bd.csv', row)
        review = self.root/'review.json'
        review.write_text(json.dumps(dict(
            schema_version='quarterly-review-v1', dataset=91996, raw_sha256=receipt['sha256'],
            reviewed_at='2020-11-10T07:00:00Z', rows=[dict(
                stock_id='TW:1234', period_end='2020-09-30', statement_scope='consolidated',
                reference_url='https://issuer.example/2020q3.pdf', source_field='收益',
                raw_unit='TWD_thousands', reference_unit='TWD_thousands', reference_value='149',
                report_basis='cumulative', locator='p.6 income subtotal',
            )],
        )))
        normalize_csv(self.manifest, 91996, '1234', self.output, '--review', str(review))
        facts = self.research().facts['facts']
        income, = [f for f in facts if f['source_field'] == '收益']
        self.assertEqual(income['issuer_review']['status'], 'value_mismatch')
        self.assertEqual((income['value'], income['unit']), (150, 'source_reported'))
        self.assertIsNone(income['currency'])
        self.assertIsNone(income['report_basis'])
        self.assertIsNone(income['statement_scope'])

    def test_securities_income_rejects_wrong_market_resource_sector_and_drift(self):
        row = quarterly_row('測試證券', {'收益': '100'})
        expected = HEADERS['91996']
        for filename, columns, error in (
            ('t187ap06_O_bd.csv', expected, 'unapproved resource'),
            ('t187ap06_L_bd.csv', HEADERS['91999'], 'missing quarterly fields'),
            ('t187ap06_L_bd.csv', [c for c in expected if c != '營業外損益'], 'missing published fields'),
            ('t187ap06_L_bd.csv', [*expected, '另一期別'], 'unknown quarterly fields'),
        ):
            with self.subTest(error=error):
                save_csv(self.root, 91996, filename, row, columns=columns)
                with self.assertRaisesRegex(ValueError, error):
                    normalize_csv(self.manifest, 91996, '1234', self.output)
                self.assertFalse(self.output.exists())

    def test_mixed_industry_income_keeps_its_own_scope_and_missing_eps(self):
        row = quarterly_row('測試異業', {
            '收入': '350', '支出': '360', '本期淨利（淨損）': '-7', '基本每股盈餘（元）': 'N/A',
        })
        save_csv(self.root, 92001, 't187ap06_L_mim.csv', row)
        data = normalize_csv(self.manifest, 92001, '1234', self.output)
        self.assertEqual(data['sources'][0]['sector'], 'mixed_industry')
        self.assertEqual(data['metadata']['missing_values'][0]['raw_value'], 'N/A')
        facts = self.research().facts['facts']
        self.assertEqual({f['metric']: f['value'] for f in facts},
                         {'mixed_industry_income': 350, 'net_income': -7})
        self.assertTrue(all(f['report_basis'] is None and f['unit'] == 'source_reported' for f in facts))

    def test_holding_company_uses_net_interest_income_and_after_tax_profit(self):
        row = quarterly_row('測試金控', {
            '利息淨收益': '10', '利息以外淨收益': '20', '淨收益': '30',
            '本期稅後淨利（淨損）': '-5', '基本每股盈餘（元）': '-0.1',
        })
        save_csv(self.root, 91999, 't187ap06_L_fh.csv', row)
        data = normalize_csv(self.manifest, 91999, '1234', self.output)
        self.assertEqual(data['sources'][0]['sector'], 'financial_holding')
        facts = self.research().facts['facts']
        self.assertEqual({f['metric']: f['value'] for f in facts},
                         {'net_interest_income': 10, 'net_income': -5, 'basic_eps': -0.1})

    def test_securities_income_keeps_sector_and_signed_values_in_audited_facts(self):
        row = quarterly_row('測試證券', {
            '收益': '100', '營業利益': '-15', '本期淨利（淨損）': '--', '基本每股盈餘（元）': '-0.5',
        })
        for dataset, market, resource in (
            (91996, 'TWSE', 't187ap06_L_bd.csv'), (94852, 'TPEx', 't187ap06_O_bd.csv'),
        ):
            with self.subTest(dataset=dataset):
                root = self.root / str(dataset)
                root.mkdir()
                save_csv(root, dataset, resource, row)
                output = root / 'normalized.json'
                data = normalize_csv(root/'manifest.json', dataset, '1234', output)
                source, = data['sources']
                self.assertEqual((source['market'], source['sector']), (market, 'securities_futures'))
                missing, = data['metadata']['missing_values']
                self.assertEqual(missing['source_field'], '本期淨利（淨損）')
                facts = research(root, output, '1234').facts['facts']
                self.assertEqual({f['metric']: f['value'] for f in facts},
                                 {'securities_income': 100, 'operating_income': -15, 'basic_eps': -0.5})
                self.assertEqual({f['source_id'] for f in facts}, {f'mops_{dataset}'})

    def test_raw_amounts_per_share_and_missing_survive_display_clipping(self):
        self.normalize()
        bundle = self.research()
        facts = {f['source_field']: f for f in bundle.facts['facts']}
        self.assertEqual({k:f['value'] for k,f in facts.items()},
                         {'營業收入':0, '營業利益（損失）':-123, '基本每股盈餘（元）':-0.1})
        self.assertEqual(facts['營業收入']['period_end'], '2020-09-30')
        self.assertEqual(facts['營業收入']['unit'], 'source_reported')
        self.assertEqual(facts['基本每股盈餘（元）']['measure'], 'per_share')
        self.assertIsNone(facts['營業收入']['report_basis'])
        self.assertEqual(facts['營業收入']['raw_sha256'], self.entry['sha256'])
        self.assertEqual(facts['營業收入']['source_available_at'], self.entry['received_at'])
        normalized = json.loads(self.output.read_text())
        self.assertEqual(normalized['documents'][0]['stock_ids'], ['TW:1234'])
        self.assertEqual(normalized['metadata']['missing_values'][0]['source_field'], '本期淨利（淨損）')

    def test_only_exact_issuer_cells_acquire_reviewed_units_and_basis(self):
        common = dict(stock_id='TW:1234', period_end='2020-09-30', statement_scope='consolidated',
                      reference_url='https://issuer.example/2020q3.pdf')
        review = dict(schema_version='quarterly-review-v1', dataset=91998, raw_sha256=self.entry['sha256'],
                      reviewed_at='2020-11-11T08:00:00Z', rows=[
                          dict(common, source_field='營業利益（損失）', raw_unit='TWD_thousands',
                               reference_unit='TWD_millions', reference_value='-0.123',
                               report_basis='cumulative', locator='p.3 January through September operating loss'),
                          dict(common, source_field='基本每股盈餘（元）', raw_unit='TWD_per_share',
                               reference_unit='TWD_per_share', reference_value='-0.09',
                               report_basis='single_period', locator='p.4 Q3 EPS')])
        path = self.root / 'review.json'
        path.write_text(json.dumps(review))
        self.normalize('--review', str(path))
        bundle = self.research()
        facts = {f['source_field']: f for f in bundle.facts['facts']}
        income = facts['營業利益（損失）']
        self.assertEqual((income['value'], income['unit'], income['report_basis']),
                         (-123, 'TWD_thousands', 'cumulative'))
        self.assertEqual(income['observed_at'], '2020-11-10T02:00:00.000000+00:00')
        self.assertEqual(income['source_available_at'], '2020-11-11T08:00:00+00:00')
        self.assertEqual(income['issuer_review']['locator'], 'p.3 January through September operating loss')
        eps = facts['基本每股盈餘（元）']
        self.assertEqual(eps['issuer_review']['status'], 'value_mismatch')
        self.assertIsNone(eps['report_basis'])
        self.assertIsNone(facts['營業收入']['currency'])
        review['rows'][1]['reference_value'] = '-0.10'
        path.write_text(json.dumps(review))
        self.output = self.root/'rechecked.json'
        self.normalize('--review', str(path))
        eps = json.loads(self.output.read_text())['financial_metrics'][-1]
        self.assertEqual((eps['unit'], eps['report_basis']), ('TWD_per_share', 'single_period'))

    def test_market_news_is_not_an_issuer_review(self):
        with self.assertRaisesRegex(ValueError, 'news'):
            self.reviewed_income('-123', self.entry['received_at'], 'https://openapi.twse.com.tw/v1/news/newsList')
        self.assertFalse(self.output.exists())

    def reviewed_income(self, value, reviewed_at, url='https://issuer.example/q3.pdf'):
        path = self.root/'review.json'
        review = dict(schema_version='quarterly-review-v1', dataset=91998,
                      raw_sha256=self.entry['sha256'], reviewed_at=reviewed_at, rows=[
                          dict(stock_id='TW:1234', period_end='2020-09-30', statement_scope='consolidated',
                               reference_url=url, source_field='營業利益（損失）',
                               raw_unit='TWD_thousands', reference_unit='TWD_thousands', reference_value=value,
                               report_basis='cumulative', locator='p.3 operating income')])
        path.write_text(json.dumps(review))
        self.normalize('--review', str(path))

    def test_review_of_same_raw_enriches_only_after_its_registration(self):
        self.save(self.columns, '1091110,109,3,1234,測試企業,--,-123,--,--')
        self.normalize()
        first = self.research()
        cutoff = first.facts['scope']['known_at']
        self.output = self.root/'reviewed.json'
        self.reviewed_income('-123', self.entry['received_at'])
        reviewed = self.research().facts['facts'][0]
        self.assertEqual(reviewed['unit'], 'TWD_thousands')
        earlier = self.research(known_at=cutoff)
        self.assertEqual(earlier.facts, first.facts)
        self.assertNotIn('issuer_review', earlier.facts['facts'][0])

    def test_independent_sheets_at_same_time_keep_their_sources_and_detect_name_conflicts(self):
        self.normalize()
        self.research()
        row = dict(zip(self.columns.split(',')[:5], self.row.split(',')[:5]))
        row['資產總計'] = '40'
        observed = self.entry['received_at']
        self.output = self.root/'balance.json'
        save_csv(self.root, 94831, 't187ap07_L_ci.csv', row, observed=observed)
        normalize_csv(self.manifest, 94831, '1234', self.output)
        combined = self.research()
        self.assertEqual({f['source_id'] for f in combined.facts['facts']}, {'mops_91998', 'mops_94831'})
        self.assertEqual(len(combined.facts['facts']), 4)
        row['公司名稱'] = '另一家公司'
        save_csv(self.root, 91967, 't187ap07_O_ci.csv', row, observed=observed)
        self.output = self.root/'inconsistent.json'
        normalize_csv(self.manifest, 91967, '1234', self.output)
        with self.assertRaisesRegex(ValueError, 'conflicting same-time revision'):
            self.research()

    def test_future_review_preserves_raw_fact_and_latest(self):
        self.normalize()
        self.research()
        self.output = self.root/'future.json'
        self.reviewed_income('-123', '2099-11-12T12:00:00Z')
        pointer = self.root/'runs/latest.json'
        before = pointer.read_bytes()
        with self.assertRaisesRegex(ValueError, 'review.*future'):
            self.research()
        self.assertEqual(before, pointer.read_bytes())

    def test_later_review_cannot_resolve_conflicting_raw_filings_at_same_observation(self):
        self.save(self.columns, '1091110,109,3,1234,測試企業,--,-123,--,--')
        self.reviewed_income('-123', '2020-11-12T12:00:00Z')
        good = self.output
        self.research()
        pointer = self.root/'runs/latest.json'
        before = pointer.read_bytes()
        self.output = self.root/'second.json'
        self.save(self.columns, '1091110,109,3,1234,測試企業,--,-124,--,--')
        self.reviewed_income('-124', '2020-11-13T12:00:00Z')
        with self.assertRaisesRegex(ValueError, 'conflicting same-time revision'):
            self.research()
        self.assertEqual(before, pointer.read_bytes())
        self.output = good
        self.assertEqual(self.research().facts['facts'][0]['value'], -123)

    def test_later_review_of_older_source_does_not_replace_a_newer_filing(self):
        self.reviewed_income('-123', '2020-11-15T08:00:00Z')
        self.research()
        self.output = self.root/'new.json'
        self.save(self.columns, self.row.replace('-123', '-124'))
        self.entry['received_at'] = '2020-11-12T02:00:00+00:00'
        self.manifest.write_text(json.dumps([self.entry]))
        self.normalize()
        facts = self.research().facts['facts']
        income = next(f for f in facts if f['source_field'] == '營業利益（損失）')
        self.assertEqual(income['value'], -124)

    def test_market_and_sector_resource_selects_its_own_fields(self):
        from local.quarterly_import import main
        for dataset, filename, fields, expected in (
            (94853, 't187ap06_O_ci.csv', self.columns.split(',')[5:], 'revenue'),
            (91995, 't187ap06_L_basi.csv', ['利息淨收益','本期稅後淨利（淨損）','基本每股盈餘（元）'], 'net_interest_income'),
            (92000, 't187ap06_L_ins.csv', ['保險服務結果','本期淨利（淨損）','基本每股盈餘'], 'insurance_service_result'),
        ):
            with self.subTest(dataset=dataset):
                columns = self.columns.split(',')[:5] + fields
                self.raw = self.root/f'{dataset}.response'
                self.save(','.join(columns), ','.join(self.row.split(',')[:5] + ['3'] * len(fields)))
                self.entry.update(id=dataset, url='https://mopsfin.twse.com.tw/opendata/' + filename,
                                  catalog=f'https://data.gov.tw/dataset/{dataset}')
                self.manifest.write_text(json.dumps([self.entry]))
                output = self.root/f'{dataset}.json'
                main(['--manifest',str(self.manifest),'--dataset',str(dataset),'--symbols','1234','--output',str(output)])
                fact = json.loads(output.read_text())['financial_metrics'][0]
                self.assertEqual(fact['metric'], expected)
                self.assertEqual(fact['unit'], 'source_reported')

    def test_rejected_input_preserves_prior_normalization_and_bundle(self):
        self.normalize()
        self.research()
        before = self.output.read_bytes()
        pointer = self.root / 'runs/latest.json'
        prior = pointer.read_bytes()
        cases = (
            ('raw', 'checksum'), ('resource', 'resource'), ('duplicate', 'duplicate'),
            ('missing', 'missing quarterly fields'), ('extra', 'unknown quarterly fields'),
            ('malformed', 'CSV'), ('absent issuer', 'no observation'), ('mixed', 'mixed quarterly'),
        )
        for case, error in cases:
            with self.subTest(case=case):
                self.save(self.columns, self.row)
                if case == 'raw':
                    self.raw.write_bytes(self.raw.read_bytes() + b' ')
                elif case == 'resource':
                    self.entry['url'] += '?unreviewed=1'
                    self.manifest.write_text(json.dumps([self.entry]))
                elif case == 'duplicate':
                    self.save(self.columns, self.row + '\n' + self.row)
                elif case == 'missing':
                    self.save(self.columns.replace('營業收入', 'x'), self.row)
                elif case == 'extra':
                    self.save(self.columns + ',本季營業收入', self.row + ',10')
                elif case == 'malformed':
                    self.save(self.columns, self.row[:-4] + '"-0.1')
                elif case == 'absent issuer':
                    self.save(self.columns, self.row.replace('1234', '4321'))
                elif case == 'mixed':
                    earlier = self.row.replace('109,3,1234', '109,2,4321')
                    self.save(self.columns, self.row + '\n' + earlier)
                with self.assertRaisesRegex(ValueError, error):
                    self.normalize()
                self.assertEqual(self.output.read_bytes(), before)
                self.assertEqual(pointer.read_bytes(), prior)

    def test_conflicting_simultaneous_filing_retains_latest_audited_bundle(self):
        self.normalize()
        bundle = self.research()
        pointer = self.root/'runs/latest.json'
        original = pointer.read_bytes()
        self.output = self.root/'conflicting.json'
        self.save(self.columns, self.row.replace('-123', '-124'))
        self.normalize()
        with self.assertRaisesRegex(ValueError, 'conflicting same-time revision'):
            self.research()
        self.assertEqual(pointer.read_bytes(), original)
        self.assertEqual(audit_bundle(self.root/'runs', bundle.report['run']).facts, bundle.facts)

    def test_version_targeted_notice_accepts_legacy_quarterly_metadata(self):
        self.normalize()
        self.research()
        self.output = self.root/'reviewed.json'
        self.reviewed_income('-123', self.entry['received_at'])
        data = json.loads(self.output.read_bytes())
        fact = next(f for f in self.research().facts['facts'] if f['metric'] == 'operating_income')
        notice_time = '2020-11-15T08:00:00Z'
        notice = dict(schema_version='source-revision-1', action='withdraw', group='financial_metrics',
                      key={k: fact[k] for k in ('stock_id', 'metric', 'period_end', 'period_type')},
                      source_id=fact['source_id'], target_snapshot_sha256=fact['input_snapshot_sha256'],
                      effective_at=notice_time, published_at=notice_time, source_reference='fixture:notice',
                      evidence='Synthetic explicit withdrawal of one quarterly metric')
        self.output = self.root/'notice.json'
        compact = {k: data['sources'][0][k] for k in ('source_id', 'provider', 'url')}
        envelope = dict(stocks=data['stocks'], sources=[compact],
                        metadata=dict(observed_at=notice_time), source_revision=notice)
        for extra in [dict(market='TPEx'), dict(resource_url='https://example.org/another.csv')]:
            with self.subTest(extra=extra):
                self.output.write_text(json.dumps(dict(envelope, sources=[dict(compact, **extra)])))
                with self.assertRaisesRegex(ValueError, 'source'):
                    self.research(enable_source_revisions=True)
        self.output.write_text(json.dumps(envelope))
        result = self.research(enable_source_revisions=True)
        self.assertNotIn('operating_income', {f['metric'] for f in result.facts['facts']})

    def test_changed_review_cannot_attach_to_new_raw_bytes_or_unknown_stock(self):
        review = dict(schema_version='quarterly-review-v1', dataset=91998, raw_sha256=self.entry['sha256'],
                      reviewed_at='2020-11-11T02:00:00Z', rows=[
                          dict(stock_id='TW:9999', period_end='2020-09-30', source_field='營業收入')])
        path = self.root/'review.json'
        path.write_text(json.dumps(review))
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            self.normalize('--review', str(path))
        self.save(self.columns, self.row.replace('-123', '-124'))
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.normalize('--review', str(path))
        self.assertFalse(self.output.exists())

    def test_ambiguous_acquisition_metadata_does_not_enter_research(self):
        body = json.dumps(self.entry)
        self.manifest.write_text('[{"url":"https://unreviewed.example/a.csv",' + body[1:] + ']')
        with self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
            self.normalize()
        self.assertFalse(self.output.exists())

    def test_explicit_missing_replaces_only_named_cells_and_replays_earlier_values(self):
        self.normalize()
        earlier = self.research()
        self.output = self.root/'missing.json'
        self.save(self.columns, '1091110,109,3,1234,測試企業,--,,N/A,-')
        self.entry['received_at'] = '2020-11-14T02:00:00+00:00'
        self.manifest.write_text(json.dumps([self.entry]))
        self.normalize()
        latest = self.research()
        self.assertEqual(latest.facts['facts'], [])
        self.assertEqual(len(latest.facts['normalized_snapshots'][-1]['metadata']['missing_values']), 4)
        self.assertEqual(self.research(known_at=earlier.facts['scope']['known_at']).facts, earlier.facts)

    def test_company_with_only_missing_values_cannot_count_as_a_financial_sample(self):
        self.save(self.columns, '1091110,109,3,1234,測試企業,--,,N/A,-')
        self.normalize()
        with self.assertRaisesRegex(ValueError, 'no numeric observation.*1234'):
            self.research()

    def test_manifest_id_and_byte_count_require_integers(self):
        for field in ('id', 'bytes'):
            with self.subTest(field=field):
                self.manifest.write_text(json.dumps([{**self.entry, field: float(self.entry[field])}]))
                with self.assertRaises(ValueError):
                    self.normalize()
                self.assertFalse(self.output.exists())

    def test_other_quarterly_contract_cannot_be_substituted_in_the_ledger(self):
        self.normalize()
        data = json.loads(self.output.read_bytes())
        data['financial_metrics'][0]['normalization_version'] = 'other'
        self.output.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'quarterly normalization version'):
            self.research()

    def test_reference_cannot_be_the_same_csv_or_contain_credentials(self):
        self.reviewed_income('-123', '2020-11-11T04:00:00Z')
        path = self.root / 'review.json'
        review = json.loads(path.read_bytes())
        for url in ('https://mopsfin.twse.com.tw./opendata/t187ap06_L_ci.csv',
                    'https://user@issuer.example/file'):
            with self.subTest(url=url):
                review['rows'][0]['reference_url'] = url
                path.write_text(json.dumps(review))
                self.output = self.root / 'other.json'
                with self.assertRaisesRegex(ValueError, 'independent issuer'):
                    self.normalize('--review', str(path))

    def test_conflicting_reviews_cannot_enter_ledger_through_earlier_cutoff(self):
        self.reviewed_income('-123', self.entry['received_at'])
        first = self.research()
        original = self.output
        self.output = self.root/'conflict.json'
        self.reviewed_income('-999', self.entry['received_at'])
        data = json.loads(self.output.read_bytes())
        data['metadata']['reviewed_at'] = data['metadata']['reviewed_at'].replace('+00:00', 'Z')
        self.output.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'conflicting same-time revision'):
            self.research(known_at=first.facts['scope']['known_at'])
        self.output = original
        self.assertEqual(self.research().facts['facts'], first.facts['facts'])

    def test_explicitly_missing_cell_can_be_corrected_from_its_current_parent(self):
        first = self.normalize()
        self.research()
        self.save(self.columns, self.row.replace('-123', '--'))
        self.entry['received_at'] = '2020-11-12T02:00:00Z'
        self.manifest.write_text(json.dumps([self.entry]))
        self.output = self.root/'missing.json'
        self.normalize()
        parent = self.research().report['registered_snapshot']['sha256']
        metric = next(r for r in first['financial_metrics'] if r['metric'] == 'operating_income')
        when = '2020-11-15T08:00:00Z'
        notice = dict(schema_version='source-revision-1', action='correct', group='financial_metrics',
                      key={k:metric[k] for k in ('stock_id', 'metric', 'period_end', 'period_type')},
                      source_id=metric['source_id'], target_snapshot_sha256=parent, effective_at=when,
                      published_at=when, source_reference='fixture:notice', evidence='Synthetic correction')
        replacement = {k:metric[k] for k in ('source_id', 'metric', 'stock_id', 'period_end', 'period_type', 'unit')}
        self.output = self.root/'notice.json'
        self.output.write_text(json.dumps(dict(stocks=first['stocks'], sources=first['sources'],
            metadata=dict(observed_at=when), source_revision=notice,
            financial_metrics=[dict(replacement, available_at=when, value=-124, raw_value='-124')])))
        correction = self.output.read_bytes()
        invalid = json.loads(correction)
        invalid['financial_metrics'][0]['issuer_review'] = {'status':'equal', 'reviewed_at':'2099-01-01T00:00:00Z'}
        self.output.write_text(json.dumps(invalid))
        with self.assertRaisesRegex(ValueError, 'quarterly'):
            self.research(enable_source_revisions=True)
        for field in ('raw_sha256', 'source_record', 'source_report_date'):
            with self.subTest(field=field):
                invalid = json.loads(correction)
                invalid['financial_metrics'][0][field] = metric[field]
                self.output.write_text(json.dumps(invalid))
                with self.assertRaisesRegex(ValueError, 'quarterly'):
                    self.research(enable_source_revisions=True)
        self.output.write_bytes(correction)
        result = self.research(enable_source_revisions=True)
        fact, = [r for r in result.facts['facts'] if r['metric']=='operating_income']
        self.assertEqual(fact['value'], -124)
        self.assertNotIn('raw_sha256', fact)
        self.assertNotIn('source_record', fact)
        self.assertEqual(fact['input_snapshot_sha256'], result.report['registered_snapshot']['sha256'])

    def test_inconsistent_review_claims_are_rejected_by_research(self):
        self.reviewed_income('-999', '2020-11-11T04:00:00Z')
        body = self.output.read_bytes()
        for part in ('alias', 'unit', 'time', 'raw', 'status'):
            with self.subTest(part=part):
                data = json.loads(body)
                row = next(r for r in data['financial_metrics'] if 'issuer_review' in r)
                if part == 'alias':
                    row.update(consolidation='consolidated', value_basis='cumulative')
                elif part == 'unit':
                    row.update(unit='TWD_thousands', statement_scope='consolidated')
                elif part == 'time':
                    del data['metadata']['reviewed_at']
                elif part == 'raw':
                    row['raw_sha256'] = '0'*64
                else:
                    row['issuer_review']['status'] = 'equal'
                self.output.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, 'quarterly'):
                    self.research()

    def test_inconsistent_period_and_missing_cells_do_not_change_visible_history(self):
        data = self.normalize()
        self.research()
        latest = self.root/'runs/latest.json'
        prior = latest.read_bytes()
        for field in ('period', 'marker', 'adapter'):
            with self.subTest(field=field):
                invalid = json.loads(json.dumps(data))
                if field == 'period':
                    invalid['financial_metrics'][0]['source_quarter'] = '1'
                elif field == 'marker':
                    invalid['metadata']['missing_values'][0]['source_field'] = '營業收入'
                else:
                    del invalid['metadata']['adapter_version']
                self.output.write_text(json.dumps(invalid))
                with self.assertRaisesRegex(ValueError, 'quarterly'):
                    self.research()
                self.assertEqual(latest.read_bytes(), prior)

    def test_empty_issuer_rows_still_require_a_consistent_report_date(self):
        for day in ('1091109', 'invalid'):
            with self.subTest(day=day):
                self.output = self.root / (day + '.json')
                self.save(self.columns, self.row + '\n' + day + ','*8)
                with self.assertRaises(ValueError):
                    self.normalize()

    def test_normalized_cell_locations_must_match_issuer_and_filing(self):
        self.normalize()
        body = self.output.read_bytes()
        for field in ('zero', 'duplicate', 'missing', 'date', 'future', 'past'):
            with self.subTest(field=field):
                data = json.loads(body)
                rows = data['financial_metrics']
                if field == 'zero':
                    rows[0]['source_record'] = 0
                elif field == 'duplicate':
                    rows[0]['source_record'] = 2
                elif field == 'missing':
                    data['metadata']['missing_values'][0]['source_record'] = 2
                elif field == 'date':
                    rows[0]['source_report_date'] = '2020-11-09'
                else:
                    for row in rows + data['documents']:
                        row['source_report_date'] = '2020-11-11' if field == 'future' else '2020-09-01'
                self.output.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, 'quarterly'):
                    self.research()
