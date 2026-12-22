"""Read a bounded, single-resource capture from a reviewed offline dataset."""
import csv
import hashlib
import io
import os
import tempfile
from pathlib import Path

from .dates import analysis_cutoff, timestamp
from .safety import exclusive_lock, guarded_private_path

MAX_RECEIPT = 1024 * 1024
MAX_RESPONSE = 16 * MAX_RECEIPT
FIELDS = {'id', 'catalog', 'url', 'started_at', 'received_at', 'status', 'exit', 'error', 'mime', 'bytes', 'sha256'}


def read_private(path, limit):
    path = guarded_private_path(path)
    if not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError('missing, empty or oversized offline input')
    with path.open('rb') as stream:
        return stream.read(limit + 1)


def response_name(catalog_id):
    return f'{catalog_id}.response'


def read_receipt(manifest: Path, catalog_id: int):
    return (read_private(manifest, MAX_RECEIPT),
            read_private(manifest.parent/response_name(catalog_id), MAX_RESPONSE))


def verified_capture(source_id, catalog_id, manifest, body, *, expected_format='csv'):
    from .research_history import strict_json_value
    registry = strict_json_value(Path(__file__).with_name('official_datasets.json').read_bytes())
    source, = [item for item in registry if item['dataset_id'] == source_id]
    if (source.get('enabled') is not False or source.get('usage') != 'offline_saved_receipt_only'
            or source.get('license_reviewed') is not True or source.get('format') != expected_format
            or source.get('dataset_url') != f'https://data.gov.tw/dataset/{catalog_id}'):
        raise ValueError('dataset lacks offline review')
    return source, verified_entry(source, catalog_id, manifest, body, expected_format=expected_format)


def verified_entry(source, catalog_id, manifest, body, *, expected_format='csv', alternate_urls=()):
    """Check one receipt against a resource selected by the caller's fixed registry."""
    from .research_history import strict_json_value
    entries = strict_json_value(manifest, max_bytes=MAX_RECEIPT)
    if (not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict)
            or entries[0].keys() != FIELDS):
        raise ValueError(f'expected one receipt for {catalog_id}')
    entry = entries[0]
    mime = entry['mime']
    accepted = {'csv': ('application/csv', 'text/csv'), 'xml': ('text/xml', 'application/xml')}
    if (not isinstance(mime, str) or mime.partition(';')[0].strip().lower() not in accepted[expected_format]
            or (expected_format == 'xml' and mime.partition(';')[2].strip().lower() not in ('', 'charset=utf-8'))):
        raise ValueError(f'expected {expected_format.upper()} MIME type for {catalog_id}')
    if (type(entry['id']) is not int or entry['id'] != catalog_id or entry['catalog'] != source['dataset_url']
            or entry['url'] not in (source['resource_url'], *alternate_urls)
            or entry['status'] != '200' or type(entry['exit']) is not int
            or entry['exit'] != 0 or entry['error'] != ''
            or timestamp(entry['started_at']) > analysis_cutoff(entry['received_at'])):
        raise ValueError(f'invalid acquisition receipt for {catalog_id}')
    if (not 0 < len(body) <= MAX_RESPONSE or type(entry['bytes']) is not int or len(body) != entry['bytes']
            or hashlib.sha256(body).hexdigest() != entry['sha256']):
        raise ValueError(f'{catalog_id} checksum or byte count mismatch')
    return entry


def csv_records(body, catalog_id):
    reader = csv.reader(io.StringIO(body.decode('utf-8-sig'), newline=''), strict=True)
    try:
        yield from reader
    except csv.Error as exc:
        raise ValueError(f'{catalog_id} malformed CSV near line {reader.line_num}') from exc


def normalized_destination(output, manifest):
    output = guarded_private_path(output)
    if output.is_relative_to(guarded_private_path(manifest).parent):
        raise ValueError('normalized output must be outside the saved capture directory')
    return output


def write_normalized(output, payload):
    """Install a complete private projection once, permitting an identical retry."""
    from .research_history import canonical, validate_payload
    validate_payload(payload)
    body = canonical(payload)
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with exclusive_lock(output), tempfile.NamedTemporaryFile(dir=output.parent) as staged:
        staged.write(body)
        staged.flush()
        os.fsync(staged.fileno())
        try:
            os.link(staged.name, output)
        except FileExistsError:
            if (output.is_symlink() or not output.is_file() or output.stat().st_size != len(body)
                    or output.read_bytes() != body):
                raise ValueError('changed capture requires a new output path') from None
