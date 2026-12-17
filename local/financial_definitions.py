"""Canonical financial definition aliases, without inferring missing values."""
from __future__ import annotations


def unverified_definition(value):
    return not isinstance(value, str) or value.strip().lower() in (
        '', 'source_reported', 'unknown', 'unspecified', 'n/a')

RATE_UNITS = ("percent", "ratio", "percentage_points")


def invalid_monthly_unit(metric, unit):
    if metric == "monthly_revenue":
        return unit in RATE_UNITS
    return metric in ("monthly_revenue_yoy_pct", "monthly_revenue_mom_pct") and unit != "percent"


def financial_definition(row):
    result = dict(row)
    for first, alias in (('statement_scope', 'consolidation'), ('report_basis', 'value_basis')):
        a, b = row.get(first), row.get(alias)
        if a is not None and b is not None and a != b:
            raise ValueError('conflicting financial definition: '+first+'/'+alias)
        result[first] = result[alias] = a if a is not None else b
    return result


COMPANY_SOURCE_BY_MARKET = {'twse': 'twse_companies', 'tpex': 'tpex_companies'}
COMPANY_SOURCES = tuple(COMPANY_SOURCE_BY_MARKET.values())
MONTHLY_SOURCES = ('twse_monthly_revenue', 'tpex_monthly_revenue')
MONTHLY_VERSION = 'official-monthly-twd-v1'


def source_definitions(payload):
    """Read per-source contracts from immutable single-adapter v1 inputs.

    Both official markets use the same reviewed monthly unit policy. Other
    datasets may coexist, but an existing source cannot switch definitions.
    """
    metadata = payload['metadata']
    version = metadata.get('normalization_version')
    adapter = metadata.get('adapter_version')
    definitions = {}
    for source in payload.get('sources', []):
        sid = source['source_id']
        definitions[('normalization', sid)] = version
        # Notices name an immutable target. Legacy notices carry its unit
        # policy but are not produced by the target's source adapter.
        if 'source_revision' not in payload:
            definitions[('adapter', sid)] = adapter
        if sid in MONTHLY_SOURCES:
            definitions[('family', 'official_monthly_revenue')] = version
    return definitions
