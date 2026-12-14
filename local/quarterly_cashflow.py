"""Import a hash-bound, private transcription of reviewed issuer cash-flow statements."""
import argparse
from pathlib import Path

from .cashflow_notes import NOTE_LIMIT, normalize
from .quarterly_import import read_bytes, write_normalized
from .research import guarded


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--notes', required=True, type=Path)
    parser.add_argument('--sha256', required=True, help='Expected SHA256 of the private review notes')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args(argv)
    payload = normalize(read_bytes(guarded(args.notes), NOTE_LIMIT), args.sha256)
    write_normalized(payload, guarded(args.output))


if __name__ == '__main__':
    main()
