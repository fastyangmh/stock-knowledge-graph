"""Synthetic official RSS through the same private operator entry points as CSV news."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from local.bundle_audit import audit_bundle
from local.news_import import main
from local.research import run

RESOURCE = 'https://www.fsc.gov.tw/RSS/Messages?serno=201202290009&language=chinese'
RECEIVED = '2020-11-05T01:00:00Z'
PUBLISHED = 'Thu, 05 Nov 2020 00:00:00 GMT'
ARTICLE = ('https://www.fsc.gov.tw/ch/home.jsp?id=96&amp;parentpath=0,2&amp;mcustomize=news_view.jsp'
           '&amp;dataserno=202011050001&amp;toolsflag=Y&amp;dtable=News')


def item(url=ARTICLE, description='', title='甲公司合成同題', published=PUBLISHED):
    return (f'<item><title><![CDATA[{title}]]></title><pubDate>{published}</pubDate>'
            f'<link><![CDATA[{url}]]></link><guid isPermaLink="true"><![CDATA[{url}]]></guid>'
            f'{description}<category domain="theme">500,540</category><category domain="cake">48Z</category>'
            '<category domain="service">I40,I41</category></item>')


def feed(*items):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
            '<title>行政院金融監督管理委員會-新聞稿</title><link>https://www.fsc.gov.tw</link>'
            '<description>行政院金融監督管理委員會</description><language>zh-TW</language><category>類別</category>'
            + ''.join(items) + '</channel></rss>').encode()


class FscNewsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root/'normalized.json'
        self.db = self.root/'ledger.db'
        self.runs = self.root/'runs'

    def capture(self, body, *, received=RECEIVED, mime='text/xml; charset=utf-8', dataset=6040, url=RESOURCE):
        directory = self.root/str(dataset)
        directory.mkdir(exist_ok=True)
        (directory/f'{dataset}.response').write_bytes(body)
        receipt = dict(id=dataset, catalog=f'https://data.gov.tw/dataset/{dataset}', url=url,
                       started_at=received, received_at=received, status='200', mime=mime, exit=0,
                       error='', bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
        manifest = directory/'manifest.json'
        manifest.write_text(json.dumps([receipt]))
        main(['--dataset', str(dataset), '--manifest', str(manifest), '--output', str(self.out)])
        return json.loads(self.out.read_bytes())

    def test_identical_titles_keep_distinct_guids_and_only_project_metadata(self):
        html = '<description><![CDATA[<script>不收錄的文字</script>]]></description>'
        second = ARTICLE.replace('0001', '0002')
        data = self.capture(feed(item(description=html), item(second)))
        self.assertEqual(data['sources'][0]['source_id'], 'fsc_news_6040')
        self.assertEqual(data['sources'][0]['permitted_use'], 'private_metadata_index_only')
        self.assertEqual(data['metadata']['raw_row_count'], 2)
        self.assertFalse(any(data[k] for k in ('documents', 'stocks', 'financial_metrics', 'chip_metrics')))
        self.assertEqual(data['articles'], [
            dict(external_id=guid, title='甲公司合成同題', link=guid.replace('&amp;', '&'),
                 published_at='2020-11-05T00:00:00+00:00', row_number=i, has_description=i == 1,
                 categories={'theme': '500,540', 'cake': '48Z', 'service': 'I40,I41'})
            for i, guid in enumerate((ARTICLE, second), 1)])

    def test_changed_or_unsafe_xml_and_wrong_mime_preserve_the_existing_output(self):
        original = feed(item())
        self.capture(original)
        saved = self.out.read_bytes()
        invalid = [
            b'<rss>', b'<rss xmlns="urn:other"/>', b'<rss version="2.0"/>', feed(),
            original.replace(b'2.0"', b'0.9"'), original.replace(b'UTF-8', b'Big5'),
            original.replace(b'<channel>', b'<channel xml:base="https://invalid.test">'),
            original.replace(b'<rss ', b'<!DOCTYPE rss [<!ENTITY t "extra">]><rss '),
            original.replace(b'<channel>', b'<?xml-stylesheet href="file:///example"?><channel>'),
            original.replace(b'<channel>', b'<channel>surprise'),
            original.replace(b'<item>', b'<item><title>duplicated</title>'),
            original.replace(b'<item>', b'<item><newField/>'),
            original.replace(b'<item>', b'<item unexpected="1">'),
            original.replace(b'<guid ', b'<guid bad="true" '),
            original.replace(b'<item>', b'<item><description><img/></description>'),
            original.replace(b'<item>', b'<item><description/><description/>'),
            original.replace(b'</item>', b'</item>extra'),
            original.replace(b'zh-TW', b'en-US'), original.replace(b'www.fsc.gov.tw', b'other.test', 1),
            original.replace(b'domain="cake"', b'domain="theme"'),
            original.replace(b'500,540', b'javascript:fake'), original.replace(b'<item>', b'<item><category/>'),
            original.replace(b'</channel>', b'<channel/></channel>'),
            original.replace(b'<item>', b'<item>' + b'<x>'*2000 + b'</x>'*2000),
        ]
        for index, body in enumerate(invalid):
            with self.subTest(index=index):
                with self.assertRaisesRegex(ValueError, 'RSS'):
                    self.capture(body)
                self.assertEqual(self.out.read_bytes(), saved)
        for mime in ('text/csv', 'text/html', 'text/xml; charset=big5'):
            with self.subTest(mime=mime):
                with self.assertRaisesRegex(ValueError, 'MIME'):
                    self.capture(original, mime=mime)
        self.assertEqual(self.out.read_bytes(), saved)

    def test_invalid_identity_dates_or_ambiguous_items_are_rejected(self):
        different = ARTICLE.replace('0001', '0002')
        for index, body in enumerate([
            feed(item(), item()), feed(item(title='  ')),
            feed(item().replace(ARTICLE, different, 1)),
            feed(item(ARTICLE.replace('www.fsc.gov.tw', 'www.fsc.gov.tw@other.test'))),
            feed(item('javascript:example')), feed(item(ARTICLE+'#extra')),
            feed(item(ARTICLE.replace('0001', 'A001'))),
            feed(item(published='not GMT')), feed(item(published='Wed, 05 Nov 2020 00:00:00 GMT')),
            feed(item(published='Thu, 05 Nov 2020 01:00:01 GMT')),
            feed(item(published='Thu, 05 Nov 2020 00:00:00 UTC')),
            feed(item(published='Thu, 05 Nov 2020 00:00:00')),
            feed(item(published='Thu, 05 Nov 2020 00:00:00 +0000')),
            feed(item().replace('isPermaLink="true"', 'isPermaLink="false"')),
        ]):
            with self.subTest(index=index):
                self.out = self.root/f'{index}.json'
                with self.assertRaisesRegex(ValueError, 'RSS'):
                    self.capture(body)
                self.assertFalse(self.out.exists())

    def research(self, path, **kwargs):
        report = run(path, ['1000'], history_db=self.db, output_root=self.runs, **kwargs)
        return audit_bundle(self.runs, report['run'])

    def seed(self, **extra):
        stock = dict(stock_id='TW:1000', ticker='1000', market='TW', name='甲公司', **extra)
        path = self.root/'seed.json'
        path.write_text(json.dumps(dict(stocks=[stock], metadata=dict(observed_at='2020-11-01T00:00:00Z'))))
        return path

    def test_news_resource_and_links_do_not_count_as_issuer_evidence(self):
        for url in (RESOURCE, ARTICLE, ARTICLE.replace('&amp;', '&'), 'https://data.gov.tw/dataset/6040',
                    'https://www.fsc.gov.tw/ch/home.jsp?id=96&parentpath=0,2',
                    'https://www.fsc.gov.tw/ch/home.jsp?mcustomize=news_view.jsp&id=96&dataserno=202011050001'):
            with self.subTest(url=url):
                with self.assertRaisesRegex(ValueError, 'news'):
                    self.research(self.seed(source_url=url))
        path = self.seed(source_url='https://www.fsc.gov.tw/ch/home.jsp?id=300')
        self.assertNotIn('news_indexes', self.research(path).report['quality'])

    def test_same_time_feeds_are_independent_and_do_not_create_issuer_documents(self):
        initial = self.research(self.seed())
        csv = ('標題,連結,日期\n甲公司合成同題,https://www.twse.com.tw/zh/about/news/news/content.html?'
               + 'b'*32 + ',1091105\n').encode()
        resource = 'https://www.twse.com.tw/news/newsList?response=open_data'
        with self.assertRaisesRegex(ValueError, 'CSV MIME'):
            self.capture(csv, dataset=11546, url=resource)
        twse = self.capture(csv, dataset=11546, url=resource, mime='text/csv')
        previous = self.research(self.out)
        self.out = self.root/'rss.json'
        text = '<script>合成測試</script>'
        rss = self.capture(feed(item(title=text)))
        bundle = self.research(self.out, analysis='lexical')
        indexes = bundle.report['quality']['news_indexes']
        self.assertEqual([i['articles'] for i in indexes], [rss['articles'], twse['articles']])
        self.assertEqual(bundle.facts['facts'], [])
        self.assertEqual(bundle.graphs['TW:1000']['nodes'], initial.graphs['TW:1000']['nodes'])
        with sqlite3.connect(self.runs/bundle.report['run']/'graph.db') as db:
            self.assertEqual(db.execute('SELECT count(*) FROM documents').fetchone(), (0,))
        older = self.research(self.out, known_at=previous.report['known_at'])
        self.assertEqual(older.report['quality']['news_indexes'], previous.report['quality']['news_indexes'])
        self.assertFalse(older.report['registered_snapshot']['inserted'])
        pointer = (self.runs/'latest.json').read_bytes()
        self.out = self.root/'changed.json'
        self.capture(feed(item(title='修訂')))
        with self.assertRaisesRegex(ValueError, 'conflicting same-time news'):
            self.research(self.out, known_at=initial.report['known_at'])
        self.assertEqual(pointer, (self.runs/'latest.json').read_bytes())

    def test_incomplete_or_replaced_feed_cannot_supply_a_report(self):
        self.research(self.seed())
        data = self.capture(feed(item()))
        bundle = self.research(self.out)
        data['articles'][0]['title'] = 'changed'
        self.out.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'news'):
            self.research(self.out)
        folder = self.runs/bundle.report['run']
        archive, = (folder/'news').iterdir()
        archive.unlink()
        with self.assertRaisesRegex(ValueError, 'news'):
            audit_bundle(self.runs, bundle.report['run'])

    def test_rejected_capture_does_not_overwrite_a_verified_index(self):
        body = feed(item())
        self.capture(body)
        saved = self.out.read_bytes()
        directory = self.root/'6040'
        manifest = directory/'manifest.json'
        entry, = json.loads(manifest.read_bytes())
        for changes in ({'url': RESOURCE+'x'}, {'bytes': True}, {'sha256': '0'*64}, {'status': '403'}):
            with self.subTest(changes=changes):
                manifest.write_text(json.dumps([dict(entry, **changes)]))
                with self.assertRaises(ValueError):
                    main(['--dataset', '6040', '--manifest', str(manifest), '--output', str(self.out)])
        manifest.write_text(json.dumps([entry]))
        (directory/'6040.response').unlink()
        with self.assertRaisesRegex(ValueError, 'missing'):
            main(['--dataset', '6040', '--manifest', str(manifest), '--output', str(self.out)])
        self.assertEqual(self.out.read_bytes(), saved)

    def test_rss_item_limit_stops_before_projecting_any_articles(self):
        with self.assertRaisesRegex(ValueError, 'oversized RSS feed'):
            self.capture(feed(*([item()]*5001)))
        self.assertFalse(self.out.exists())

    def test_html_declaration_is_opaque_in_cdata_but_xml_doctypes_are_rejected(self):
        html = '<description><![CDATA[<!DOCTYPE html><p>正文</p>]]></description>'
        data = self.capture(feed(item(description=html)))
        self.assertTrue(data['articles'][0]['has_description'])
        self.assertNotIn('正文', json.dumps(data, ensure_ascii=False))
        for doctype in (b'<!DOCTYPE rss>', b'<!DOCTYPE rss SYSTEM "file:///invalid">',
                        b'<!DOCTYPE rss [<!ENTITY label "test">]>'):
            with self.subTest(doctype=doctype):
                body = feed(item()).replace(b'<rss ', doctype + b'<rss ')
                with self.assertRaisesRegex(ValueError, 'unsupported RSS XML declaration'):
                    self.capture(body)
