"""Explicit, snapshot-bound market unit attestations; never infer or convert units."""
from __future__ import annotations
import copy
import posixpath
import re
from urllib.parse import unquote, urlsplit
from .dates import iso_date, timestamp

VERSION = 'market-units-2.0'
DEFINITION_KEYS = ('price_unit', 'price_currency', 'volume_unit', 'turnover_unit',
                   'turnover_currency', 'trades_unit', 'price_basis', 'trading_scope',
                   'normalization_version')
VALUE_KEYS = ('open', 'high', 'low', 'close', 'volume_shares', 'turnover_raw', 'trades')
UNKNOWN = (None, '', 'unknown', 'source_reported', 'unspecified')


# ISO 4217 maintenance agency (SIX), lists one and three. Preserve historic codes.
CURRENCIES = frozenset("""
ADP AED AFA AFN ALK ALL AMD ANG AOA AOK AON AOR ARA ARP ARS ARY ATS AUD AWG AYM AZM AZN BAD BAM
BBD BDT BEC BEF BEL BGJ BGK BGL BGN BHD BIF BMD BND BOB BOP BOV BRB BRC BRE BRL BRN BRR BSD BTN
BUK BWP BYB BYN BYR BZD CAD CDF CHC CHE CHF CHW CLF CLP CNY COP COU CRC CSD CSJ CSK CUC CUP CVE
CYP CZK DDM DEM DJF DKK DOP DZD ECS ECV EEK EGP ERN ESA ESB ESP ETB EUR FIM FJD FKP FRF GBP GEK
GEL GHC GHP GHS GIP GMD GNE GNF GNS GQE GRD GTQ GWE GWP GYD HKD HNL HRD HRK HTG HUF IDR IEP ILP
ILR ILS INR IQD IRR ISJ ISK ITL JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAJ LAK LBP LKR
LRD LSL LSM LTL LTT LUC LUF LUL LVL LVR LYD MAD MDL MGA MGF MKD MLF MMK MNT MOP MRO MRU MTL MTP
MUR MVQ MVR MWK MXN MXP MXV MYR MZE MZM MZN NAD NGN NIC NIO NLG NOK NPR NZD OMR PAB PEH PEI PEN
PES PGK PHP PKR PLN PLZ PTE PYG QAR RHD ROK ROL RON RSD RUB RUR RWF SAR SBD SCR SDD SDG SDP SEK
SGD SHP SIT SKK SLE SLL SOS SRD SRG SSP STD STN SUR SVC SYP SZL THB TJR TJS TMM TMT TND TOP TPE
TRL TRY TTD TWD TZS UAH UAK UGS UGW UGX USD USN USS UYI UYN UYP UYU UYW UZS VEB VED VEF VES VNC
VND VUV WST XAD XAF XAG XAU XBA XBB XBC XBD XCD XCG XDR XEU XFO XFU XOF XPD XPF XPT XRE XSU XUA
YDD YER YUD YUM YUN ZAL ZAR ZMK ZMW ZRN ZRZ ZWC ZWD ZWG ZWL ZWN ZWR
""".split())
TRADING_SCOPES = frozenset(("regular_only", "regular_oddlot_afterhours", "regular_oddlot_afterhours_block"))


def source_endpoint(value):
    """Match the underlying HTTPS resource across formatting and query variants."""
    if not isinstance(value, str) or not value or len(value) > 4096:
        raise ValueError("invalid market evidence URL")
    url = urlsplit(value)
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        raise ValueError("market evidence requires HTTPS URL")
    return url.hostname.lower().rstrip("."), url.port or 443, posixpath.normpath(unquote(url.path or "/")).rstrip("/")


def evidence_time(item):
    if not isinstance(item, dict):
        raise ValueError("invalid market evidence")
    source_endpoint(item.get("url"))
    if not isinstance(item.get("sha256"), str) or not re.fullmatch("[0-9a-f]{64}", item["sha256"]):
        raise ValueError("invalid market evidence hash")
    return timestamp(item.get("retrieved_at"))


def field_scopes(record):
    overrides = record.get("field_scopes", {})
    if not isinstance(overrides, dict) or not overrides.keys() <= set(VALUE_KEYS):
        raise ValueError("invalid market field scopes")
    for scope in overrides.values():
        if not isinstance(scope, str) or scope not in TRADING_SCOPES:
            raise ValueError("invalid market field trading scope")
    return overrides


def review_definition(review, source_id, raw_sha256, *, symbol, trade_date, observed_at):
    """Validate a review's binding and scope without requiring the underlying quote values."""
    if not isinstance(review, dict) or review.get('schema_version') != 'market-unit-review-1.0':
        raise ValueError('unsupported market unit review')
    if (review.get('source_id') != source_id or review.get('raw_sha256') != raw_sha256
            or review.get('trade_date') != trade_date):
        raise ValueError('market unit review does not match raw source/date')
    symbols = review.get('symbols')
    if (not isinstance(symbols, list) or not symbols or len(symbols) > 10000
            or any(not isinstance(s, str) or not re.fullmatch('[0-9]{4}', s) for s in symbols)
            or len(set(symbols)) != len(symbols) or symbol not in symbols):
        raise ValueError('market unit review does not cover this symbol')
    iso_date(review['trade_date'])
    if not isinstance(raw_sha256, str) or not re.fullmatch('[0-9a-f]{64}', raw_sha256):
        raise ValueError('invalid market unit review raw hash')
    expected = {'price_unit': 'currency_per_share', 'volume_unit': 'share',
                'turnover_unit': 'currency', 'trades_unit': 'trade', 'price_basis': 'source_unadjusted'}
    if any(review.get(key) != value for key, value in expected.items()):
        raise ValueError('market unit review must preserve source scale, shares and unadjusted prices')
    for key in ('price_currency', 'turnover_currency'):
        if not isinstance(review.get(key), str) or review[key] not in CURRENCIES:
            raise ValueError('market unit review needs explicit currency')
    if review['price_currency'] != review['turnover_currency']:
        raise ValueError('market review cannot convert currency')
    if not isinstance(review.get('trading_scope'), str) or review['trading_scope'] not in TRADING_SCOPES:
        raise ValueError('market unit review needs explicit trading scope')
    evidence = review.get('evidence')
    if not isinstance(evidence, list) or not 1 <= len(evidence) <= 20:
        raise ValueError('market unit review requires bounded evidence')
    cutoff = timestamp(observed_at)
    scopes = field_scopes(review)
    for item in evidence:
        if evidence_time(item) > cutoff:
            raise ValueError("market unit evidence was obtained after the observation")
        if not isinstance(item.get('locator'), str) or not 1 <= len(item['locator']) <= 2000:
            raise ValueError('market unit evidence needs locator')
    return {**{key: review[key] for key in DEFINITION_KEYS if key != 'normalization_version'},
            'normalization_version': VERSION, **({'field_scopes': dict(scopes)} if scopes else {})}


def apply_review(record, review, source_id, raw_sha256, *, observed_at):
    """Return a new record. Evidence is a reviewer's assertion, not authentication."""
    definition = review_definition(review, source_id, raw_sha256, symbol=record['symbol'],
                                   trade_date=record['trade_date'], observed_at=observed_at)
    return {**record, **definition, 'raw_values': {key: record[key] for key in VALUE_KEYS},
            'unit_review': copy.deepcopy(review)}


def reviewed_record(legacy, saved, source_id, raw_sha256, *, observed_at):
    """Rebuild a saved record's exact declared version, including old snapshots."""
    version = saved.get('normalization_version')
    if version is None:
        extras = set(DEFINITION_KEYS) - {"price_unit", "price_basis", "turnover_unit", "normalization_version"}
        if any(key in saved for key in (*extras, "raw_values", "unit_review", "field_scopes")):
            raise ValueError("unversioned market unit definition")
        return legacy
    if version != VERSION:
        raise ValueError('unsupported market normalization version')
    return apply_review(legacy, saved.get('unit_review'), source_id, raw_sha256, observed_at=observed_at)
