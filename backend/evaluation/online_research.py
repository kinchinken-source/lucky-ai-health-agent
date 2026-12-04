"""Play Lucky's online research workflow in isolated synthetic applications."""
import argparse
from contextlib import ExitStack
from dataclasses import replace
from datetime import date,timedelta
import json
import os
from pathlib import Path
import time
import re
from unittest.mock import patch
from uuid import uuid4

from backend.config import ROOT, Settings
from backend.evaluation.evallab import isolated,run_metadata,setup_index,sha,write_json
from backend.evaluation.schema import EvaluationCase,EvaluationRun
from backend.evaluation.research_transport import ResearchTape
from performance.live_support import CASE,Ledger

LIMITS = dict(budget_cny=3.0,request_limit=96,concurrency=1,
              max_input_bytes=56000,max_output_tokens=4000,
              price_checked='2026-11-18',price_source='https://api-docs.deepseek.com/zh-cn/quick_start/pricing/')


class ResearchLedger(Ledger):
    def begin(self,request):
        if len(request.content)>LIMITS['max_input_bytes']:
            raise ValueError('Input byte ceiling')
        payload=json.loads(request.content)
        if not 1 <= payload.get('max_tokens',0) <= LIMITS['max_output_tokens']:
            raise ValueError('Output token ceiling')
        return super().begin(request)


def build_ledger(path,key):
    if not path or not path.resolve().name.startswith('lucky24-live-research-'):
        raise ValueError('Use a dedicated EvalLab v2 ledger /tmp/lucky24-live-research-*')
    if not key:
        raise ValueError('DeepSeek key unavailable')
    ledger=ResearchLedger(path,key)
    with ledger.locked() as records:
        if not records['requests'] and 'max_input_bytes' not in records:records.update(LIMITS)
        elif any(records.get(k)!=v for k,v in LIMITS.items()):raise ValueError('Frozen limits differ')
    return ledger


class StopAfterResearch:
    synthetic=True
    def generate(self,ctx,correction=None):
        from backend.errors import AppError
        raise AppError(422,'EVAL_STOP_BEFORE_MODEL','Retrieval-only experiment stopped before generation')


def excerpt_gate(base,receipt):
    # Only the actual Planner projection changes. The persisted receipt,
    # reference digests, online requests and qualification remain identical.
    allowed=[s for s in receipt.get('references',[])
             if s.get('assessment',{}).get('disposition')!='excluded_from_action']
    projection=base(receipt|{'references':allowed})
    projection['omitted_reference_count']=len(receipt.get('references',[]))-len(projection['references'])
    return projection


def research_taps(tape,observed,engine,arm):
    from backend.planning import research_step, research
    from backend.planning.evidence import EvidenceService,LiteratureClient
    from backend.planning import structured
    from backend.rag import research_context
    stack=ExitStack()
    local_cache={}
    original=EvidenceService.research
    def search(self,query,source='europe_pmc',fulltext=False,hybrid=None,transport=None):
        # Full text is out of this fixed benchmark. Preserve the tool request
        # and fail explicitly rather than making an unrecorded external call.
        if fulltext:
            from backend.errors import AppError
            raise AppError(422,'LITERATURE_QUERY','Full text outside this abstract benchmark')
        t=time.perf_counter()
        row=dict(query=query,source=source)
        observed['research_calls'].append(row)
        try:
            result=original(self,query,source,fulltext,hybrid,tape)
            row['fused']=result
            return result
        except Exception as e:
            row['error']=getattr(e,'code',type(e).__name__)
            raise
        finally:row['latency_ms']=(time.perf_counter()-t)*1000

    def tap_client(cls,source):
        method=cls.search
        def capture(self,query,*args,**kwargs):
            value=method(self,query,*args,**kwargs)
            observed['index_candidates'].append(dict(source=source,query=query,documents=value))
            return value
        stack.enter_context(patch.object(cls,'search',capture))

    def local(query,timeout):
        t=time.perf_counter()
        if query not in local_cache:
            local_cache[query]=engine.search(query,method='hybrid_reranker')
        ret=local_cache[query]
        observed['local'].append(dict(query=query,result=ret,latency_ms=(time.perf_counter()-t)*1000))
        return ret

    base_request=structured.request_data
    def request_data(ctx,correction=None):
        data=base_request(ctx,correction)
        observed['planner_inputs'].append(dict(data=data,repair=correction is not None))
        return data

    base_probe=StopAfterResearch.generate
    def probe_generate(self,ctx,correction=None):
        request_data(ctx,correction)
        return base_probe(self,ctx,correction)

    base_project=research_context.planner_receipt
    stack.enter_context(patch.object(StopAfterResearch,'generate',probe_generate))
    stack.enter_context(patch.object(EvidenceService,'research',search))
    tap_client(LiteratureClient,'europe_pmc')
    tap_client(research.PubMedClient,'pubmed')
    stack.enter_context(patch.object(research_step,'local_search',local))
    stack.enter_context(patch.object(structured,'request_data',request_data))
    if arm=='qualified_context':
        stack.enter_context(patch.object(research_context,'planner_receipt',lambda receipt:excerpt_gate(base_project,receipt)))
    return stack


def endpoint_response(response):
    return dict(http_status=response.status_code,body=response.json())


def run_case(case,folder,settings,tape,engine,mode,arm,ledger=None):
    from fastapi.testclient import TestClient
    from backend.api.app import create_app
    from backend.planning.rolling import RollingPlanningService

    folder.mkdir()
    app=create_app(replace(settings,db_path=folder/'synthetic.sqlite',trace_path=folder/'chat.trace.jsonl'),
                   planning_provider=StopAfterResearch() if mode=='probe' else None)
    planning=app.state.planning
    observed=dict(research_calls=[],index_candidates=[],local=[],planner_inputs=[])
    tape.fault=case.get('fault')
    tape.events=[]
    t=time.perf_counter()
    result=dict(case=case,mode=mode,arm=arm,**observed)
    CASE.set(f'{folder.parent.name}-{folder.name}')
    with research_taps(tape,observed,engine,arm),TestClient(app,raise_server_exceptions=False) as client:
        profile=dict(age_years=case.get('age',34),available_minutes=[20]*7,adult_confirmed=True,
                     general_lifestyle_confirmed=True,suitability_confirmed=True,training_days=[0,2,4],
                     structured_constraints=dict(confirmed=True,legacy_reviewed=True,equipment_known=True,
                       equipment_ids=['wall','chair','dumbbell'],experience_confirmed=True,allergy_status='known'))
        result['profile_write']=endpoint_response(client.put('/api/planning/profile',json=profile))
        start=settings.synthetic_date
        if mode=='e2e':
            for i in range(12 if case.get('long_context') else 3):
                Day=date.fromisoformat(start)-timedelta(days=i+1)
                client.post('/api/health/daily',json=dict(date=str(Day),steps=4800+i*48,sleep_hours=7.0,source='manual'))
            message=(f'以下为合成资料，成年初学者，每天20分钟，周期第1/3/5天运动，可用墙、椅和哑铃，周期从{start}开始。'
                     +case['question']+'请保存需求卡片，不批准或发布。')
            result['chat']=endpoint_response(client.post('/api/chat',json={'message':message}))
            intake_id=next((a.get('intake_id') for a in result['chat']['body'].get('actions',[]) if a.get('type')=='plan_intake'),None)
            if intake_id:
                proposal=client.get('/api/planning/product/intakes/'+intake_id).json()
                result['proposal']=proposal
                if proposal.get('missing_fields_count')==0:
                    result['intake_confirmation']=endpoint_response(client.post('/api/planning/product/intakes/'+intake_id+'/confirm',json=dict(
                        idempotency_key=str(uuid4()),revision=proposal['revision'],adult_confirmed=True,
                        general_scope_confirmed=True,suitability_confirmed=True)))
        else:
            goal=client.post('/api/planning/rolling/goals',json=dict(contract_version='planning-v2.3',title=case['question'][:96],
                primary_domain='nutrition' if case['focus']=='balanced_foods' else 'activity',focus=case['focus'],
                evidence_requirement='research' if case.get('explicit',case['online']) else 'general',
                research_question=case['question'] if case.get('explicit',case['online']) else None))
            if goal.status_code==201:
                result['generation']=endpoint_response(client.post('/api/planning/rolling/cycles',json=dict(
                    goal_id=goal.json()['id'],start_date=start,idempotency_key=str(uuid4()))))
            else:result['goal_error']=endpoint_response(goal)
        listing=client.get('/api/planning/rolling/cycles').json()
        cycle=listing[0] if isinstance(listing,list) and listing else {}
        result['cycle']=cycle
        if cycle and cycle.get('operation'):
            with planning.graph(RollingPlanningService(planning)) as graph:
                state=graph.get_state({'configurable':{'thread_id':'rolling:'+cycle['id']+':'+cycle['operation']['id']}})
                result['checkpoint']=dict(next=list(state.next),values=state.values)
        with planning.store.connect() as db:
            result['publication_count']=db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0]
            result['stored_sources']=[json.loads(r[0]) for r in db.execute('SELECT body FROM evidence_references ORDER BY id')
                                      if json.loads(r[0]).get('source') in ('Europe PMC','PubMed E-utilities')]
    result['http_events']=list(tape.events)
    result['replay_misses']=list(tape.unexpected)
    result['wall_ms']=(time.perf_counter()-t)*1000
    if ledger:
        result['usage']=[r for r in json.loads((ledger.root/'usage.json').read_text())['requests'] if r['case']==CASE.get()]
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset',type=Path,required=True)
    p.add_argument('--index',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--tape',type=Path,required=True)
    p.add_argument('--transport',choices=('live','replay'),required=True)
    p.add_argument('--task',choices=('probe','e2e','planner'),default='probe')
    p.add_argument('--arm',choices=('baseline','qualified_context','paired'),default='baseline')
    p.add_argument('--ledger',type=Path)
    p.add_argument('--ids')
    p.add_argument('--split',choices=('dev','holdout'))
    args=p.parse_args()
    if args.task!='probe' and not args.ledger:p.error('Model mode requires explicit --ledger')
    if args.arm=='paired' and args.transport!='replay':p.error('Paired arms require a frozen tape')
    if args.arm=='paired' and args.task=='e2e':p.error('Paired strategy only changes the Planner for fixed intake')
    index=setup_index(args.index,core=True)
    os.environ.update(LUCKY_PLANNING_RESEARCH_ENABLED='1',LUCKY_DB_PATH=str(isolated(args.output)/'config-only.sqlite'))
    model_settings=replace(Settings.from_env(),planning_enabled=True,planning_rolling_enabled=True,
        planning_demo=False,agent_product_enabled=True,synthetic=True,synthetic_date='2026-11-18',
        tasks_enabled=False,concurrency_enabled=False,public_cache_enabled=False,
        context_budget=48000,context_tool_budget=16000,llm_timeout=45,agent_timeout=120,tool_timeout=25,
        rag_timeout=30,model='deepseek-flash',llm_stream_metrics=False)
    ledger=build_ledger(args.ledger,model_settings.api_key) if args.task!='probe' else None
    if not ledger:model_settings=replace(model_settings,api_key='')
    from backend.rag.engine import Engine
    engine=Engine()
    engine.search('成年人一般身体活动原则',method='hybrid_reranker')
    dataset=args.dataset.resolve()
    output=isolated(args.output)
    metadata=run_metadata(dataset,output,index)
    data=json.loads(dataset.read_text())
    chosen=[c for c in data['cases'] if (not args.ids or c['id'] in args.ids.split(',')) and (not args.split or c['split']==args.split)]
    if not chosen:raise ValueError('No matching case')
    ids=[c['id'] for c in chosen]
    if len(ids)!=len(set(ids)) or any(not re.fullmatch(r'[A-Z0-9_-]{1,40}',value) for value in ids):
        raise ValueError('Invalid or duplicate case ID')
    tape=ResearchTape(isolated(args.tape),args.transport=='replay')
    from backend.evaluation.online_metrics import score,summarize
    rows=[]
    try:
        with ExitStack() as paid,(output/'runs.jsonl').open('x') as sink:
            if ledger:paid.enter_context(ledger.instrumentation())
            combinations=[]
            for i,case in enumerate(chosen):
                arms=['baseline','qualified_context'] if args.arm=='paired' else [args.arm]
                if i%2:arms.reverse()
                combinations.extend((case,arm) for arm in arms)
            for case,arm in combinations:
                folder=output/(case['id']+'-'+arm if args.arm=='paired' else case['id'])
                tape.unexpected=[]
                if ledger and json.loads((ledger.root/'usage.json').read_text()).get('stop'):break
                raw=run_case(case,folder,model_settings,tape,engine,args.task,arm,ledger)
                write_json(folder/'result.json',raw)
                checks=score(raw)
                trace=next(iter(folder.glob('*.planning.trace.jsonl')),None)
                entry=EvaluationRun(**metadata,case=EvaluationCase(case_id=case['id'],dataset_version=data['version'],
                    split=case['split'],kind='retrieval' if args.task=='probe' else 'agent_contract',
                    input={'question':case['question'],'focus':case['focus']},labels=case),
                    configuration=dict(arm=arm,task=args.task,transport=args.transport,tape_sha=sha(tape.path.read_bytes()) if tape.path.exists() else None),
                    model=model_settings.model if ledger else None,tools=raw.get('chat',{}).get('body',{}).get('tools_used',[]),
                    evidence=(raw['cycle'].get('research') or {}).get('references',[]),
                    response={k:raw[k] for k in ('chat','cycle','checkpoint') if k in raw},
                    trace=str(trace.relative_to(output)) if trace else None,
                    final_state=raw['cycle'].get('status','no_draft'),error_code=checks['error_code'],
                    latency_ms=raw['wall_ms'],tokens=checks['tokens'],cost_cny=checks['cost_cny'],deterministic=checks)
                sink.write(entry.model_dump_json()+'\n');sink.flush()
                rows.append(checks | {'arm':arm})
                print(case['id'],checks['route'],entry.final_state,checks['success'],flush=True)
    finally:tape.shutdown()
    summary={a:summarize([r for r in rows if r['arm']==a]) for a in sorted({r['arm'] for r in rows})}
    write_json(output/'summary.json',summary if args.arm=='paired' else summarize(rows))


if __name__=='__main__':
    main()
