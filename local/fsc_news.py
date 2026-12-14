"""Strict metadata projection for the reviewed FSC 6040 RSS 2.0 resource."""
import re
from email.utils import format_datetime, parsedate_to_datetime
from urllib.parse import parse_qs
from xml.etree import ElementTree

CHANNEL = {
    'title': '行政院金融監督管理委員會-新聞稿',
    'link': 'https://www.fsc.gov.tw',
    'description': '行政院金融監督管理委員會',
    'language': 'zh-TW',
    'category': '類別',
}
MAX_ITEMS = 5000
GUID = re.compile(r'https://www\.fsc\.gov\.tw/ch/home\.jsp\?id=96&amp;parentpath=0,2'
                  r'&amp;mcustomize=news_view\.jsp&amp;dataserno=[0-9]{12}&amp;toolsflag=Y&amp;dtable=News')


def fsc_news_path(path, query):
    if path not in ('/RSS/Messages', '/ch/home.jsp'):
        return False
    params = parse_qs(query.replace('&amp;', '&'))
    if path == '/RSS/Messages':
        return '201202290009' in params.get('serno', ())
    return '96' in params.get('id', ()) or 'news_view.jsp' in params.get('mcustomize', ())


class _FeedTree(ElementTree.TreeBuilder):
    """Reject unexpected XML features and cap tree growth before allocating nodes."""

    def __init__(self):
        super().__init__()
        self.depth = self.nodes = 0

    def start(self, tag, attrs):
        self.depth += 1
        self.nodes += 1
        if self.depth > 4 or self.nodes > 7 + MAX_ITEMS * 9:
            raise ValueError('RSS tree exceeds the supported limits')
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)

    def unsupported(self, *args):
        raise ValueError('unsupported RSS XML declaration')

    doctype = pi = comment = start_ns = unsupported


def _container(node, tag, attributes):
    if (node.tag != tag or node.attrib != attributes or (node.text or '').strip()
            or any((child.tail or '').strip() for child in node)):
        raise ValueError(f'invalid RSS {tag} envelope')


def _field(node, tag, **attributes):
    if node.tag != tag or node.attrib != attributes or len(node):
        raise ValueError(f'unexpected RSS {tag} field')
    return node.text or ''


def _items(body):
    xml = body.decode('utf-8-sig')
    if ('\x00' in xml
            or not xml.startswith('<?xml version="1.0" encoding="UTF-8"?>')):
        raise ValueError('unsupported RSS XML declaration or encoding')
    try:
        root = ElementTree.fromstring(xml, parser=ElementTree.XMLParser(target=_FeedTree()))
    except ElementTree.ParseError as exc:
        raise ValueError(f'invalid RSS XML at {exc.position}') from exc
    _container(root, 'rss', {'version': '2.0'})
    if len(root) != 1:
        raise ValueError('expected one RSS channel')
    channel = root[0]
    _container(channel, 'channel', {})
    if not 1 <= len(channel)-len(CHANNEL) <= MAX_ITEMS:
        raise ValueError('empty or oversized RSS feed')
    for child, (tag, expected) in zip(channel[:len(CHANNEL)], CHANNEL.items(), strict=True):
        if _field(child, tag) != expected:
            raise ValueError(f'unsupported RSS channel {tag}')
    return channel[len(CHANNEL):]


def _published(value, received):
    if len(value) != 29 or not value.endswith(' GMT'):
        raise ValueError('expected an RSS GMT date')
    try:
        instant = parsedate_to_datetime(value)
        if format_datetime(instant, usegmt=True) != value or instant > received:
            raise ValueError
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError('invalid or future RSS publication') from exc
    return instant


def _article(node, received):
    _container(node, 'item', {})
    if len(node) not in (7, 8):
        raise ValueError('unexpected RSS item fields')
    title = _field(node[0], 'title')
    published = _published(_field(node[1], 'pubDate'), received)
    link = _field(node[2], 'link')
    guid = _field(node[3], 'guid', isPermaLink='true')
    if not title.strip() or link != guid or not GUID.fullmatch(guid):
        raise ValueError('unsupported RSS title, link or GUID')
    # The reviewed CDATA contains literal "&amp;". Keep the GUID and decode the query separators once.
    link = link.replace('&amp;', '&')
    description = _field(node[4], 'description') if len(node) == 8 else ''
    categories = {}
    for child, domain in zip(node[-3:], ('theme', 'cake', 'service'), strict=True):
        codes = _field(child, 'category', domain=domain)
        if not re.fullmatch('[A-Z0-9]{3}(,[A-Z0-9]{3})*', codes):
            raise ValueError('unsupported RSS category')
        categories[domain] = codes
    return dict(external_id=guid, link=link, title=title, categories=categories,
                published_at=published.isoformat(), has_description=bool(description.strip()))


def fsc_articles(body, received):
    seen = set()
    for index, node in enumerate(_items(body), 1):
        try:
            article = _article(node, received)
            if article['external_id'] in seen:
                raise ValueError('duplicate RSS GUID')
        except ValueError as exc:
            raise ValueError(f'6040 item {index}: {exc}') from exc
        seen.add(article['external_id'])
        yield dict(article, row_number=index)
