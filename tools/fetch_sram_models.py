"""Fetch and verify the exact IHP SRAM simulation views used by Day 4."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.report_memory import MACRO, PDK_BASE, PDK_REVISION, VIEW_BLOBS

FILES = (f'{MACRO}.v', 'RM_IHPSG13_1P_core_behavioral_bm_bist.v')
DEFAULT_DIRECTORY = ROOT / 'reports/local/pdk-sram'


def git_blob_hash(data):
    return hashlib.sha1(f'blob {len(data)}\0'.encode('ascii') + data).hexdigest()


def verify_model(name, data):
    if name not in FILES:
        raise ValueError(f'unknown SRAM model: {name}')
    expected = VIEW_BLOBS[f'verilog/{name}']
    if git_blob_hash(data) != expected:
        raise ValueError(f'wrong pinned SRAM model: {name}; expected Git blob {expected}')
    return {'file': name, 'git_blob_sha1': expected,
            'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}


def fetch_models(directory=DEFAULT_DIRECTORY, *, offline=False):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    records = []
    for name in FILES:
        path = directory / name
        url = f'https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/{PDK_REVISION}/{PDK_BASE}/verilog/{name}'
        if path.exists():
            data = path.read_bytes()
        else:
            if offline:
                raise FileNotFoundError(f'missing pinned SRAM model: {path}')
            with urlopen(Request(url, headers={'User-Agent': 'MultiProtocol-Emulator-Day4'}), timeout=60) as response:
                data = response.read()
            verify_model(name, data)  # Never cache an unverified response.
            path.write_bytes(data)
        records.append({**verify_model(name, data), 'url': url})
    manifest = {'repository': 'https://github.com/IHP-GmbH/IHP-Open-PDK',
                'revision': PDK_REVISION, 'license': 'Apache-2.0', 'models': records}
    (directory / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n',
                                             encoding='utf-8', newline='\n')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=DEFAULT_DIRECTORY)
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    result = fetch_models(args.directory, offline=args.offline)
    print(f"Verified {len(result['models'])} SRAM model files at {PDK_REVISION}")


if __name__ == '__main__':
    main()
