"""Build a private preview of same-session close versus open counts. No network or Git."""
import argparse
import json
import re
import shutil
import tempfile
from decimal import Decimal
from pathlib import Path

from .core import ROOT
from .market_prices import FEEDS, FIELDS, normalize
from .offline_receipt import csv_records, read_receipt, verified_entry
from .portable_backup import install_new, new_target
from .safety import guarded_private_path
from .validate_release import validate_data_dir


QUOTE_FIELDS = ('open', 'high', 'low', 'close', 'volume_shares', 'turnover_raw', 'trades')


def market_counts(captures, feed, trade_date):
    source = FEEDS[feed]
    number = source['dataset_id']
    receipt, body = read_receipt(captures / number / 'manifest.json', int(number))
    # The government catalog lists the same TPEx parameters in a different order.
    alternate = (source['resource_url'].replace('o=data&se=EW', 'se=EW&o=data'),) if feed == 'tpex' else ()
    entry = verified_entry(source, int(number), receipt, body, alternate_urls=alternate)
    rows = csv_records(body, number)
    headers = [name.strip() for name in next(rows, [])]
    columns = source['columns']
    positions = {key: headers.index(name) for key, name in zip(FIELDS, columns)}
    symbols = []
    counts = dict(higher=0, equal=0, lower=0, missing=0)
    for row in rows:
        if not row:
            continue
        if len(row) != len(headers):
            raise ValueError('incomplete market row')
        fields = {key: row[i].strip() for key, i in positions.items()}
        symbol = fields['symbol']
        if not re.fullmatch('[0-9]{4}', symbol):
            continue
        # Leave blank TWSE totals out of price ingestion. They are not zero trades.
        if feed == 'twse' and not any(fields[key] for key in QUOTE_FIELDS):
            counts['missing'] += 1
        else:
            symbols.append(symbol)
    # normalize checks duplicate symbols and dates on ALL rows, including omitted ones.
    prices = normalize(body, feed, symbols, trade_date, entry['received_at'])
    for record in prices['records']:
        if record['open'] is None or record['close'] is None:
            counts['missing'] += 1
            continue
        opening, closing = Decimal(record['open']), Decimal(record['close'])
        if not opening or not closing:
            raise ValueError('expected positive opening and closing prices')
        if closing > opening:
            counts['higher'] += 1
        elif closing < opening:
            counts['lower'] += 1
        else:
            counts['equal'] += 1
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--captures', type=Path, required=True)
    parser.add_argument('--trade-date', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    captures = guarded_private_path(args.captures)
    output = new_target(args.output, [captures])
    analysis = {'trade_date': args.trade_date}
    for feed in ('twse', 'tpex'):
        analysis[feed] = market_counts(captures, feed, args.trade_date)

    public = ROOT / 'data'
    validate_data_dir(public)
    manifest = json.loads((public / 'manifest.json').read_bytes())
    manifest['daily_analysis'] = analysis
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / 'preview'
        stage.mkdir(mode=0o700)
        for stock in manifest['stocks']:
            relative = stock['path'].removeprefix('data/')
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(public / relative, target)
        (stage / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n',
                                             encoding='utf-8')
        validate_data_dir(stage)
        install_new(stage, output)


if __name__ == '__main__':
    main()
