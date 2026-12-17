"""One definition for each supported quarterly dataset and its period semantics."""
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from . import quarterly_balance, quarterly_income


@dataclass(frozen=True)
class QuarterlySource:
    market: str
    sector: str
    statement: str
    fields: dict[str, tuple[str, str]]
    additional_fields: tuple[str, ...]

    def identity(self, sid):
        registered = registered_dataset(sid)
        return dict(source_id=sid, market=self.market, sector=self.sector, statement=self.statement,
                    url=registered['dataset_url'], resource_url=registered['resource_url'],
                    provider=registered['provider'], license_url=registered['license_url'],
                    attribution=registered['attribution'], license_type='OGDL-1.0')

    def validate_identity(self, source, *, allow_omitted=False):
        for key, expected in self.identity(source['source_id']).items():
            if allow_omitted and key not in source:
                continue
            if source.get(key) != expected:
                raise ValueError('quarterly source differs from dataset')

    def unreviewed_fields(self, observed):
        return dict(unit='source_reported', currency=None, statement_scope=None,
                    report_basis=self.unreviewed_report_basis,
                    available_at=observed.isoformat())

    @property
    def allows_compact_notice(self):
        return self.statement == 'income'

    @property
    def review_bases(self):
        return {'balance': ('point_in_time',), 'income': ('cumulative', 'single_period')}[self.statement]

    @property
    def unreviewed_report_basis(self):
        return self.review_bases[0] if len(self.review_bases) == 1 else None


SOURCES = {
    dataset: QuarterlySource(market, sector, statement, fields, module.ADDITIONAL_FIELDS[sector])
    for module in (quarterly_income, quarterly_balance)
    for dataset, (market, sector, statement, fields) in module.SOURCES.items()
}
MOPS = {f'mops_{dataset}': source for dataset, source in SOURCES.items()}


@cache
def registered_dataset(sid):
    return read_dataset(sid)


def read_dataset(sid):
    # v1 uses one reviewed catalog and resource per dataset. Keep old URLs
    # versioned if a future resource moves.
    from .research_history import strict_json_value

    registry = strict_json_value(Path(__file__).with_name('official_datasets.json').read_bytes())
    entry, = [row for row in registry if row['dataset_id'] == sid]
    return entry
