"""Bounded metadata metrics, shared context with the existing Harness spans."""
from collections import defaultdict,deque
from contextvars import ContextVar
from contextlib import contextmanager
from math import ceil
import json,os,re,threading,time,resource
from pathlib import Path

CONTEXT=ContextVar('performance_context',default=None)
STAGES=frozenset(('circuit.open','circuit.half_open','circuit.closed','llm','tool','rag','bm25','bge','reranker','rrf','sqlite.query','sqlite.write','sqlite.lock_acquire','sqlite.writer_queue','sqlite.connection','sqlite.commit','sqlite.rollback','sqlite.transaction',
    'agent','agent.queue','provider.queue','llm.headers','llm.first_content','llm.complete','retry','cache.hit','cache.miss','cache.wait',
    'task','task.queue','task.recovered','task.cancel','plan_collect','plan_draft','plan_validate','plan_approval','plan_publish','plan_review'))
LABELS=frozenset(('read','write','begin','commit','pragma','other','fake','deepseek','none','hit','miss','coalesced','expired','error','ok'))

def percentile(values,q):return sorted(values)[max(0,ceil(q*len(values))-1)] if values else None

class Metrics:
    def __init__(self,run_id='local',workload='application',path=None,enabled=False,role='api'):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',run_id):raise ValueError('Invalid metric run ID')
        if workload not in ('A','B','C','D','fault','live','application'):raise ValueError('Invalid workload')
        self.enabled,self.run_id,self.workload,self.role=enabled,run_id,workload,role
        self._fd=None
        self.path=Path(path) if path else None;self.lock=threading.RLock();self.groups={};self.started=time.monotonic();self.active=0;self.sink_errors=0
    def observe(self,name,ms,endpoint='background',status='ok',detail='none',**numbers):
        if not self.enabled or name not in STAGES|{'api','resource','usage'}:return
        if status not in ('ok','error','timeout','rejected','cancelled'):status='error'
        if detail not in LABELS:detail='other'
        # Endpoint is a registered route template supplied by middleware, never a raw URL.
        if not (endpoint=='background' or endpoint=='unmatched' or endpoint.startswith('/api/')):endpoint='unmatched'
        key=(name,endpoint,status,detail)
        numeric={k:v for k,v in numbers.items() if k in ('http_status','cpu_seconds','rss_bytes','active_tasks','active_requests','active_agents','active_providers','queue_length','retries','prompt_tokens','completion_tokens','cost_cny_estimate') and isinstance(v,(int,float))}
        with self.lock:
            if key not in self.groups:
                if len(self.groups)>=512:return
                self.groups[key]={'count':0,'samples':deque(maxlen=20000),'sum_ms':0.0,'last_values':{},'totals':{}}
            g=self.groups[key];g['count']+=1;g['samples'].append(ms);g['sum_ms']+=ms
            g['last_values'].update(numeric)
            if name in ('usage','retry'):
                for key,value in numeric.items():g['totals'][key]=g['totals'].get(key,0)+value
            if self.path:
                record=dict(schema='lucky.performance.v1',run_id=self.run_id,workload=self.workload,role=self.role,pid=os.getpid(),
                    at=time.time(),metric=name,endpoint=endpoint,status=status,detail=detail,duration_ms=round(ms,5),**numeric)
                try:
                    from backend.release.logs import managed,append
                    if managed(self.path):
                        append(self.path,(json.dumps(record,separators=(',',':'))+'\n').encode())
                        return
                    if self._fd is None:
                        self.path.parent.mkdir(parents=True,exist_ok=True)
                        self._fd=os.open(self.path,os.O_APPEND|os.O_CREAT|os.O_WRONLY,0o600)
                    payload=(json.dumps(record,separators=(',',':'))+'\n').encode()
                    if os.write(self._fd,payload)!=len(payload):raise OSError('Incomplete metrics record')
                except OSError:self.sink_errors+=1
    def close(self):
        # One append handle per process, no background buffer and no dropped
        # samples. Release on application shutdown; a reused app opens lazily.
        with self.lock:
            if self._fd is not None:os.close(self._fd);self._fd=None
    def snapshot(self):
        with self.lock:
            elapsed=max(.001,time.monotonic()-self.started);groups=[]
            for (name,ep,status,detail),g in self.groups.items():
                values=list(g['samples']);groups.append(dict(metric=name,endpoint=ep,status=status,detail=detail,count=g['count'],retained_samples=len(values),last_values=dict(g['last_values']),totals=dict(g['totals']),
                    p50_ms=percentile(values,.5),p95_ms=percentile(values,.95),p99_ms=percentile(values,.99),p99_stable=len(values)>=1000,
                    rps=g['count']/elapsed,tasks_per_minute=g['count']*60/elapsed if name in ('agent','task') and status=='ok' else None))
            return dict(run_id=self.run_id,workload=self.workload,role=self.role,elapsed_seconds=elapsed,active_requests=self.active,sink_errors=self.sink_errors,groups=groups,
                note='P99 is unstable below 1000 retained samples; no cross-endpoint or cross-workload aggregation.')
    def sample_resource(self):
        r=resource.getrusage(resource.RUSAGE_SELF)
        try:rss=int(Path('/proc/self/statm').read_text().split()[1])*os.sysconf('SC_PAGE_SIZE')
        except OSError:rss=int(r.ru_maxrss)*1024
        self.observe('resource',0,cpu_seconds=r.ru_utime+r.ru_stime,rss_bytes=rss,active_requests=self.active)


def observe(stage,seconds,detail='none',status='ok',**numbers):
    ctx=CONTEXT.get()
    if ctx:ctx[0].observe(stage,seconds*1000,endpoint=ctx[1](),detail=detail,status=status,**numbers)

@contextmanager
def timing(stage,detail='none'):
    started=time.perf_counter();status='ok'
    try:yield
    except BaseException:status='error';raise
    finally:observe(stage,time.perf_counter()-started,detail,status)


class PerformanceMiddleware:
    def __init__(self,app,metrics,route_templates=None):self.app,self.metrics,self.route_templates=app,metrics,route_templates;self.patterns=None
    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or not self.metrics.enabled:return await self.app(scope,receive,send)
        if self.patterns is None and self.route_templates:
            self.patterns=[(re.compile('^'+re.sub(r'\\\{[^}]+\\\}',r'[^/]+',re.escape(p))+'$'),p) for p in self.route_templates()]
        matched=next((p for pattern,p in (self.patterns or []) if pattern.fullmatch(scope['path'])),None)
        def endpoint():return matched or getattr(scope.get('route'),'path','unmatched')
        token=CONTEXT.set((self.metrics,endpoint));started=time.perf_counter();status=500
        with self.metrics.lock:self.metrics.active+=1
        async def wrapped(message):
            nonlocal status
            if message['type']=='http.response.start':status=message['status']
            await send(message)
        try:await self.app(scope,receive,wrapped)
        finally:
            outcome='ok' if status<400 else 'rejected' if status in (409,422,429) else 'timeout' if status==504 else 'error'
            self.metrics.observe('api',(time.perf_counter()-started)*1000,endpoint(),outcome,http_status=status)
            with self.metrics.lock:self.metrics.active-=1
            CONTEXT.reset(token)
