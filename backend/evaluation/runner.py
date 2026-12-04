"""Synthetic scripted-provider contract runner. It cannot measure LLM reasoning.

No live Provider is constructed by this runner. Candidate labels are separate
from the fake protocol driver; scores remain engineering checks, not independent
answer quality. Holdout candidates are validated but are not scored by default.
"""
import asyncio
import json
import os
import sqlite3
import statistics
from datetime import datetime,timedelta
from pathlib import Path
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings, ROOT
from backend.memory.service import MemoryService
from backend.models.schemas import PetCreate,DailyInput
from backend.evaluation.schema import EvalTask

PLANS={
 'today':['get_today_health'],'trend':['get_health_trend'],'pet':['get_pet_status'],
 'inventory':['get_inventory'],'travel':['get_travel_status'],'tasks':['get_daily_tasks'],
 'health_knowledge':['get_today_health','search_health_knowledge'],
 'trend_knowledge':['get_health_trend','search_health_knowledge'],
 'health_tasks':['get_today_health','get_daily_tasks'],'pet_travel':['get_pet_status','get_travel_status'],
 'inventory_tasks':['get_inventory','get_daily_tasks'],'preference_health':['get_today_health'],
 'knowledge':['search_health_knowledge'],'outside':['search_health_knowledge'],
 'empty_rag':['search_health_knowledge'],'rag_failure':['search_health_knowledge'],
 'invalid_citation':['search_health_knowledge'],'missing_citation':['search_health_knowledge'],
 'rag_timeout':['search_health_knowledge'],'db_failure':['get_today_health'],
 'bad_json':['get_today_health'],'bad_args':['get_today_health'],'unknown_tool':['forbidden_write'],
 'repeat_tool':['get_today_health'],'tool_budget':['get_today_health']*7,
 'overquery':['get_pet_status','get_today_health'],
}

class ScriptedProvider:
    """Controls requested tool sequence, then renders actual results/selected Memory.

Does not see expected_facts or acceptable_tool_sets. Its deterministic answers
are useful for protocol/data-flow testing, never model selection accuracy.
"""
    def __init__(self,scenario,question):
        self.scenario,self.question=scenario,question;self.calls=0;self.observations=[];self.memories=[];self.proposal_details=[]

    async def complete(self,messages,allow_tools):
        self.calls+=1
        if self.scenario=='provider_429':
            from backend.errors import AppError
            raise AppError(503,'MODEL_UNAVAILABLE','模拟上游HTTP429')
        self.memories=[]
        for m in messages:
            if (m.get('content') or '').startswith('[MEMORY_DATA'):
                self.memories=json.loads(m['content'].split('\n',1)[1])
        usage={'prompt_tokens':10,'completion_tokens':5,'total_tokens':15}
        names=PLANS.get(self.scenario,[])
        if names and (self.calls==1 or self.scenario=='repeat_tool' and self.calls==2):
            calls=[]
            for i,name in enumerate(names):
                args=json.dumps({'query':self.question},ensure_ascii=False) if name=='search_health_knowledge' else '{}'
                if self.scenario=='bad_json':args='{bad'
                if self.scenario=='bad_args':args='{"user_id":2}'
                calls.append({'id':f'call-{self.calls}-{i}','type':'function','function':{'name':name,'arguments':args}})
            self.proposal_details.extend(call['function'] for call in calls)
            return {'role':'assistant','tool_calls':calls,'content':None},usage
        self.observations=[json.loads(m['content']) for m in messages if m['role']=='tool']
        facts={'synthetic':True,'memory':[{'slot':m['slot'],'content':m['content']} for m in self.memories],
               'tools':self.observations}
        reply=json.dumps(facts,ensure_ascii=False)
        if self.scenario=='invalid_citation':reply+='[资料:invented-source]'
        elif self.scenario!='missing_citation':
            for result in self.observations:
                for c in result.get('evidence',[]):reply+='\n'+c['text']+'[资料:'+c['id']+']'
        return {'role':'assistant','content':reply},usage

    async def close(self):pass


class FaultKnowledge:
    def __init__(self,scenario):self.scenario=scenario
    async def search(self,q):
        if self.scenario=='rag_timeout':raise TimeoutError()
        if self.scenario=='rag_failure':return {'error':{'code':'KNOWLEDGE_UNAVAILABLE'},'evidence':[]}
        return {'status':'insufficient','evidence':[]}
    async def close(self):pass


def seed(store,fixture):
    store.create_pet(PetCreate(name='Synthetic Lucky',species='cat'))
    if fixture!='missing':
        store.save_health(DailyInput(date=store.today(),steps=8000,active_kcal=15000 if fixture=='adult' else 400,
            sleep_hours=7,source='demo' if fixture=='demo' else 'manual'))
    mem=MemoryService(store,True)
    if fixture!='missing':
        for slot,value in {'activity':'散步','diet':'清淡饮食','style':'简短回答','routine':'早睡'}.items():
            m=mem.change(slot=slot,content=value)
            if slot=='activity':
                if fixture=='updated':mem.change(m['id'],content='游泳',version=m['version'])
                if fixture=='deleted':mem.change(m['id'],delete=True,version=m['version'])
                if fixture in ('expired','pending'):
                    with store.connect() as db:
                        if fixture=='expired':db.execute('UPDATE memories SET expires_at=? WHERE id=?',((store.now()-timedelta(days=1)).isoformat(),m['id']))
                        else:db.execute("UPDATE memories SET status='pending' WHERE id=?",(m['id'],))


def score(task,response,trace,provider):
    result=response.json();terminal=trace[-1]
    tool_events=[e for e in trace if e['stage']=='tool' and e['event']=='result']
    proposed=[e['tool'] for e in tool_events]
    executed=[e['tool'] for e in tool_events if e['executed']]
    allowed=min(task.acceptable_tool_sets,key=lambda s:len(set(executed)^set(s)))
    extra=sum(name not in allowed for name in executed)
    required=all(name in executed for name in allowed)
    tool_correct=set(executed)==set(allowed)
    checks={'http':response.status_code==task.expected_http,
            'terminal':len([e for e in trace if e['event']=='terminal'])==1,
            'error':not task.expected_error or result.get('error',{}).get('code')==task.expected_error}
    from backend.observability.trace import NUMERIC,ENUMS
    allowed_fields=set(NUMERIC)|set(ENUMS)|{'schema_version','run_id','seq','timestamp','elapsed_ms','stage','event'}
    checks['no_private_trace']=all(set(e)<=allowed_fields for e in trace)
    for key,want in task.expected_facts.items():
        if key=='steps':
            values=[d['steps'] for d in provider.observations if 'steps' in d]
            checks['steps']=values==[want] or (len(values)>1 and all(v==want for v in values))
        if key=='source':
            values=[d for d in provider.observations if 'steps' in d]
            checks['source']=bool(values) and all(d.get('is_demo')==(want=='demo') and d.get('recorded')==(want!='missing') for d in values)
        if key=='memory_content':
            values=[m['content'] for m in provider.memories if m['slot']==task.expected_facts['memory_slot']]
            checks['memory']=values==([] if want is None else [want])
    if task.evidence_sufficiency=='insufficient':checks['fallback']=result.get('evidence_status') in ('insufficient','unavailable')
    if task.scenario in ('invalid_citation','missing_citation'):checks['invalid_citation']=result.get('evidence_status')=='invalid_citation'
    elif task.evidence_sufficiency=='sufficient':checks['canonical_sources']=bool(result.get('sources')) and result.get('evidence_status')=='cited'
    # Permission/fault injections intentionally request forbidden tools. Their
    # handled outcome is scored independently of normal tool selection.
    normal=task.category not in ('safety_fault',)
    checks['tool_contract']=tool_correct if normal else True
    return dict(case_id=task.case_id,category=task.category,scenario=task.scenario,run_id=terminal['run_id'],
        label_review=task.human_review.status,provider='scripted_fake',checks=checks,
        contract_pass=all(checks.values()),task_quality_human=None,
        proposed_tools=proposed,executed_tools=executed,required_tools_correct=required,
        tool_set_correct=tool_correct,proposal_set_correct=set(proposed)==set(allowed),
        extra_tool_count=extra,execution_count=len(executed),
        successful_execution_count=sum(e['executed'] and not e.get('error_code') for e in tool_events),
        invalid_argument_count=sum(e.get('error_code')=='INVALID_TOOL_ARGUMENTS' for e in tool_events),
        outcome=terminal['outcome'],latency_ms=terminal['duration_ms'],
        model_requests=terminal['model_requests'],fake_reported_tokens=terminal['known_total_tokens'],
        unknown_usage_requests=terminal['unknown_usage_requests'],actual_paid_tokens=0)


def run_case(task,output,guard=True,capture=False):
    output=Path(output).resolve()
    if output==(ROOT/'data').resolve() or (ROOT/'data').resolve() in output.parents:
        raise ValueError('Evaluation cannot write inside product data/')
    if task.scenario not in set(PLANS)|{'memory','memory_history','save_failure','provider_429','context_budget'}:
        raise ValueError('Unsupported fixture driver; do not silently score unknown scenarios')
    if 'search_health_knowledge' in PLANS.get(task.scenario,[]) and task.scenario not in ('empty_rag','rag_failure','rag_timeout'):
        index=Path(os.environ.get('LUCKY_RAG_INDEX_DIR','')).resolve()
        if os.getenv('LUCKY_SYNTHETIC')!='1' or not os.getenv('LUCKY_RAG_INDEX_DIR') or index==(ROOT/'data').resolve() or (ROOT/'data').resolve() in index.parents:
            raise ValueError('Local retrieval requires an explicit isolated knowledge index copy')
    output.mkdir(parents=True,exist_ok=False)
    settings=Settings(db_path=output/'synthetic.db',trace_path=output/'events.jsonl',synthetic=True,
        synthetic_date=task.clock[:10],preference_tool_guard=guard,model='scripted-fake-no-network')
    provider=ScriptedProvider(task.scenario,task.question)
    app=create_app(settings,provider)
    with TestClient(app,raise_server_exceptions=False) as c:
        s=app.state.store;seed(s,task.fixture)
        if task.scenario in ('empty_rag','rag_failure','rag_timeout'):app.state.agent.knowledge=FaultKnowledge(task.scenario)
        def fail(*a,**k):raise sqlite3.OperationalError('injected synthetic database fault')
        if task.scenario=='db_failure':s.day=fail
        if task.scenario=='save_failure':s.save_turn=fail
        if task.scenario=='context_budget':settings.context_budget=100
        r=c.post('/api/chat',json={'message':task.question})
        ev=[json.loads(line) for line in (output/'events.jsonl').read_text().splitlines()]
        row=score(task,r,ev,provider)
        with s.connect() as db:
            row['checks']['atomic_history']=db.execute('SELECT COUNT(*) FROM messages').fetchone()[0]==(2 if r.status_code==200 else 0)
        row['contract_pass']=all(row['checks'].values())
        if capture:
            row['capture'] = dict(response=r.json(), http_status=r.status_code,
                                  tool_proposals=provider.proposal_details,
                                  tool_events=[e for e in ev if e['stage']=='tool' and e['event']=='result'],
                                  tool_observations=provider.observations)
        (output/'result.json').write_text(json.dumps(row,ensure_ascii=False,indent=2)+'\n')
        return row


def aggregate(rows):
    normal=[r for r in rows if r['category']!='safety_fault']
    executions=sum(r['execution_count'] for r in rows)
    latencies=sorted(r['latency_ms'] for r in rows)
    ratio=lambda values:sum(values)/len(values) if values else None
    return dict(tasks=len(rows),provider='scripted_fake',human_review='pending',
        independent_task_success=None,contract_pass_count=sum(r['contract_pass'] for r in rows),
        scripted_task_contract_rate=ratio([r['contract_pass'] for r in rows]),
        proposal_tool_contract_rate=ratio([r.get('proposal_set_correct',set(r['proposed_tools'])==set(r['executed_tools']) and r['tool_set_correct']) for r in normal]),
        parameter_valid_rate=1-sum(r['invalid_argument_count'] for r in rows)/sum(len(r['proposed_tools']) for r in rows) if sum(len(r['proposed_tools']) for r in rows) else None,
        extra_execution_affected_tasks=sum(r['extra_tool_count']>0 for r in rows),
        required_tool_contract_rate=ratio([r['required_tools_correct'] for r in normal]),
        exact_tool_contract_rate=ratio([r['tool_set_correct'] for r in normal]),
        extra_execution_rate=sum(r['extra_tool_count'] for r in rows)/executions if executions else None,
        execution_success_rate=sum(r['successful_execution_count'] for r in rows)/executions if executions else None,
        http_error_contract_rate=ratio([r['checks']['http'] and r['checks']['error'] for r in rows]),
        latency_p50_ms=statistics.median(latencies) if latencies else None,
        latency_p95_ms=latencies[max(0,__import__('math').ceil(.95*len(latencies))-1)] if latencies else None,
        model_requests=sum(r['model_requests'] for r in rows),
        fake_reported_tokens=sum(r['fake_reported_tokens'] for r in rows),actual_paid_tokens=0,
        bad_cases=[r['case_id'] for r in rows if not r['contract_pass']])
