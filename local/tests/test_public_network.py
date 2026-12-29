from local.public_network import rank_companies


def test_peer_comparison_keeps_industry_separate_and_excludes_constant_or_incomplete_series():
    groups = {'1001': '電子', '1002': '電子', '1003': '銀行', '1004': '電子', '1005': '電子'}
    moves = {'1001': [1, 2, 3, 4, 5], '1002': [4, 3, 2, 1, 0], '1003': [1, 2, 3, 4, 5],
             '1004': [1] * 5, '1005': [1, 2, 3, 4]}
    result = rank_companies(groups, moves, [], [])
    assert result['1001'] == {'industry': ['1002', '1004', '1005'],
                              'price': [['1002', -1]], 'semantic': []}


def test_best_cross_company_title_pair_with_directional_evidence_and_threshold():
    groups = {'1001': '電子', '1002': '銀行', '1003': '電子'}
    docs = [{'code': code, 'title': '法人說明會'} for code in ['1001', '1001', '1002', '1003']]
    result = rank_companies(groups, {}, docs, [[1, 0], [3, 4], [0, 1], [-1, 0]])
    assert result['1001']['semantic'] == [['1002', .8, 1, 2, '法說會']]
    assert result['1002']['semantic'] == [['1001', .8, 2, 1, '法說會']]
    assert not result['1003']['semantic']


def test_release_rejects_private_fields_or_misdirected_evidence(tmp_path):
    import json
    import pytest
    from local.validate_release import validate_data_dir
    from local.core import ROOT
    import shutil

    folder = tmp_path / 'data'
    shutil.copytree(ROOT / 'data', folder)
    path = folder / 'manifest.json'
    value = json.loads(path.read_bytes())
    value['network'] = {'raw': 'private receipt'}
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match='network'):
        validate_data_dir(folder)


def test_export_uses_announcement_titles_only_and_aligns_observations():
    import pytest
    from local.public_network import build_network
    from local.network_schema import validate_network

    days = [f'2026-01-0{i}' for i in range(1, 6)]
    companies = {code: dict(name='甲', market='twse', sector='電子', eps=None, source=None, yoy=0)
                 for code in ['1001', '1002']}
    docs = [dict(code=code, title='法說會', row=i, at='2026-01-02T12:00:00+08:00')
            for i, code in enumerate(companies, 2)]
    def encode(titles):
        assert titles == ['法說會', '法說會']
        return [[1, 0], [1, 0]]

    samples = {day: {'1001': i, '1002': 1-i} for i, day in enumerate(days)}
    del samples[days[2]]['1002']
    value = build_network(companies, docs, samples, '2026-01-05', '2025-09-30', '2025-11-30', encode)
    assert value['companies']['1001']['price'] == []
    assert value['companies']['1001']['semantic'] == [['1002', 1, 0, 1, '法說會']]
    validate_network(value)
    earlier = dict(docs[0], captured_on='2026-01-02')
    later = dict(docs[1], captured_on='2026-01-03', row=earlier['row'])
    validate_network({**value, 'documents': [earlier, later]})
    for invalid in [docs[1], dict(later, captured_on='2026-01-02'), dict(later, captured_on='2026-01-06'),
                    dict(later, captured_on='2026-01-01')]:
        with pytest.raises(ValueError):
            validate_network({**value, 'documents': [earlier, invalid]})
    for key, date in [('month', '2025-11-03'), ('quarter', '2025-10-31')]:
        with pytest.raises(ValueError, match='network'):
            validate_network({**value, key: date})
    third = {**value['companies']['1002'], 'industry': ['1002', '1001'], 'semantic': []}
    with pytest.raises(ValueError, match='network'):
        validate_network({**value, 'companies': {**value['companies'], '1003': third}})
    with pytest.raises(ValueError, match='network'):
        validate_network({**value, 'companies': {**value['companies'], '1003': {**third, 'industry': []}}})
    for extra in [dict(docs[0], row=4), dict(docs[1], row=2, at='2026-01-02T14:00:00+08:00')]:
        with pytest.raises(ValueError, match='network'):
            validate_network({**value, 'documents': docs + [extra]})
    docs[0]['title'] = '法說會及董事長異動'
    with pytest.raises(ValueError, match='network'):
        validate_network(value)
    docs[0]['title'] = '法說會'
    value['companies']['1001']['semantic'][0][3] = 0
    with pytest.raises(ValueError, match='network'):
        validate_network(value)


def test_public_announcement_omits_personnel_and_contact_information():
    from local.network_schema import public_title

    assert public_title(' 受邀參加\n法人說明會 ') == '受邀參加 法人說明會'
    for title in ('董事長異動', '董事解任', '副總經理退休', '本公司提出刑事告訴', '新任經理人', '請洽 0912345678', '洽 0912-345-678', '洽 0912–345–678', '洽 (02) 2345-6789', 'http://example.org'):
        assert public_title(title) is None


def test_network_export_refuses_unverified_history(tmp_path):
    import pytest
    from local.network_export import read_prices

    with pytest.raises(ValueError, match='missing'):
        from datetime import date
        read_prices({'twse': tmp_path, 'tpex': tmp_path}, date(2020, 1, 2))


def test_boilerplate_similarity_needs_a_shared_event_topic():
    groups = {'1001': '甲', '1002': '乙', '1003': '乙'}
    docs = [dict(code=code, title=title) for code, title in zip(groups, (
        '公告本公司董事會通過現金增資', '公告本公司董事會通過現金減資', '增資認股基準日'))]
    result = rank_companies(groups, {}, docs, [[1, 0]] * 3)
    assert result['1001']['semantic'] == [['1003', 1, 0, 2, '增資']]
    assert result['1002']['semantic'] == []


def test_new_loans_do_not_match_capital_increases():
    groups = dict.fromkeys(['1001', '1002', '1003', '1004'], '甲')
    docs = [dict(code=code, title=title) for code, title in zip(groups, (
        '公告新增資金貸與', '新增 資金貸予子公司', '現金增資', '新增資本支出預算'))]
    result = rank_companies(groups, {}, docs, [[1, 0]] * 4)
    assert result['1001']['semantic'] == [['1002', 1, 0, 1, '資金貸與']]
    assert result['1002']['semantic'] == [['1001', 1, 1, 0, '資金貸與']]
    assert not result['1003']['semantic']
    assert not result['1004']['semantic']


def test_loan_title_can_also_update_a_capital_increase():
    groups = {'1001': '甲', '1002': '乙'}
    docs = [dict(code='1001', title='公告新增資金貸與及更新增資認股基準日'),
            dict(code='1002', title='現金增資')]
    result = rank_companies(groups, {}, docs, [[1, 0]] * 2)
    assert result['1001']['semantic'] == [['1002', 1, 0, 1, '增資']]


def test_capital_increase_word_boundaries():
    from local.network_schema import topics
    assert topics('新增資金貸與及現金增資') == {'資金貸與', '增資'}
    assert topics('董事會決議重新增資') == {'增資'}


def test_citation_does_not_conflate_loans_and_guarantees():
    from local.network_schema import topics
    citation = '依公開發行公司資金貸與及背書保證處理準則'
    assert topics('資金貸與達' + citation + '第22條') == {'資金貸與'}
    assert topics(citation + '第25條公告新增背書保證') == {'背書保證'}
    assert not topics(citation + '第二十二條')
    assert topics('公司股份交換合作案') == {'股份交換'}


def test_fractional_constants_excluded_and_rank_before_rounding():
    groups = dict.fromkeys(['1001', '1002', '1003', '1004', '1005'], '電子')
    changes = {'1001': [1, 2, 3, 4, 5, 6], '1002': [1, 2, 3, 4, 5, 5.999],
               '1003': [1, 2, 3, 4, 5, 6], '1004': [.05] * 6, '1005': [.05] * 6}
    result = rank_companies(groups, changes, [], [])
    assert not result['1004']['price']
    assert result['1001']['price'] == [['1003', 1], ['1002', 1]]


def test_public_title_rejects_character_references_but_keeps_plain_ampersands():
    from local.network_schema import public_title

    assert public_title('代子公司 A&B 公告取得設備') == '代子公司 A&B 公告取得設備'
    for title in ('背書保證&#12198;額', '法說會&#x91d1;', '法說會&#50', '法說會&amp;簡報'):
        assert public_title(title) is None


def test_unreadable_titles_are_rejected_even_in_a_prebuilt_network():
    import pytest
    from local.network_schema import REVISION, validate_network

    company = dict(name='甲', market='twse', sector='電子', eps=None, source=None, yoy=None,
                   price=[], industry=[], semantic=[])
    doc = dict(code='1001', title='公告參加法人說明會', row=2, at='2026-01-02T12:00:00+08:00')
    network = dict(model=REVISION, as_of='2026-01-05', quarter='2025-09-30', month='2025-11-30',
                   days=[f'2026-01-0{i}' for i in range(1, 6)], companies={'1001': company}, documents=[doc])
    validate_network(network)
    for token in ('\ue051', '\U000f0001', '\ufffd', '&#12198;'):
        doc['title'] = f'公告參加{token}法人說明會'
        with pytest.raises(ValueError, match='network'):
            validate_network(network)


def test_public_name_prefers_current_issuer_over_older_names():
    from local.network_export import public_short_name

    assert public_short_name('現名', '舊名', '甲股份有限公司', '舊名') == '現名'


def test_agreeing_short_names_replace_only_a_missing_issuer_name():
    from local.network_export import public_short_name

    for issuer in (None, '', '-', '--', 'N/A', 'n/a'):
        assert public_short_name(issuer, '甲', '甲股份有限公司', '甲') == '甲'


def test_full_or_unconfirmed_names_stay_pending():
    from local.network_export import public_short_name

    for statement, quote in [('甲', '乙'), ('甲', None), (None, '甲'), ('', ''), ('N/A', 'N/A'),
                             ('--', '--'), ('甲企業', '甲企業'), ('乙股份有限公司', '乙股份有限公司')]:
        assert public_short_name('', statement, '甲企業', quote) == '簡稱待確認'


def test_operating_equipment_acquisition_matches_only_the_same_action():
    groups = dict.fromkeys(['1001', '1002', '1003', '1004', '1005', '1006'], '甲')
    docs = [dict(code=code, title=title) for code, title in zip(groups, (
        '取得機器設備', '取得供營業用機器設備', '取得供營業用之 機器設備',
        '處分供營業用機器設備', '訂購機器設備', '取得供營業用之土地'))]
    result = rank_companies(groups, {}, docs, [[1, 0], [1, 0], [4, 3], [1, 0], [1, 0], [1, 0]])
    assert result['1001']['semantic'] == [
        ['1002', 1, 0, 1, '設備取得'], ['1003', .8, 0, 2, '設備取得']]
    assert result['1003']['semantic'][0] == ['1001', .8, 2, 0, '設備取得']
    for code in ('1004', '1005', '1006'):
        assert not result[code]['semantic']


def test_own_company_name_changes_keep_evidence_and_threshold():
    groups = {'1001': '甲', '1002': '乙', '1003': '丙', '1004': '丁'}
    docs = [dict(code=code, title=title) for code, title in zip(groups, (
        '公告本公司名稱由「甲股份有限公司」更名為 「乙股份有限公司」，公告期間： 110年1月2日至110年4月1日',
        '公告本公司名稱由「丙股份有限公司」更名為「丁投資 股份有限公司」',
        '公告本公司名稱由「戊股份有限公司」更名為「己股份有限公司」。',
        '公告本公司每股面額由十元變更為一元，公告期間：110年1月2日至110年4月1日'))]
    result = rank_companies(groups, {}, docs, [[1, 0], [4, 3], [0, 1], [1, 0]])
    assert result['1001']['semantic'] == [['1002', .8, 0, 1, '公司更名']]
    assert result['1002']['semantic'] == [['1001', .8, 1, 0, '公司更名']]
    assert result['1003']['semantic'] == result['1004']['semantic'] == []


def test_company_rename_excludes_proposals_retractions_and_other_entities():
    from local.network_schema import topics
    title = '公告本公司名稱由「甲股份有限公司」更名為「乙股份有限公司」'
    assert topics(title) == {'公司更名'}
    for other in ('代子公司' + title, '撤銷' + title, title + '之提案', title + '，公告期間：已取消',
                  title.replace('更名為', '預計更名為'), title.replace('名稱', '簡稱'),
                  title.replace('本公司', '子公司'), title.replace('甲', '乙')):
        assert '公司更名' not in topics(other)


def test_rename_ranking_includes_full_width_dates_and_exact_cutoff():
    groups = dict.fromkeys(('1001', '1002', '1003', '1004'), '甲')
    docs = [dict(code=code, title=f'公告本公司名稱由「{name}股份有限公司」更名為「新{name}股份有限公司」')
            for code, name in zip(groups, '甲乙丙丁')]
    docs[1]['title'] += '，公告期間：１１０年１月２日至１１０年４月１日'
    vectors = [[1] + [0]*7, [3] + [1]*7, [4, 3] + [0]*6, [2, 2] + [0]*6]
    ranked = rank_companies(groups, {}, docs, vectors)
    assert ranked['1001']['semantic'] == [
        ['1003', .8, 0, 2, '公司更名'], ['1002', .75, 0, 1, '公司更名']]
