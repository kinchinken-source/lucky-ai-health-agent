"""Synthetic load target. Fake Provider is explicitly declared, never a fallback."""
import asyncio,os,time,json
from pathlib import Path
from backend.api.app import create_app
from backend.config import Settings
from backend.observability.performance import observe

class LatencyProvider:
    synthetic=True
    def __init__(self,delay=None):self.delay=float(os.getenv('LUCKY_FAKE_LLM_DELAY','.08')) if delay is None else delay;self.calls=0;self.faults=json.loads(os.getenv('LUCKY_FAKE_LLM_FAULTS','{}'))
    async def complete(self,messages,allow_tools):
        self.calls+=1;fault=self.faults.get(str(self.calls))
        if fault:
            from backend.errors import AppError
            if fault=='timeout':await asyncio.sleep(self.delay);raise AppError(504,'MODEL_TIMEOUT','synthetic controlled timeout')
            code=int(fault);error=AppError(503,'MODEL_UNAVAILABLE','synthetic controlled rejection');error.status_code=code;error.before_accept=True;raise error
        started=time.perf_counter();await asyncio.sleep(self.delay*.2);observe('llm.first_content',time.perf_counter()-started,detail='fake')
        await asyncio.sleep(self.delay*.8)
        if allow_tools and not any(m.get('role')=='tool' for m in messages):
            message={'role':'assistant','content':None,'tool_calls':[dict(id='health',type='function',function=dict(name='get_today_health',arguments='{}')),dict(id='pet',type='function',function=dict(name='get_pet_status',arguments='{}'))]}
        else:message={'role':'assistant','content':'合成压测：已查询记录，未记录的指标保持未知。'}
        observe('llm.complete',time.perf_counter()-started,detail='fake')
        return message,dict(prompt_tokens=120,completion_tokens=25,total_tokens=145)
    async def close(self):pass

class FixturePlanner:
    synthetic=True
    def generate(self,ctx,correction=None):
        from backend.planning.structured import request_data
        from backend.planning.rich import RichOutput,CATALOG
        data=request_data(ctx,correction);out=[]
        for s in data['slots']:
            role=s['role'].rstrip('12');available=[(k,v) for k,v in CATALOG.items() if role in v['roles'] and v['review_status']=='source_note_checked' and not set(v['equipment'])-set(data['constraints']['equipment_ids'])]
            name,entry=available[s['day']%len(available)]
            out.append(dict(slot_id=s['slot_id'],catalog_id=name,action_type=entry['action_type'],evidence_ids=entry['evidence_ids_allowed']))
        return RichOutput(selections=out),{}


def settings():
    root=Path(os.environ['LUCKY24_ROOT']).resolve()
    if root.parent!=Path('/tmp') or not root.name.startswith('lucky24-'):raise ValueError('Dedicated synthetic root required')
    return Settings(db_path=root/'synthetic.sqlite',synthetic=True,synthetic_date='2026-11-12',planning_enabled=True,planning_rolling_enabled=True,agent_product_enabled=True,
        performance_enabled=True,performance_run_id=os.getenv('LUCKY_PERFORMANCE_RUN_ID','baseline'),performance_workload=os.getenv('LUCKY_PERFORMANCE_WORKLOAD','application'),performance_path=root/'metrics.jsonl',
        db_connection_cache=os.getenv('LUCKY_DB_CONNECTION_CACHE','0')=='1',
        db_write_fairness=os.getenv('LUCKY_DB_WRITE_FAIRNESS','0')=='1',
        agent_requests_per_minute=int(os.getenv('LUCKY_AGENT_REQUESTS_PER_MINUTE','0')),
        concurrency_enabled=os.getenv('LUCKY_CONCURRENCY_ENABLED','0')=='1',public_cache_enabled=os.getenv('LUCKY_PUBLIC_CACHE_ENABLED','0')=='1',
        task_queue_size=int(os.getenv('LUCKY_TASK_QUEUE_SIZE','32')),worker_concurrency=int(os.getenv('LUCKY_WORKER_CONCURRENCY','2')),worker_lease_seconds=float(os.getenv('LUCKY_WORKER_LEASE_SECONDS','15')),
        db_wal=os.getenv('LUCKY_DB_WAL','0')=='1',db_batch_reads=os.getenv('LUCKY_DB_BATCH_READS','0')=='1',tasks_enabled=os.getenv('LUCKY_TASKS_ENABLED','0')=='1',context_budget=32000)

app=create_app(settings(),LatencyProvider(),FixturePlanner())
