import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9-]+', args.run):
        parser.error('Invalid run identifier')
    folder = ROOT / 'day10/capstone/artifacts' / args.run
    manifest = json.loads((folder / 'MANIFEST.json').read_text())
    if manifest['status'] != 'CAPTURED' or not manifest['source_snapshot_unchanged']:
        raise AssertionError('Evidence collection is incomplete or source changed during capture')
    for name, entry in manifest['files'].items():
        path = folder / name
        if path.parent != folder or hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
            raise AssertionError(f'Artifact checksum mismatch: {name}')
        text = path.read_text(encoding='utf-8')
        if re.search(r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\b[0-9]{12}\b', text):
            raise AssertionError(f'Unredacted account/access identifier: {name}')
        if re.search(r'"(?:passenger_name|contact_email)"\s*:', text):
            raise AssertionError(f'Raw contact payload field: {name}')
    for name, digest in manifest['source_sha256'].items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            raise AssertionError(f'Source differs from collected evidence: {name}')
    print(f'VERIFIED: {len(manifest["files"])} artifact checksums, source hashes and redaction guards')


if __name__ == '__main__':
    main()
