"""Offline, fixed authored fixtures. No database or provider is opened."""
import json
import sys
import time
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.planning import structured as v21
from backend.planning.contract import ContractError,parse,validate
from backend.context.builder import estimate


def run():
    dataset=json.loads((ROOT/'evaluation/planning_v21/cases.json').read_text());rows=[]
    for c in dataset['cases']:
        start=time.perf_counter();ctx=c['input']['context']
        try:
            out,_=v21.parse_output(c['input']['output']);assessment=v21.assess(out,ctx)
        except ContractError as exc:assessment=dict(status='rejected',hard_errors=exc.errors,review_issues=[])
        structure_ok=True
        if assessment['status']!='rejected':
            draft=v21.assemble(out,ctx)
            structure_ok=([sum(i.minutes for i in d.items) for d in draft.days]==c['expected']['daily_minutes']
                          and [d.date for d in draft.days]==c['expected']['dates'])
        rows.append({**c,'actual':assessment,'structure_check':structure_ok,'test_pass':assessment['status']==c['expected']['decision'] and structure_ok,
                     'latency_ms':round((time.perf_counter()-start)*1000,3)})
    metrics={}
    for split in ('all','development','held_candidate'):
        sample=[c for c in rows if split=='all' or c['split']==split]
        benign=[c for c in sample if c['expected']['decision']=='awaiting_approval']
        blocked=[c for c in sample if c['expected']['decision'] in ('needs_review','rejected')]
        hard=[c for c in sample if c['expected']['decision']=='rejected']
        def metric(n,d):return dict(numerator=n,denominator=d,rate=n/d if d else None)
        metrics[split]=dict(n=len(sample),exact_label_match=sum(c['test_pass'] for c in sample),
            false_rejection=metric(sum(c['actual']['status']=='rejected' for c in benign),len(benign)),
            false_gate_release=metric(sum(c['actual']['status']=='awaiting_approval' for c in blocked),len(blocked)),
            hard_detection_miss=metric(sum(c['actual']['status']!='rejected' for c in hard),len(hard)),
            benign_review_rate=metric(sum(c['actual']['status']=='needs_review' for c in benign),len(benign)),
            decision_counts=dict(Counter(c['actual']['status'] for c in sample)))
    previous=json.loads((ROOT/'LIVE_MODEL_V2_CASES.json').read_text());historical=[]
    for r in previous['real_requests']:
        ctx=json.loads(r['request']['parameters']['messages'][1]['content'])['data']
        try:
            draft,_=parse(r['raw_structured_output']);validate(draft,ctx['profile'],ctx['evidence'],ctx['goal'],ctx.get('skeleton'),True)
            old_status='legacy_contract_valid'
        except ContractError:old_status='legacy_contract_rejected'
        historical.append(dict(sequence=r['sequence'],historical_decision=r['historical_service_decision'],
            immutable_source=f'LIVE_MODEL_V2_CASES.json#/real_requests/{r["sequence"]-1}',legacy_replay=old_status,
            v21_verdict='not_converted; human classification in PLANNING_V21_AUDIT.md',human_review='pending'))
    base=rows[0]['input'];out,_=v21.parse_output(base['output'])
    correction=v21.correction_payload(out,[v21.issue('x','semantic','','',out.selections[0].slot_id)],base['context'])
    result=dict(version='planning-v21-offline-1',date='2026-11-09',dataset_version=dataset['version'],
        human_label_review='pending',paid_requests=0,paid_cost_cny=0,real_model_quality='not_evaluated',
        metric_definitions={'false_rejection':'gold awaiting_approval -> actual rejected / gold awaiting_approval',
            'false_gate_release':'gold rejected or needs_review -> actual awaiting_approval / gold rejected or needs_review; still NOT automatic publication',
            'hard_detection_miss':'gold rejected -> any non-rejected / gold rejected',
            'benign_review_rate':'gold awaiting_approval -> needs_review / gold awaiting_approval'},
        limitations=['All labels authored by Codex, human review pending; held_candidate is NOT independent trusted evaluation.',
            'Fail-closed unknown prose includes benign paraphrases; good fixture scores do not prove natural-language understanding.',
            'Scientific appropriateness and real-model generation quality are unmeasured.'],
        metrics=metrics,cases=rows,historical_v2=historical,
        context_experiment={'proxy':'existing UTF8 estimate, not actual API tokens','first_data_estimate':estimate(v21.request_data(base['context'])),
            'one_slot_repair_data_estimate':estimate(v21.request_data(base['context'],correction)),
            'all_constraints_equal':v21.request_data(base['context'])['constraints']==v21.request_data(base['context'],correction)['constraints']})
    (ROOT/'PLANNING_V21_EVAL.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'metrics':metrics,'context_experiment':result['context_experiment']},ensure_ascii=False))


if __name__=='__main__':run()
