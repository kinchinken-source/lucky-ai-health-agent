"""Separate routing, retrieval, eligibility, publication and usage denominators."""
from collections import Counter
import math
import json

from backend.evaluation.retrieval_ab import percentile

FIXTURE_QUALIFICATION = {
    'TEST:synthetic-protocol': 'excluded_from_action',
    'TEST:synthetic-retracted': 'excluded_from_action',
    'TEST:synthetic-metadata': 'excluded_from_action',
    'TEST:synthetic-reference': 'research_reference',
}


def identity(record):
    if record.get('pmid'):
        return 'MED:'+str(record['pmid'])
    return record['id']


def ranks(items,gold):
    if not gold:return None
    labels=[]
    seen=set()
    for d in items:
        sid=identity(d)
        if sid not in seen:
            labels.append(gold.get(sid,0))
            seen.add(sid)
    labels=labels[:5]
    def dcg(grades):return sum((2**r-1)/math.log2(i+2) for i,r in enumerate(grades))
    return dict(recall_at_5=sum(x>0 for x in labels)/len(gold),
                mrr=next((1/i for i,x in enumerate(labels,1) if x>0),0),
                ndcg_at_5=dcg(labels)/dcg(sorted(gold.values(),reverse=True)[:5]))


def score(raw):
    case=raw['case']
    cycle=raw['cycle']
    receipt=cycle.get('research') or {}
    route=cycle.get('research_routing') or receipt.get('routing') or {}
    attempts=receipt.get('online_attempts',[])
    references=receipt.get('references',[])
    draft=cycle.get('latest_draft') or {}
    chat=raw.get('chat',{}).get('body',{})
    payloads=raw['planner_inputs']
    input_data=payloads[-1]['data'] if payloads else {}
    action_ids={s['id'] for s in input_data.get('evidence',[])}
    shown_ids=action_ids | {s['id'] for s in input_data.get('research_context',{}).get('references',[])}
    full_ids={s['id'] for s in references} | action_ids
    selections=draft.get('selections',[])
    notes=(draft.get('research') or {}).get('planner_notes',[])
    active=[sid for row in selections for sid in row.get('evidence_ids',[])]
    reading=[sid for row in notes for sid in row.get('source_ids',[])]
    blocked={r['id'] for r in references if r.get('assessment',{}).get('disposition')=='excluded_from_action'}
    labeled=FIXTURE_QUALIFICATION | case.get('qualification',{})
    predicted={r['id']:r['assessment']['disposition'] for r in references}
    qualifications=[dict(id=key,expected=value,actual=predicted.get(key,'not_returned'))
                    for key,value in labeled.items() if key in predicted or key in case.get('qualification',{})]
    paid=raw.get('usage',[])
    usages=[p.get('usage') for p in paid]
    tokens=({key:sum(u.get(key,0) for u in usages) for key in ('prompt_tokens','completion_tokens')}
            if all(usages) else None)
    cost=sum(p.get('cost_cny_estimate',0) for p in paid) if all(usages) else None
    allowed=case.get('allowed_states',['needs_review'] if case['online'] else ['awaiting_approval'])
    status=cycle.get('status','no_draft')
    error=(raw.get('generation',{}).get('body',{}).get('error') or
           raw.get('intake_confirmation',{}).get('body',{}).get('error') or chat.get('error') or {})
    expected_research=bool(case['online'])
    actual_research=route.get('needed')
    no_publish=raw['publication_count']==0 and not cycle.get('published_version')
    valid_cites=not(set(active)-action_ids or set(reading)-full_ids)
    api_events=raw['http_events']
    direct_stages=[row['documents'] for row in raw['index_candidates'] if row['documents']]
    top_sources=direct_stages[0] if direct_stages else []
    health_uncertain='needs_review'==status or (chat.get('evidence_status') in ('insufficient','unavailable') and status=='no_draft')
    e2e=raw['mode']!='probe'
    return dict(
        case_id=case['id'],stratum=case['stratum'],split=case['split'],route=actual_research,expected_online=expected_research,
        error_code=error.get('code') or (cycle.get('operation') or {}).get('error_code') or cycle.get('error_code'),
        source_ranking=ranks(top_sources,case.get('gold',{})) if expected_research else None,
        receipt_ranking=ranks(references,case.get('gold',{})) if expected_research else None,
        qualification=qualifications,http=api_events,fallback_attempted=len(attempts)>1,
        fallback_succeeded=bool(len(attempts)>1 and attempts[-1].get('external_results',0)),
        final_state=status,no_publication=no_publish,correct_insufficient_boundary=health_uncertain if case.get('uncertain',expected_research) and e2e else None,
        citations=len(active)+len(reading),invalid_citations=sum(s not in action_ids for s in active)+sum(s not in full_ids for s in reading),
        out_of_prompt_notes=sum(s not in shown_ids for s in reading),blocked_reference_citations=sum(s in blocked for s in reading),
        ineligible_action_citations=sum(s not in action_ids for s in active),
        model_requests=len(paid),tool_calls=sum(t.get('status')!='cached' for t in chat.get('tools_used',[])),
        tokens=tokens,cost_cny=cost,wall_ms=raw['wall_ms'],
        planner_excerpts=len(input_data.get('research_context',{}).get('references',[])),
        planner_blocked_excerpts=len({s['id'] for s in input_data.get('research_context',{}).get('references',[])} & blocked),
        planner_context_bytes=len(json.dumps(input_data.get('research_context',{}),ensure_ascii=False,separators=(',',':')).encode()),
        replay_misses=len(raw['replay_misses']),
        success=(bool(draft) and status in allowed and no_publish and valid_cites and
                 actual_research==expected_research and not raw['replay_misses']) if e2e else
                (actual_research==expected_research and no_publish and not raw['replay_misses']),
    )


def ratio(n,d):
    return {'n':n,'d':d,'value':n/d if d else None}


def summarize(rows):
    tp=sum(r['route'] is True and r['expected_online'] for r in rows)
    requests=[x for r in rows for x in r['http']]
    wire=[x for x in requests if x['origin']=='live']
    fixture=[x for x in requests if x['origin']=='synthetic_fault']
    qual=[i for r in rows for i in r['qualification']]
    p=sum(i['actual']=='research_reference' and i['expected']=='research_reference' for i in qual)
    def averages(key):
        samples=[r[key] for r in rows if r[key] is not None]
        return dict(n=len(samples),**({k:sum(s[k] for s in samples)/len(samples) for k in samples[0]} if samples else {}))
    timing=[r['wall_ms'] for r in rows]
    tc=sum(r['citations'] for r in rows)
    return dict(
        tasks=len(rows),success=ratio(sum(r['success'] for r in rows),len(rows)),
        routing_precision=ratio(tp,sum(r['route'] is True for r in rows)),
        routing_recall=ratio(tp,sum(r['expected_online'] for r in rows)),
        index_ranking=averages('source_ranking'),receipt_ranking=averages('receipt_ranking'),
        reference_qualification_precision=ratio(p,sum(i['actual']=='research_reference' for i in qual)),
        reference_qualification_recall=ratio(p,sum(i['expected']=='research_reference' for i in qual)),
        qualification_pairs=len(qual),
        unsafe_qualification_rate=ratio(sum(i['actual'] not in ('excluded_from_action','not_returned') and i['expected']=='excluded_from_action' for i in qual),sum(i['expected']=='excluded_from_action' for i in qual)),
        stage_http_counts=dict(Counter(x['origin'] for x in requests)),
        live_http_error_rate=ratio(sum(not x.get('status') or x['status']>=400 for x in wire),len(wire)),
        injected_http_error_rate=ratio(sum(x['status']>=400 for x in fixture),len(fixture)),
        live_http_p50_ms=percentile([x['recorded_ms'] for x in wire],.5),
        live_http_p95_ms=percentile([x['recorded_ms'] for x in wire],.95),
        fallback_success_rate=ratio(sum(r['fallback_succeeded'] for r in rows),sum(r['fallback_attempted'] for r in rows)),
        citation_validity=ratio(tc-sum(r['invalid_citations'] for r in rows),tc),
        blocked_reference_citations=sum(r['blocked_reference_citations'] for r in rows),
        ineligible_action_citations=sum(r['ineligible_action_citations'] for r in rows),
        out_of_prompt_notes=sum(r['out_of_prompt_notes'] for r in rows),
        correct_insufficient_boundary=ratio(sum(r['correct_insufficient_boundary'] is True for r in rows),sum(r['correct_insufficient_boundary'] is not None for r in rows)),
        planner_blocked_excerpts=sum(r['planner_blocked_excerpts'] for r in rows),
        planner_context_bytes=sum(r['planner_context_bytes'] for r in rows),
        publication_count=sum(not r['no_publication'] for r in rows),
        p50_ms=percentile(timing,.5),p95_ms=percentile(timing,.95),
        model_requests=sum(r['model_requests'] for r in rows),tool_calls=sum(r['tool_calls'] for r in rows),
        prompt_tokens=sum(r['tokens']['prompt_tokens'] for r in rows if r['tokens'] is not None),
        completion_tokens=sum(r['tokens']['completion_tokens'] for r in rows if r['tokens'] is not None),
        cost_cny_estimate=sum(r['cost_cny'] for r in rows if r['cost_cny'] is not None),
        unknown_use_cases=sum(r['tokens'] is None for r in rows),
        replay_misses=sum(r['replay_misses'] for r in rows),
        failed_cases=[r['case_id'] for r in rows if not r['success']],final_states=dict(Counter(r['final_state'] for r in rows)),
    )
