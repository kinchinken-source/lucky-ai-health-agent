"""Offline export of frozen synthetic V2 artifacts; no DB, SDK or network calls.

Historical service decisions and current-code replay are intentionally separate.
This is evidence packaging, not an independent scientific quality evaluator.
"""
import json
import statistics
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from decimal import Decimal
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from backend.planning.contract import parse,validate,ContractError
from scripts.acceptance.live_v1 import save

OUT=ROOT/'artifacts/live-model-v2'
LIVE=OUT/'live'
CASE_IDS=['T1','T1_RESUME','T1_RESUME2','E2E','T2','T4','E2E_T4',
          'T2_RESUME','C_TARGET','C_REGEN','N1','A1','T2_RESUME_local_environment_failure']


def analyze(raw,context,strict=True):
    result=dict(json_parseable=False,schema_valid=False,contract_valid=False,errors=[],
                evidence_level='offline replay on final validator; NOT original service decision')
    try:obj=json.loads(raw);result['json_parseable']=True
    except (ValueError,TypeError):obj=None
    try:
        draft,repairs=parse(raw);result.update(schema_valid=True,format_repairs=repairs)
        result.update(day_minutes=[sum(i.minutes for i in d.items) for d in draft.days],
                      weekly_outline_count=len(draft.weekly_outline),expected_weeks=context['goal']['weeks'])
        known={e['id']:e for e in context['evidence']}
        items=[i for d in draft.days for i in d.items]
        result['all_citation_ids_in_retrieval']=all(e in known for i in items for e in i.evidence_ids)
        result['all_principles_exact']=all(i.principle and any(i.principle==known[e]['text'] for e in i.evidence_ids if e in known) for i in items)
        validate(draft,context['profile'],context['evidence'],context['goal'],context.get('skeleton') if strict else None,strict)
        result['contract_valid']=True
    except ContractError as exc:result['errors']=exc.errors
    result['semantic_quality_not_proved']=True
    return result


def main():
    ledger=json.loads((LIVE/'usage.json').read_text())
    assert ledger['stopped']=='PLANNED_SUITE_COMPLETE' and len(ledger['requests'])==15
    cases=[dict(json.loads((LIVE/(name+'.json')).read_text()),artifact_name=name+'.json') for name in CASE_IDS]
    records=[]
    for row in ledger['requests']:
        req=json.loads((LIVE/f"request-{row['sequence']:02}.json").read_text())
        payload=json.loads(req['parameters']['messages'][1]['content'])
        case=next(c for c in cases if c['id']==row['case_id'])
        attempts=(case.get('plan') or {}).get('attempts',[])
        matched=[a for a in attempts if a.get('raw_output')==row['raw_structured_output']]
        historical=matched[0]['status'] if matched else case.get('status') if row['case_id'].startswith('C_') else 'unknown'
        revision='c345f02' if row['sequence']<=2 else 'ffa6245' if row['sequence']<=4 else '7b31274' if row['sequence']<=8 else 'dd7ed00'
        records.append(dict(sequence=row['sequence'],case_id=row['case_id'],business_revision=revision,
            result_origin='real_deepseek_api',request=req,
            response_metadata={k:v for k,v in row.items() if k!='raw_structured_output'},
            raw_structured_output=row['raw_structured_output'],historical_service_decision=historical,
            historical_errors=matched[0]['errors'] if matched else case.get('errors',[]),
            final_validator_replay=analyze(row['raw_structured_output'],payload['data'])))
    old=json.loads((ROOT/'LIVE_MODEL_CASES.json').read_text())
    replay=[dict(v1_request=r['sequence'],analysis=analyze(r['raw_structured_output'],
                json.loads(r['request']['messages'][1]['content'])['data'],False)) for r in old['real_requests']]
    tree=ET.parse(OUT/'backend-final4.xml');suites=tree.findall('.//testsuite')
    tests={k:sum(int(s.attrib[k]) for s in suites) for k in ('tests','failures','errors','skipped')}
    tests['seconds']=sum(float(s.attrib['time']) for s in suites)
    assert tests['tests']==332 and tests['failures']==tests['errors']==0
    metrics={k:sum(r['final_validator_replay'][k] for r in records) for k in ('json_parseable','schema_valid','contract_valid')}
    metrics.update(request_denominator=len(records),historical_service_accepted=sum(r['historical_service_decision']=='accepted' for r in records),
                   final_code_actual_requests=[r['sequence'] for r in records if r['business_revision']=='dd7ed00'],
                   final_code_service_accepted=[r['sequence'] for r in records if r['business_revision']=='dd7ed00' and r['historical_service_decision']=='accepted'])
    artifact=dict(version='live-model-v2',baseline='139a898',final_business_commit='dd7ed00',
        synthetic=True,stop_reason=ledger['stopped'],overall_verdict='PARTIAL_ACCEPTANCE_WITH_REAL_E2E',
        human_scientific_review={'status':'pending','reviewer':None},cases=cases,real_requests=records,
        v1_immutable_replay=replay,mechanical_metrics=metrics,
        rule_counts_final_offline_replay=dict(Counter(e['rule'] for r in records for e in r['final_validator_replay']['errors'])),
        tests={'backend':tests,'frontend':{'passed':33},'browser':{'passed':12,'skipped':2,'paid_provider':False},
               'typescript_vite_build':'passed'},
        review_provenance='Codex source/response inspection, not human scientific review or blinded independent evaluation',
        scope_notes=['Real E2E via FastAPI TestClient + synthetic SQLite + independent checkpoints.',
                     'Browser planning uses DemoPlanner; chat browser tests use fake provider. No paid browser calls.',
                     'Historical decisions are not overwritten by final-code replay.',
                     'C_TARGET exceeded local context budget before HTTP; C_REGEN made one paid request and missed uncertainties.',
                     'One wrong-environment startup failed before HTTP; preserved as a zero-call local failure.',
                     'N2 optional case not run. No V3 or formal database migration.'])
    save(ROOT/'LIVE_MODEL_V2_CASES.json',artifact)
    rows=[{k:v for k,v in r.items() if k!='raw_structured_output'} for r in ledger['requests']]
    totals={k:sum(r['usage'][k] for r in rows) for k in ('prompt_tokens','completion_tokens','total_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens')}
    totals.update(provider_requests=len(rows),unknown_usage_requests=sum(r.get('usage') is None for r in rows),
                  cost_cny_estimate=sum(r['cost_cny_estimate'] for r in rows),
                  cost_cny_peak_bound=sum(r['cost_cny_peak_bound'] for r in rows),
                  latency_ms_sum=sum(r['latency_ms'] for r in rows),latency_ms_median=statistics.median(r['latency_ms'] for r in rows))
    before=json.loads((LIVE/'balance-before.json').read_text());after=json.loads((LIVE/'balance-after.json').read_text())
    delta=None
    if before['status']==after['status']=='ok':
        def cny(snapshot):return sum(Decimal(r['total_balance']) for r in snapshot['balances'] if r['currency']=='CNY')
        delta=str(cny(before)-cny(after))
    old_usage=json.loads((ROOT/'LIVE_MODEL_USAGE.json').read_text())['totals']['cost_cny_estimate']
    save(ROOT/'LIVE_MODEL_V2_USAGE.json',dict(version='live-model-v2',pricing=ledger['pricing'],
        pricing_reverified_on='2026-11-06',request_limit=16,stop_cny=2,project_authorized_cny=30,
        stopped=ledger['stopped'],requests=rows,totals=totals,
        account_observation={'metadata_queries':2,'before_status':before['status'],'after_status':after['status'],
            'before_timestamp':before['timestamp'],'after_timestamp':after['timestamp'],'observed_cny_balance_decrease':delta,
            'attribution':'Account balance delta, not per-request invoice; concurrent account activity/credits not excluded. Full balances not exported.'},
        project_cost={'v1_estimate_cny':old_usage,'v1_actual_invoice':'unknown','v1_plus_v2_estimate_cny':old_usage+totals['cost_cny_estimate'],
                      'nominal_remaining_authorization_cny':30-old_usage-totals['cost_cny_estimate'],'further_calls_authorized_this_round':False},
        runtime='existing .venv-2, Python 3.11.15; no dependency installation',
        time_note='Preserve actual UTC/Beijing request timestamps; document date follows client 2026-11-06. Synthetic logical date stays 2026-11-05.',
        privacy='No key, headers, private reasoning or full account balance. Raw content in CASES is synthetic only.'))
    print(json.dumps(dict(metrics=metrics,totals=totals,account_delta_cny=delta,backend=tests),ensure_ascii=False))


if __name__=='__main__':main()
