"""Build a private preview of same-session close versus open counts. No network or Git."""
import argparse
import json
import shutil
import tempfile
from pathlib import Path

from .core import ROOT
from .market_prices import FEEDS, quote_summary
from .offline_receipt import read_receipt, verified_entry
from .portable_backup import install_new, new_target
from .safety import guarded_private_path
from .validate_release import validate_data_dir


def market_counts(captures, feed, trade_date):
    source = FEEDS[feed]
    number = source['dataset_id']
    receipt, body = read_receipt(captures / number / 'manifest.json', int(number))
    # The government catalog lists the same TPEx parameters in a different order.
    alternate = (source['resource_url'].replace('o=data&se=EW', 'se=EW&o=data'),) if feed == 'tpex' else ()
    entry = verified_entry(source, int(number), receipt, body, alternate_urls=alternate)
    return quote_summary(body, feed, entry['received_at'], trade_date)['counts']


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
    # A standalone daily refresh must not carry an older company comparison forward.
    manifest.pop('network', None)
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
