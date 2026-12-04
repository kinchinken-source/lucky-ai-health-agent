"""Four disjoint workloads. Never use a production host or database."""
from locust import HttpUser,task,constant,events
import os,json,itertools,time
from pathlib import Path
from datetime import date,timedelta
ROOT=Path(os.environ['LUCKY24_ROOT']);WORKLOAD=os.environ['LUCKY_PERFORMANCE_WORKLOAD'];uids=itertools.count();seed=json.loads((ROOT/'seed.json').read_text())

@events.init.add_listener
def guard(environment,**kw):
 if environment.host!='http://127.0.0.1:'+os.environ['LUCKY24_PORT']:raise RuntimeError('Only the dedicated synthetic load port is allowed')
 import requests
 h=requests.get(environment.host+'/api/healthcheck',timeout=5).json()
 if not h.get('synthetic'):raise RuntimeError('Synthetic target required')
 m=requests.get(environment.host+'/api/performance/metrics',timeout=5).json()
 if m['run_id']!=os.environ['LUCKY_PERFORMANCE_RUN_ID']:raise RuntimeError('Run identity mismatch')

@events.request.add_listener
def record(request_type,name,response_time,response_length,exception,**kw):
 status=getattr(kw.get('response'),'status_code',None)
 row=dict(at=time.time(),run_id=os.environ['LUCKY_PERFORMANCE_RUN_ID'],workload=WORKLOAD,method=request_type,endpoint=name,latency_ms=response_time,http_status=status,error=type(exception).__name__ if exception else None)
 with (ROOT/'requests.jsonl').open('a') as f:f.write(json.dumps(row)+'\n')

class LuckyUser(HttpUser):
    wait_time=constant(0)
    def on_start(self):self.uid=next(uids);self.n=0
    @task
    def workload(self):
        self.n+=1
        if WORKLOAD=='A':
            self.client.get('/api/health/summary',name='/api/health/summary')
            self.client.get('/api/pets/current',name='/api/pets/current')
        elif WORKLOAD=='B':
            if self.n%3==0:self.client.post('/api/planning/rolling/cycles/'+seed['plan_id']+'/decisions',json=seed['approval'],name='/api/planning/rolling/cycles/{id}/decisions')
            elif self.n%3==1:self.client.post('/api/health/daily',json=dict(date=str(date(2026,11,12)-timedelta(days=self.uid)),steps=4200+self.n%700,confirm_replace=True),name='/api/health/daily')
            else:self.client.post('/api/planning/product/meals',json=dict(idempotency_key=__import__('uuid').uuid4().hex,date='2026-11-12',meal='lunch',food_name='synthetic meal',portion_text='unknown'),name='/api/planning/product/meals')
        elif WORKLOAD=='C':
            with self.client.post('/api/performance/retrieval',json={'query':'一般成年人每周身体活动和肌肉强化活动指南'},name='/api/performance/retrieval',catch_response=True) as r:
                if r.status_code==200 and r.json().get('status')!='ok':r.failure('retrieval_not_ok')
        elif WORKLOAD=='D' and os.getenv('LUCKY24_DURABLE')=='1':
            started=time.perf_counter();task_id=None;error=None
            with self.client.post('/api/tasks',json={'kind':'chat','idempotency_key':__import__('uuid').uuid4().hex,'payload':{'message':'合成任务，请查询今天健康记录和宠物状态'}},name='/api/tasks:submit',catch_response=True) as r:
                if r.status_code==202:task_id=r.json()['id']
                else:error='submit_rejected'
            if task_id:
                for _ in range(150):
                    r=self.client.get('/api/tasks/'+task_id,name='/api/tasks/{id}:poll');d=r.json()
                    if d.get('state') in ('succeeded','failed','needs_review','cancelled'):
                        if d['state']!='succeeded' or len((d.get('result') or {}).get('tools_used',[]))<2 or any(t.get('status')!='ok' for t in (d.get('result') or {}).get('tools_used',[])):error='task_incomplete'
                        break
                    __import__('gevent').sleep(.2)
                else:error='task_timeout'
            self.environment.events.request.fire(request_type='TASK',name='durable-chat-completion',response_time=(time.perf_counter()-started)*1000,response_length=0,exception=RuntimeError(error) if error else None,response=type('R',(),{'status_code':200 if not error else 503})())
        elif WORKLOAD=='D':
            with self.client.post('/api/chat',json={'message':'合成压测，请查询今天健康记录和宠物状态'},name='/api/chat',catch_response=True) as r:
                if r.status_code==200 and (len(r.json().get('tools_used',[]))<2 or any(t.get('status')!='ok' for t in r.json().get('tools_used',[]))):r.failure('task_incomplete')
