"""Export just the synthetic EvalLab results and link judge scores to A/B rows."""
import argparse
import hashlib
import json
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('output', type=Path)
    a = parser.parse_args()
    root = a.run.resolve()
    if root.parent != Path('/tmp') or not root.name.startswith('lucky-evallab-'):
        parser.error('Expected the isolated EvalLab run directory')
    out = a.output
    out.mkdir(parents=True, exist_ok=False)
    marker = root/'judge-live-root.txt'
    raw = Path(marker.read_text().strip()).resolve() if marker.exists() else None
    if raw and (raw.parent != Path('/tmp') or not raw.name.startswith('lucky24-live-evallab-')):
        raise ValueError('Unexpected live ledger root')
    secrets = [os.getenv(key, '').encode() for key in ('DEEPSEEK_API_KEY', 'OPENAI_API_KEY')]

    def copy(source, target):
        data = source.read_bytes()
        if any(key and key in data for key in secrets):
            raise ValueError(f'Credential in artifact {source.name}')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    for name in ('rag-development','rag-diagnostic','rag-holdout','contracts',
                 'memory-guard','memory-no-guard','judge-calibration','judge-mock','judge-rag-pairs'):
        folder = root/name
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            if path.is_file() and path.suffix in ('.json','.jsonl'):
                copy(path, out/name/path.name)
            elif path.is_dir():
                for filename in ('events.jsonl','result.json'):
                    if (path/filename).exists():
                        copy(path/filename, out/name/path.name/filename)
    for p in root.iterdir():
        if p.is_file() and p.suffix in ('.log','.xml'):
            copy(p, out/'logs'/p.name)
    for name in ('legacy-runner-parity.json','asset-inventory.json','phase0-baseline.xml','phase0-baseline.log'):
        if (root/name).is_file():
            copy(root/name, out/name)
    if raw:
        copy(raw/'usage.json', out/'paid/usage.json')
        for path in (raw/'requests').glob('*.json'):
            copy(path, out/'paid/requests'/path.name)

    if (out/'judge-rag-pairs/pair_mapping.json').exists():
        merge_judge(out)
    checksums = {str(p.relative_to(out)): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in sorted(out.rglob('*')) if p.is_file()}
    (out/'sha256.json').write_text(json.dumps(checksums, indent=2, ensure_ascii=False)+'\n')
    print('Exported', len(checksums), 'artifacts; SQLite and checkpoint files excluded')


def merge_judge(out):
    blind = json.loads((out/'judge-rag-pairs/pair_mapping.json').read_text())
    by_pair = {(r['case_id'], r['arm']): r for r in blind}
    judges = {row['case_id']: row for row in
              map(json.loads,(out/'judge-rag-pairs/judge.jsonl').read_text().splitlines())}
    with (out/'rag-holdout/judged-runs.jsonl').open('x') as sink:
        for row in map(json.loads,(out/'rag-holdout/runs.jsonl').read_text().splitlines()):
            key = (row['case']['case_id'], row['configuration']['arm'])
            if row['configuration']['repeat'] == 0 and key in by_pair:
                row['judge'] = judges[by_pair[key]['judge_id']]
                sink.write(json.dumps(row, ensure_ascii=False)+'\n')


if __name__ == '__main__':
    main()
