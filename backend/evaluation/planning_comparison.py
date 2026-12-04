"""A/B/C harness ablation with a shared scripted Provider and bounded real tool execution.

This measures orchestration contracts, not LLM intelligence or planning quality.
C has two independent Agent instances; research never receives personal health data.
"""
import asyncio
import json
import time
from backend.agent.runtime import Agent
from backend.config import Settings
from backend.rag.corpus import load_chunks
from backend.rag.hybrid import bm25


class SharedBudget:
    def __init__(self,limit=4):self.limit=limit;self.used=0
    def charge(self):
        if self.used>=self.limit:raise RuntimeError('Shared model budget exceeded')
        self.used+=1


class ContractModel:
    """Same model and behavior across arms; role changes only requested tool scope."""
    def __init__(self,budget,names,upstream=None):
        self.budget,self.names,self.upstream=budget,names,upstream
        self.calls=0;self.contexts=[];self.final=None
    async def complete(self,messages,allow_tools):
        self.budget.charge();self.calls+=1;self.contexts.append(json.loads(json.dumps(messages)))
        if self.calls==1:
            calls=[{'id':f'tool-{i}','type':'function','function':{'name':name,'arguments':json.dumps({'query':'身体活动'} if name=='search_health_knowledge' else {})}} for i,name in enumerate(self.names)]
            return {'role':'assistant','content':None,'tool_calls':calls},{}
        results=[json.loads(m['content']) for m in messages if m['role']=='tool']
        result={};evidence=[]
        for r in results:
            if 'steps' in r:result['steps']=r['steps']
            evidence.extend(r.get('evidence',[]))
        result['evidence_ids']=[c['id'] for c in evidence]
        result['uncertain']=any('error' in r for r in results) or bool(self.upstream and self.upstream.get('uncertain'))
        if self.upstream:result['evidence_ids']=self.upstream['evidence_ids']
        self.final=result
        text='Synthetic contract output: '+json.dumps(result,ensure_ascii=False)
        if evidence:text+=' [资料:'+evidence[0]['id']+']'
        return {'role':'assistant','content':text},{}


class LocalEvidence:
    def __init__(self,fail=False):self.fail=fail
    async def search(self,query):
        if self.fail:return {'evidence':[],'error':{'code':'KNOWLEDGE_UNAVAILABLE','message':'synthetic fault'}}
        return {'evidence':bm25(query,load_chunks()[0])[:2]}


class ExperimentAgent(Agent):
    """Real runtime plus a narrow role permission boundary and measured prefetch cache."""
    def __init__(self,*args,allowed,**kwargs):
        super().__init__(*args,**kwargs);self.allowed=set(allowed);self.executions=[];self.prefetched={}
    async def tool(self,name,raw):
        if name not in self.allowed:return {'error':{'code':'UNKNOWN_TOOL','message':'role boundary'}}
        key=(name,raw)
        if key in self.prefetched:return self.prefetched[key]
        self.executions.append(name)
        return await super().tool(name,raw)
    async def prefetch(self):
        names=sorted(self.allowed)
        keys=[(n,json.dumps({'query':'身体活动'} if n=='search_health_knowledge' else {})) for n in names]
        results=await asyncio.gather(*(self.tool(*k) for k in keys))
        self.prefetched=dict(zip(keys,results))


async def compare(store,arm,fail=False):
    budget=SharedBudget(4);settings=Settings(db_path=store.path,synthetic=True,memory_enabled=False)
    names=['get_today_health','search_health_knowledge'];agents=[];models=[];started=time.perf_counter()
    def make(scope,upstream=None):
        model=ContractModel(budget,scope,upstream)
        a=ExperimentAgent(store,settings,model,LocalEvidence(fail),allowed=scope)
        agents.append(a);models.append(model);return a
    if arm in ('A','B'):
        agent=make(names)
        if arm=='B':await agent.prefetch()
        await agent.run('synthetic：查询今日记录并找一般身体活动资料。',[])
        final=models[-1].final
    elif arm=='C':
        research=make(['search_health_knowledge'])
        await research.run('synthetic：仅研究一般身体活动资料。',[])
        research_result=models[0].final or {'evidence_ids':[],'uncertain':True}
        planner=make(['get_today_health'],research_result)
        await planner.run('synthetic：结合一般资料解释今天的记录，不发布计划。',[
            {'role':'user','content':'RESEARCH_DATA: '+json.dumps(research_result)}])
        final=models[-1].final
    else:raise ValueError('Unknown arm')
    # Deterministic controlled review; no write tools or automatic publication.
    approved_for_preview=bool(final and final.get('evidence_ids') and not final['uncertain'])
    executions=[n for a in agents for n in a.executions]
    return {'arm':arm,'scenario':'rag_failure' if fail else 'normal','model':'scripted-contract-v1',
        'model_request_cap':4,'model_requests':budget.used,'executions':executions,
        'duplicate_tool_executions':len(executions)-len(set(executions)),
        'evidence_ids':final.get('evidence_ids',[]),'observed_steps':final.get('steps'),
        'preview_allowed':approved_for_preview,'uncertain':final['uncertain'],
        'research_health_isolated':not any('"steps"' in m['content'] for c in models[0].contexts for m in c if isinstance(m.get('content'),str)) if arm=='C' else None,
        'latency_ms':round((time.perf_counter()-started)*1000,3),'actual_tokens':None,'paid_requests':0,
        'quality_claim':'engineering contract only; fake model decisions are scripted'}
