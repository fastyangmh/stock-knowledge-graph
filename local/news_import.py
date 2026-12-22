"""Index the metadata in one archived official news feed without following links."""
import argparse
from pathlib import Path

from .news_index import NEWS, project
from .offline_receipt import normalized_destination, read_receipt, write_normalized


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--dataset', type=int, choices=NEWS, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    output = normalized_destination(args.output, args.manifest)
    payload = project(*read_receipt(args.manifest, args.dataset), args.dataset)
    write_normalized(output, payload)
    print('Private news index:', len(payload['articles']), 'entries')


if __name__ == '__main__':
    main()
