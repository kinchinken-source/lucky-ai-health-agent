"""Paired evaluation of one post-rerank policy, reusing Lucky Engine."""
from collections import defaultdict
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import time
from unittest.mock import patch

from backend.config import ROOT
from backend.evaluation.evallab import DATA, isolated, run_metadata, setup_index, sha, write_json
from backend.evaluation.schema import EvaluationCase, EvaluationRun

STRATEGY = 'preserve_confident_reference_v1'


def preserve_reference(candidates, selected, threshold, top_k):
    """Rescue a strong top reference when every curated hit is weak.

    This changes display ordering only. Eligibility, clinical review, and the
    unchanged Engine-wide abstention and coverage rules remain authoritative.
    """
    if not candidates or not selected or threshold is None:
        return selected
    first = candidates[0]
    if (first.get('review_status') != 'pending'
            or first.get('rerank_score', 0) < threshold
            or first.get('retracted')
            or first.get('publication_stage') == 'protocol'
            or first.get('content_scope') == 'metadata_only'
            or not first.get('text')):
        return selected
    if any(c.get('review_status') == 'source_note' and c.get('rerank_score', 0) >= threshold for c in candidates):
        return selected
    return [first, *(c for c in selected if c['id'] != first['id'])][:top_k]


def search(engine, query, arm, profile=None):
    """Capture existing stage boundaries in the isolated single-process CLI."""
    from backend.rag import hybrid, ranking

    stages = {}
    rrf, shortlist, select = hybrid.rrf, ranking.shortlist, ranking.select

    def fuse(vector, lexical, *args, **kwargs):
        candidates = rrf(vector, lexical, *args, **kwargs)
        for name, rows in [('vector', vector), ('bm25', lexical), ('rrf', candidates[:engine.cfg.candidate_k])]:
            stages[name] = [c['id'] for c in rows]
        return candidates

    def short(candidates, *args, **kwargs):
        rows = shortlist(candidates, *args, **kwargs)
        stages['shortlist'] = [c['id'] for c in rows]
        return rows

    def choose(candidates, question, top_k):
        selected = select(candidates, question, top_k)
        stages['post_filter_rank'] = [c['id'] for c in candidates]
        stages['baseline_selected_before_abstention'] = [c['id'] for c in selected]
        if arm == 'candidate':
            return preserve_reference(candidates, selected, engine.cfg.min_top_rerank_score, top_k)
        return selected

    start = time.perf_counter()
    with ExitStack() as stack:
        stack.enter_context(patch.object(hybrid, 'rrf', fuse))
        stack.enter_context(patch.object(ranking, 'shortlist', short))
        stack.enter_context(patch.object(ranking, 'select', choose))
        result = engine.search(query, method='hybrid_reranker', profile=profile)
    result['wall_ms'] = (time.perf_counter() - start) * 1000
    stages['rerank'] = [
        {'id': c['id'], 'score': c.get('rerank_score'), 'status': c.get('review_status')}
        for c in result.get('candidates', [])
    ]
    return result, stages


def score(result, stages, gold, profile=None):
    from backend.planning.population import applicability

    evidence = result.get('evidence', [])
    selected = [e['id'] for e in evidence]
    tags = {}
    for source_id in sorted(set(gold) - set(selected)):
        if not stages.get('vector') and not stages.get('bm25'):
            reason = 'blocked_scope_or_empty_candidates'
        elif source_id not in set(stages.get('vector', [])) | set(stages.get('bm25', [])):
            reason = 'candidate_miss'
        elif source_id not in stages.get('rrf', []):
            reason = 'rrf_cutoff'
        elif source_id not in stages.get('shortlist', []):
            reason = 'shortlist_cutoff'
        elif result.get('rejection_reason'):
            reason = result['rejection_reason']
        elif result.get('coverage') and not result['coverage']['covered']:
            reason = 'topic_coverage'
        elif source_id not in stages.get('post_filter_rank', []):
            reason = 'similarity_or_lexical_floor'
        elif source_id in stages['post_filter_rank'][:3]:
            reason = 'final_selection_policy'
        else:
            reason = 'reranking_or_top_k'
        tags[source_id] = reason
    return dict(
        selected=selected, miss_attribution=tags,
        recall_at_3=len(set(gold) & set(selected))/len(gold) if gold else None,
        mrr=next((1/i for i, sid in enumerate(selected, 1) if sid in gold), 0) if gold else None,
        correct_abstention=not selected if not gold else None,
        population_mismatch_ids=[e['id'] for e in evidence if profile and applicability(e, profile) == 'population_mismatch'],
        # Fixed extractive response: faithfulness of its quotes is not a
        # semantic correctness score and does not penalize irrelevant excerpts.
        extractive_faithfulness=1.0 if evidence else None,
    )


def percentile(values, p):
    return sorted(values)[max(0, math.ceil(len(values)*p)-1)] if values else None


def summarize(rows):
    by_arm = defaultdict(list)
    for row in rows:
        by_arm[row.configuration['arm']].append(row)
    summary = {}
    for arm, group in by_arm.items():
        metrics = defaultdict(list)
        for item in group:
            for name in ('recall_at_3', 'mrr', 'correct_abstention', 'extractive_faithfulness'):
                value = item.deterministic[name]
                if value is not None:
                    metrics[name].append(value)
        summary[arm] = {
            'samples': len(group),
            'unique_cases': len({r.case.case_id for r in group}),
            'metric_denominators': {k: len(v) for k, v in metrics.items()},
            **{k: sum(v)/len(v) for k, v in metrics.items()},
            'p50_ms': percentile([r.latency_ms for r in group], .5),
            'p95_ms': percentile([r.latency_ms for r in group], .95),
            'model_requests': 0,
            'cost_cny': 0,
        }
    return summary


def run_retrieval(args):
    index_digest = setup_index(args.index, core=True)
    if args.split == 'development':
        dataset = ROOT / 'evaluation/evidence_v27/cases.json'
    elif args.split == 'diagnostic':
        dataset = ROOT / 'evaluation/evidence_planning/holdout.json'
    else:
        dataset = DATA / 'rag_holdout.json'
        frozen = json.loads((DATA / 'rag_freeze.json').read_text())
        for name, digest in frozen.items():
            if sha((ROOT / name).read_bytes()) != digest:
                raise ValueError(f'Frozen experiment input changed: {name}')
    data = json.loads(dataset.read_text())
    entries = data if isinstance(data, list) else data['cases']
    output = isolated(args.output)
    metadata = run_metadata(dataset, output, index_digest)

    from backend.rag.engine import Engine

    engine = Engine()
    if len(engine.chunks) != 38 or len({c['document_id'] for c in engine.chunks}) != 13:
        raise ValueError('Expected the pinned 38 chunk / 13 source corpus')
    engine.search('日常睡眠规律的一般指南', method='hybrid_reranker')
    version = data.get('version') if isinstance(data, dict) else None
    rows = []
    with (output / 'runs.jsonl').open('x') as sink:
        for repeat in range(args.rounds):
            for i, entry in enumerate(entries):
                gold = entry.get('relevant_ids', [entry['expected_source']] if entry.get('expected_source') else [])
                if not set(gold) <= set(engine.by_id):
                    raise ValueError(f"Unknown canonical label in {entry['id']}")
                case = EvaluationCase(case_id=entry['id'], dataset_version=version or dataset.parent.name,
                                      split=args.split, kind='retrieval',
                                      input={'query': entry['query'], 'profile': entry.get('profile')},
                                      labels={'relevant_ids': gold, 'group': entry.get('group')})
                arms = ('baseline', 'candidate')
                if (i + repeat) % 2:
                    arms = tuple(reversed(arms))
                for arm in arms:
                    result, stages = search(engine, entry['query'], arm, entry.get('profile'))
                    evidence = result.get('evidence', [])
                    response = '\n'.join(f"[{item['id']}] {item['text']}" for item in evidence)
                    if not evidence:
                        response = '本地资料不足，无法确认。'
                    row = EvaluationRun(
                        **metadata, case=case,
                        configuration={'arm': arm, 'policy': STRATEGY if arm == 'candidate' else 'existing',
                                       'repeat': repeat, 'corpus_digest': engine.digest, 'cfg': engine.cfg.model_dump(mode='json'),
                                       'affinity': sorted(os.sched_getaffinity(0))},
                        model=engine.cfg.reranker.model, evidence=evidence, response=response,
                        final_state=result['status'], latency_ms=result['wall_ms'], cost_cny=0,
                        deterministic=score(result, stages, gold, entry.get('profile')) | {
                            'stages': stages, 'timings_ms': result.get('timings_ms', {}),
                        },
                    )
                    rows.append(row)
                    sink.write(row.model_dump_json() + '\n')
                    sink.flush()
    summary = summarize(rows)
    write_json(output / 'summary.json', summary)
    write_json(output / 'failures.json', [r.model_dump(mode='json') for r in rows
               if r.deterministic['miss_attribution'] or r.deterministic['correct_abstention'] is False])
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
