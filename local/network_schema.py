"""Closed public projection for the two-market company explorer."""
import calendar
from html.entities import html5
import math
import unicodedata
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from .dates import iso_date

REVISION = 'e8f8c211226b894fcb81acc59f3b34ba3efd5f42'
INCOME = {'twse': (91998, 91995, 92000, 91996, 91999, 92001), 'tpex': (94853, 94852)}


TOPICS = {
    '法說會': ('法人說明會', '法說會', '投資人說明會', '投資人會議', '投資論壇', '法人座談會'),
    '背書保證': ('背書保證',), '資金貸與': ('資金貸與', '資金貸予'),
    '買回股份': ('庫藏股', '買回股份', '買回本公司股份'),
    '增資': ('增資',), '減資': ('減資',), '股利': ('股利', '股息'),
    '公司債': ('公司債',), '資安事件': ('資安事件', '資通安全事件', '駭客攻擊'),
    '設備取得': ('取得機器', '取得營業用機器', '取得設備', '取得供營業用機器設備', '取得供營業用之機器設備'),
    '使用權資產': ('使用權資產',), '公開收購': ('公開收購',),
    '股份交換': ('股份交換',), '注意交易': ('注意交易資訊',), '澄清報導': ('澄清',), '股份轉換': ('股份轉換',),
}


ROC_DATE = r'[0-9０-９]{2,3}年[0-9０-９]{1,2}月[0-9０-９]{1,2}日'
COMPANY_RENAME = re.compile(
    r'公告本公司名稱由「([^「」]+股份有限公司)」更名為「([^「」]+股份有限公司)」'
    rf'(?:[，,]公告期間[：:]{ROC_DATE}至{ROC_DATE})?。?'
)


def topics(title):
    compact = re.sub(r'\s+', '', title)
    rename = COMPANY_RENAME.fullmatch(compact)
    if rename:
        return {'公司更名'} if rename[1] != rename[2] else set()
    # A citation to the joint regulations does not identify which action occurred.
    compact = compact.replace('資金貸與及背書保證處理準則', '')
    # Split 新增 only before known phrases to preserve 更新增資認股基準日.
    compact = re.sub(r'新增(?=資金貸[與予]|資本支出)', '新增 ', compact)
    return {label for label, words in TOPICS.items() if any(word in compact for word in words)}


def require(condition):
    if not condition:
        raise ValueError('invalid public network')


def text(value, limit):
    return (isinstance(value, str) and 0 < len(value.strip()) <= limit and len(value) <= limit
            and not re.search(r'[\x00-\x1f<>@]|https?://|09[0-9]{8}', value, re.I))


def public_title(title):
    clean = ' '.join(title.split())
    if any(unicodedata.category(c) == "Co" or c == "\ufffd" for c in clean):
        return None
    if re.search(r'&#(?:[0-9]|[xX][0-9a-fA-F])', clean):
        return None
    if any(name in html5 for name in re.findall(r'&([a-zA-Z][a-zA-Z0-9]+;)', clean)):
        return None
    normalized = unicodedata.normalize('NFKC', clean)
    normalized = ''.join('-' if unicodedata.category(c) == 'Pd' or c == '−' else c for c in normalized)
    if re.search(r'(?:0|\+886)[\s().-]*[2-9](?:[\s().-]*[0-9]){7,8}', normalized):
        return None
    if text(normalized, 160) and text(clean, 160) and not re.search(
            r'先生|女士|小姐|君|姓名|新任|辭任|辭職|代表人|離職|異動|董事長|訴訟|人事|經理|發言人|電話|聯絡|董事(?!會)'
            r'|執行長|退休|解任|任命|晉升|委員|會計師|刑事|訴訟|告訴|指控|涉案|逝世|補選|改派', clean):
        return clean


def numeric(value):
    return type(value) in (int, float) and abs(value) < 10**15 and math.isfinite(value)


def validate_network(net):
    require(isinstance(net, dict) and net.keys() == {
        'as_of', 'quarter', 'month', 'days', 'model', 'companies', 'documents'})
    days, companies, docs = net['days'], net['companies'], net['documents']
    require(isinstance(companies, dict) and companies and isinstance(docs, list))
    require(net['model'] == REVISION and isinstance(days, list) and len(days) >= 5)
    today = datetime.now(ZoneInfo('Asia/Taipei')).date()
    require(iso_date(net['as_of']) <= today)
    require(all(iso_date(day) <= iso_date(net['as_of']) for day in days) and days == sorted(set(days)))
    for key in ('quarter', 'month'):
        period = iso_date(net[key])
        require(period <= iso_date(net['as_of']) and period.day == calendar.monthrange(period.year, period.month)[1])
        require(key != 'quarter' or period.month % 3 == 0)
    identities, locations = set(), set()
    fields = {'code', 'at', 'title', 'row'}
    if docs and isinstance(docs[0], dict) and 'captured_on' in docs[0]:
        fields.add('captured_on')
    for doc in docs:
        require(isinstance(doc, dict) and doc.keys() == fields)
        captured = iso_date(doc.get('captured_on', net['as_of']))
        require(text(doc['title'], 160) and public_title(doc['title']) == doc['title']
                and type(doc['row']) is int and doc['row'] >= 2)
        require(isinstance(doc['code'], str) and doc['code'] in companies)
        require(isinstance(doc['at'], str) and re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+08:00', doc['at'])
                and datetime.fromisoformat(doc['at']).date() <= captured <= iso_date(net['as_of']))
        identity = doc['code'], doc['at']
        require(identity not in identities and datetime.fromisoformat(doc['at']) <= datetime.now(ZoneInfo('Asia/Taipei')))
        identities.add(identity)
    for code, company in companies.items():
        require(isinstance(code, str) and re.fullmatch('[0-9]{4}', code) and isinstance(company, dict))
        require(company.keys() == {'name', 'market', 'sector', 'eps', 'source', 'yoy', 'price', 'industry', 'semantic'})
        require(text(company['name'], 100) and text(company['sector'], 40))
        require(company['market'] in ('twse', 'tpex'))
        require(company['source'] is None and company['eps'] is None or
                type(company['source']) is int and company['source'] in INCOME[company['market']])
        require(all(v is None or numeric(v) for v in (company['eps'], company['yoy'])))
    for doc in docs:
        location = companies[doc['code']]['market'], doc.get('captured_on', net['as_of']), doc['row']
        require(location not in locations)
        locations.add(location)
    by_sector = {}
    for code in sorted(companies):
        by_sector.setdefault(companies[code]['sector'], []).append(code)
    for code, company in companies.items():
        for kind in ('industry', 'price', 'semantic'):
            rows = company[kind]
            require(isinstance(rows, list) and len(rows) <= 3)
            if kind == 'industry':
                require(rows == [peer for peer in by_sector[company['sector']] if peer != code][:3])
            seen = {code}
            previous = 1
            for row in rows:
                if kind != 'industry':
                    require(isinstance(row, list) and len(row) == (5 if kind == 'semantic' else 2))
                    require(numeric(row[1]) and -1 <= row[1] <= previous)
                    previous = row[1]
                peer = row if kind == 'industry' else row[0]
                require(isinstance(peer, str) and peer in companies and peer not in seen)
                seen.add(peer)
                if kind == 'semantic':
                    require(row[1] >= .75)
                    for index, issuer in zip(row[2:4], [code, peer]):
                        require(type(index) is int and 0 <= index < len(docs) and docs[index]['code'] == issuer)
                    require(all(row[4] in topics(docs[index]['title']) for index in row[2:4]))
                else:
                    require(company['sector'] == companies[peer]['sector'])
