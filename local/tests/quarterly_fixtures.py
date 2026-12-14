"""Frozen official headers with synthetic data rows for quarterly adapter tests."""
import json
from pathlib import Path

from local.bundle_audit import audit_bundle
from local.research import run


HEADERS = json.loads((Path(__file__).parent/'fixtures/quarterly_headers.json').read_text())


def normalize_csv(manifest, dataset, symbol, output, *options):
    from local.quarterly_import import main
    main(['--manifest', str(manifest), '--dataset', str(dataset), '--symbols', symbol,
          '--output', str(output), *options])
    return json.loads(output.read_bytes())


def research(root, path, symbol, **options):
    runs = root/'runs'
    report = run(path, [symbol], history_db=root/'ledger.db', output_root=runs,
                 max_information_nodes=0, **options)
    return audit_bundle(runs, report['run'])
