"""Package the study's synthetic evidence, excluding databases and credentials."""

import argparse
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import tarfile

from backend.config import Settings
from backend.evaluation.evallab import isolated

PROGRAMS = (
    'smoke-e2e', 'smoke-rest', 'retrieval-live', 'retrieval-live-final', 'retrieval-replay',
    'dev-pair', 'holdout-e2e', 'paired-planner', 'openjudge', 'openjudge-final', 'nutrition-diagnostic',
)
RESULT_FILES = {'run.json', 'runs.jsonl', 'summary.json', 'result.json', 'chat.trace.jsonl',
                'synthetic.planning.trace.jsonl', 'judge.jsonl', 'review_packets.json', 'unblinding.json'}
RECORDS = {'index-cassette.jsonl', 'e2e-index.jsonl', 'frozen-index.jsonl', 'smoke-tape.jsonl',
           'nutrition-index.jsonl', 'stage-analysis.json', 'pilot-summary.json'}


def pack(root, target):
    root = isolated(root)
    if root.parent != Path('/tmp') or not root.name.startswith('lucky-online-research-'):
        raise ValueError('Use a synthetic EvalLab v2 run root')
    ledger = isolated((root / 'ledger-path.txt').read_text().strip())
    if ledger.parent != Path('/tmp') or not ledger.name.startswith('lucky24-live-research-'):
        raise ValueError('Use a dedicated EvalLab v2 usage ledger')
    secrets = {s.encode() for s in (Settings.from_env().api_key, os.environ.get('OPENAI_API_KEY')) if s}
    inputs = {
        p.relative_to(root).as_posix(): p
        for p in root.iterdir() if p.name in RECORDS or (p.is_file() and p.suffix in {'.log', '.xml'})
    }
    inputs['index-manifest.json'] = root / 'core-index/manifest.json'
    for name in PROGRAMS:
        for path in (root / name).rglob('*'):
            if path.is_file() and path.name in RESULT_FILES:
                inputs[path.relative_to(root).as_posix()] = path
    inputs['paid/usage.json'] = ledger / 'usage.json'
    for path in (ledger / 'requests').glob('*.json'):
        inputs[f'paid/requests/{path.name}'] = path
    for path in inputs.values():
        if path.resolve() != path or not path.is_file():
            raise ValueError(f'Unexpected artifact link or missing file {path.name}')
    payload = {name: path.read_bytes() for name, path in inputs.items()}
    for name, data in payload.items():
        if any(secret in data for secret in secrets):
            raise ValueError(f'Credential in artifact {name}')
    checksums = {name: sha256(data).hexdigest() for name, data in sorted(payload.items())}
    payload['sha256.json'] = (json.dumps(checksums, indent=2) + '\n').encode()
    with tarfile.open(target, 'x:gz') as archive:
        for name, data in sorted(payload.items()):
            item = tarfile.TarInfo(name)
            item.size = len(data)
            item.mode = 0o600
            archive.addfile(item, io.BytesIO(data))
    print(f'Exported {len(checksums)} files with checksums')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    pack(args.root, args.output)
