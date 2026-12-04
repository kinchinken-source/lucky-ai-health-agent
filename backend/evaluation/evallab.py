"""Thin CLI for the existing Lucky contract runner and RAG engine."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from backend.config import ROOT
from backend.evaluation.schema import EvalTask, EvaluationCase, EvaluationRun

DATA = ROOT / 'evaluation/evallab/v1'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint():
    """Include uncommitted implementation, configuration and evaluation code."""
    files = sorted(p for directory in ('backend', 'config', 'knowledge')
                   for p in (ROOT / directory).rglob('*')
                   if p.is_file() and p.suffix in {'.py', '.json', '.yaml'})
    index = {str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in files}
    return sha(json.dumps(index, sort_keys=True).encode())


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')


def isolated(path):
    path = Path(path).resolve()
    if not path.is_relative_to(Path('/tmp')) or path == Path('/tmp'):
        raise ValueError('Use a dedicated synthetic directory under /tmp')
    return path


def setup_index(index, core):
    index = isolated(index)
    raw = (index / 'manifest.json').read_bytes()
    os.environ.update(
        LUCKY_SYNTHETIC='1', LUCKY_RAG_INDEX_DIR=str(index),
        LUCKY_EVIDENCE_CORE_ENABLED=str(int(core)), HF_HUB_OFFLINE='1',
        TRANSFORMERS_OFFLINE='1', ANONYMIZED_TELEMETRY='False',
        TOKENIZERS_PARALLELISM='false', LUCKY_PLANNING_RESEARCH_ENABLED='0',
    )
    return sha(raw)


def run_metadata(dataset, output, index_digest=None):
    output.mkdir(parents=True, exist_ok=False)
    metadata = {
        'run_id': str(uuid4()),
        'git_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'source_digest': fingerprint(),
        'dataset_digest': sha(dataset.read_bytes()),
        'tool_version': sha((ROOT / 'backend/agent/tools.py').read_bytes()),
        'index_digest': index_digest,
    }
    write_json(output / 'run.json', metadata | {'python': sys.version, 'dataset': str(dataset.relative_to(ROOT))})
    return metadata


def run_contracts(args):
    from backend.evaluation.runner import aggregate, run_case

    dataset = ROOT / 'evaluation/r0_r1b/candidates.json'
    tasks = [EvalTask.model_validate(raw) for raw in json.loads(dataset.read_text())]
    tasks = [t for t in tasks if t.split == 'development' and (not args.category or t.category == args.category)]
    if args.limit:
        tasks = tasks[:args.limit]
    if not tasks:
        raise ValueError('No matching EvalTask')
    index_digest = setup_index(args.index, core=False) if args.index else None
    output = isolated(args.output)
    metadata = run_metadata(dataset, output, index_digest)
    rows = []
    with (output / 'runs.jsonl').open('x') as sink:
        for task in tasks:
            case = EvaluationCase(
                case_id=task.case_id, dataset_version=task.dataset_version, split=task.split,
                kind='agent_contract', input={'question': task.question, 'fixture': task.fixture},
                labels=task.model_dump(mode='json', exclude={'question', 'human_review'}),
                label_review=task.human_review,
            )
            folder = output / task.case_id
            row = run_case(task, folder, guard=args.guard, capture=True)
            captured = row.pop('capture')
            response = captured['response']
            record = EvaluationRun(
                **metadata, case=case, configuration={'preference_tool_guard': args.guard, 'provider': 'scripted_fake'},
                model='scripted-fake-no-network', tools=bind_events(captured), evidence=response.get('sources', []),
                response=response, trace=str((folder / 'events.jsonl').relative_to(output)),
                final_state=row['outcome'], error_code=response.get('error', {}).get('code'),
                latency_ms=row['latency_ms'], tokens={'fake_reported_tokens': row['fake_reported_tokens'], 'paid_tokens': 0},
                cost_cny=0, deterministic=row,
            )
            sink.write(record.model_dump_json() + '\n')
            sink.flush()
            rows.append(row)
    summary = aggregate(rows)
    write_json(output / 'summary.json', summary)
    print(f"{summary['contract_pass_count']}/{len(rows)} contract checks passed; {output}", flush=True)


def bind_events(capture):
    # Trace intentionally omits arguments. Pair fixture proposals by sequence only
    # when all events exist (the Agent may terminate with an incomplete batch).
    proposals, events = capture['tool_proposals'], capture['tool_events']
    tools = []
    for index, event in enumerate(events):
        proposal = proposals[index] if index < len(proposals) else None
        item = dict(event)
        if proposal and proposal['name'] == event['tool']:
            item['submitted_arguments'] = proposal['arguments']
        tools.append(item)
    return tools


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    contracts = commands.add_parser('contracts')
    contracts.add_argument('--output', type=Path, required=True)
    contracts.add_argument('--index', type=Path, help='Isolated legacy public index for R0/R1b RAG tasks')
    contracts.add_argument('--category', choices=('tools', 'rag', 'memory', 'mixed', 'no_evidence', 'safety_fault'))
    contracts.add_argument('--limit', type=int)
    contracts.add_argument('--guard', action=argparse.BooleanOptionalAction, default=True)
    retrieval = commands.add_parser('retrieval')
    retrieval.add_argument('--output', type=Path, required=True)
    retrieval.add_argument('--index', type=Path, required=True)
    retrieval.add_argument('--split', choices=('development', 'diagnostic', 'holdout'), required=True)
    retrieval.add_argument('--rounds', type=int, default=3, choices=range(1, 6))
    args = parser.parse_args()
    if args.command == 'contracts':
        if args.limit is not None and args.limit < 1:
            parser.error('--limit must be positive')
        run_contracts(args)
    else:
        from backend.evaluation.retrieval_ab import run_retrieval
        run_retrieval(args)


if __name__ == '__main__':
    main()
