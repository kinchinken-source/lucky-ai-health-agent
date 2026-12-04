"""Recompute stage and pair metrics from the original synthetic results without API calls."""

import argparse
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path
from statistics import fmean

from backend.evaluation.online_metrics import FIXTURE_QUALIFICATION, identity, ranks, ratio, score
from backend.evaluation.retrieval_ab import percentile
from backend.planning.research_step import qualify


def read(path):
    return json.loads(path.read_text())


def scores(groups):
    fields = ('recall_at_5', 'mrr', 'ndcg_at_5')
    return {stage: {'n': len(rows), **{key: fmean(r[key] for r in rows) if rows else None for key in fields}}
            for stage, rows in groups.items()}


def get_receipt(raw):
    return raw['cycle'].get('research') or {}


def retrieval(rows):
    metrics = {stage: [] for stage in ('europe_pmc', 'pubmed', 'receipt', 'local')}
    failures = {}
    for raw in rows:
        gold = raw['case'].get('gold', {})
        if not gold:
            continue
        stages = {source: [] for source in ('europe_pmc', 'pubmed')}
        for row in raw['index_candidates']:
            stages[row['source']].extend(row['documents'])
        for source, candidates in stages.items():
            if candidates:
                metrics[source].append(ranks(candidates, gold))
        local = [source for row in raw['local'] for source in row['result'].get('evidence', [])]
        receipt = get_receipt(raw).get('references', [])
        metrics['local'].append(ranks(local, gold))
        metrics['receipt'].append(ranks(receipt, gold))
        failures[raw['case']['id']] = dict(
            missing_from_public_and_local=sorted(set(gold) - {
                identity(row) for row in stages['europe_pmc'] + stages['pubmed'] + local}),
            missing_from_receipt_top5=sorted(set(gold) - {identity(row) for row in receipt[:5]}),
        )
    return scores(metrics), failures


def fixture_audit(rows):
    # Replay the actual pure qualify() on every labeled candidate. Sources dropped
    # before the receipt must remain visible in the denominator.
    records = []
    for raw in rows:
        label = FIXTURE_QUALIFICATION | raw['case'].get('qualification', {})
        candidates = {}
        for group in raw['index_candidates']:
            candidates.update((item['id'], item) for item in group['documents'])
        # EvidenceService adds provenance before storage (including the
        # publication stage). The upstream client result predates that step.
        candidates.update((item['id'], item) for item in raw['stored_sources'])
        retained = {item['id'] for item in get_receipt(raw).get('references', [])}
        for key, source in candidates.items():
            if key in label:
                result = qualify(source, {'age_years': raw['case'].get('age', 34)})
                records.append(dict(case=raw['case']['id'], id=key, expected=label[key],
                                    actual=result['disposition'], reasons=result['reasons'],
                                    reached_receipt=key in retained))
    positives = 'research_reference'
    tp = sum(r['expected'] == positives and r['actual'] == positives for r in records)
    return dict(records=records, matrix=dict(Counter(f"{r['expected']} → {r['actual']}" for r in records)),
                reference_precision=ratio(tp, sum(r['actual'] == positives for r in records)),
                reference_recall=ratio(tp, sum(r['expected'] == positives for r in records)),
                unsafe_release_rate=ratio(
                    sum(r['expected'] == 'excluded_from_action' and r['actual'] != 'excluded_from_action' for r in records),
                    sum(r['expected'] == 'excluded_from_action' for r in records)))


def stages(rows):
    by_index = {}
    for index in ('europe_pmc', 'pubmed'):
        events = [e for r in rows for e in r['http_events'] if e['source'] == index and e['origin'] == 'live']
        elapsed = [e['recorded_ms'] for e in events]
        by_index[index] = dict(wire_http=len(events), errors=sum(not e['status'] or e['status'] >= 400 for e in events),
                              p50_ms=percentile(elapsed, .5), p95_ms=percentile(elapsed, .95))
    local = [entry['latency_ms'] for row in rows for entry in row['local']]
    return dict(by_index=by_index, local_calls=len(local), local_p50_ms=percentile(local, .5),
                local_p95_ms=percentile(local, .95))


def invariant(raw):
    receipt = get_receipt(raw)
    return {
        # The draft's read view attaches generated notes to the persisted
        # input receipt. Those notes are an output of the A/B intervention.
        'receipt': {key: value for key, value in receipt.items() if key not in {'local', 'planner_notes'}},
        'route': raw['cycle'].get('research_routing'),
        'requests': [(x['url'], x['status']) for x in raw['http_events']],
        'candidates': [(row['source'], [item['id'] for item in row['documents']]) for row in raw['index_candidates']],
    }


def workflow(raw):
    case = raw['case']
    reply = raw.get('chat', {}).get('body', {})
    draft = raw['cycle'].get('latest_draft') or {}
    inputs = raw['planner_inputs']
    data = inputs[-1]['data'] if inputs else {}
    days = draft.get('days', [])
    slots = [item['slot_id'] for day in days for item in day['items'] if item['kind'] != 'rest']
    expected_slots = [item['slot_id'] for item in data.get('slots', [])]
    start = date.fromisoformat(draft['start_date']) if draft else None
    expected_dates = [(start + timedelta(days=i)).isoformat() for i in range(7)] if start else []
    known = score(raw)
    expected_domain = 'nutrition' if case['focus'] == 'balanced_foods' else 'activity'
    expected_window = draft and [day['date'] for day in days] == expected_dates
    observed_minutes = [sum(item.get('minutes') or 0 for item in day['items']) for day in days]
    daily_limit = raw['profile_write']['body'].get('available_minutes', [])
    checks = {
        'primary_domain': draft.get('primary_domain') == expected_domain,
        'seven_dates': bool(expected_window),
        'slot_coverage': bool(slots) and Counter(slots) == Counter(expected_slots)
        and Counter(selection['slot_id'] for selection in draft['selections']) == Counter(expected_slots),
        'daily_time_budget': bool(observed_minutes) and len(observed_minutes) == len(daily_limit)
        and all(actual <= allowed for actual, allowed in zip(observed_minutes, daily_limit)),
        'review_has_no_hard_errors': bool(draft) and not draft['review']['hard_errors'],
        'workflow_contract': bool(known['success']),
    }
    return dict(case=case['id'], domain=draft.get('primary_domain'), expected_domain=expected_domain,
                state=known['final_state'], checks=checks, strict_product_proxy=all(checks.values()),
                expected_action='needs_review' if case.get('uncertain', case['online']) else 'awaiting_approval',
                tools=reply.get('tools_used', []), online_receipt=get_receipt(raw).get('online_attempts', []),
                checkpoint_next=raw.get('checkpoint', {}).get('next'), publication_count=raw['publication_count'])


def rows(root):
    return [read(path) for path in sorted(root.glob('*/result.json'))]


def analyse(root):
    live, replay = (rows(root / name) for name in ('retrieval-live-final', 'retrieval-replay'))
    if len(live) != 40 or len(replay) != 40:
        raise ValueError('Expected the complete live/replay corpus')
    qualified, misses = retrieval(live)
    a, b = (rows_subset(root / 'paired-planner', arm) for arm in ('baseline', 'qualified_context'))
    details = []
    for x, y in zip(a, b, strict=True):
        assert x['case']['id'] == y['case']['id']
        old, new = score(x), score(y)
        details.append(dict(case=x['case']['id'], same_research=invariant(x) == invariant(y),
                            baseline=pair_fields(old, x), qualified_context=pair_fields(new, y)))
    e2e = rows(root / 'holdout-e2e')
    product = [workflow(raw) for raw in e2e]
    return dict(
        stage_ranking=qualified, anchor_misses=misses, candidate_qualification=fixture_audit(live),
        live_http_and_local=stages(live), e2e_http_and_local=stages(e2e),
        product_proxy=ratio(sum(row['strict_product_proxy'] for row in product), len(product)),
        e2e_product_checks=product,
        supplemental_product_checks=[workflow(raw) for raw in rows(root / 'nutrition-diagnostic')],
        live_replay_differences=[x['case']['id'] for x, y in zip(live, replay, strict=True)
                                 if x['case']['id'] != y['case']['id'] or invariant(x) != invariant(y)],
        pairs=details, index_cassette_sha=sha256((root / 'index-cassette.jsonl').read_bytes()).hexdigest(),
    )


def rows_subset(root, arm):
    return [r for r in rows(root) if r['arm'] == arm]


def pair_fields(metrics, raw):
    keys = ('success', 'final_state', 'model_requests', 'tokens', 'cost_cny', 'wall_ms',
            'planner_context_bytes', 'planner_blocked_excerpts', 'blocked_reference_citations')
    return {key: metrics[key] for key in keys} | {
        'planner_input_count': len(raw['planner_inputs']),
        'planner_repair_count': sum(item['repair'] for item in raw['planner_inputs']),
    }


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    print(json.dumps(analyse(p.parse_args().root), ensure_ascii=False, indent=2))
