import asyncio,time
from backend.config import Settings
from backend.tasks.repository import TaskRepository
from backend.tasks.admission import Admission
from backend.tasks.provider import ManagedProvider,ProviderJournal
from backend.errors import AppError
import pytest

class Rejected(Exception):
 status_code=503
 before_accept=True

def manager(tmp_path,**kwargs):
 r=TaskRepository(tmp_path/'control.sqlite');r.initialize();s=Settings(db_path=r.path,synthetic=True,provider_retry_base=.001,**kwargs)
 return ManagedProvider(Admission(r,s),s,ProviderJournal(r))

def test_known_rejections_back_off_but_timeout_never_retries(tmp_path):
 async def case():
  m=manager(tmp_path);calls=0
  async def transient():
   nonlocal calls
   calls+=1
   if calls==1:raise Rejected()
   return ({'content':'ok'},{'prompt_tokens':10})
  await m.async_call(transient,{'synthetic':True});assert calls==2
  calls=0
  async def uncertain():
   nonlocal calls
   calls+=1;raise TimeoutError()
  with pytest.raises(TimeoutError):await m.async_call(uncertain,{'synthetic':True})
  assert calls==1
 asyncio.run(case())

def test_circuit_open_halfopen_one_probe_and_recovery(tmp_path):
 m=manager(tmp_path,circuit_enabled=True,circuit_threshold=2,circuit_cooldown=.03)
 c=m.breaker
 c.enter();c.failure(None);c.enter();c.failure(None)
 assert c.state()['state']=='open'
 with pytest.raises(AppError):c.enter()
 time.sleep(.04);probe=c.enter();assert c.state()['state']=='half_open'
 with pytest.raises(AppError):c.enter()
 c.success('obsolete-owner');assert c.state()['state']=='half_open'
 c.success(probe);assert c.state()['state']=='closed'

def test_global_admission_is_shared_and_rate_window_bounded(tmp_path):
 m=manager(tmp_path,concurrency_enabled=True,agent_concurrency=1,admission_queue_size=0,agent_requests_per_minute=1)
 a=m.admission
 with a.sync('agent'):
  with pytest.raises(AppError) as e:
   with a.sync('agent'):pass
  assert e.value.code=='ADMISSION_QUEUE_FULL'
 with pytest.raises(AppError) as e:
  with a.sync('agent'):pass
 assert e.value.code=='RATE_LIMITED'

@pytest.mark.parametrize('status,preaccept,expected_calls',[(429,False,2),(503,True,2),(503,False,1),(422,False,1)])
def test_explicit_retry_classification(tmp_path,status,preaccept,expected_calls):
 m=manager(tmp_path);calls=0
 def fn():
  nonlocal calls
  calls+=1
  if calls==1:
   exc=Exception('synthetic rejection');exc.status_code=status;exc.before_accept=preaccept;raise exc
  return ('ok',{})
 if expected_calls==1:
  with pytest.raises(Exception):m.sync_call(fn,{'synthetic':True})
 else:assert m.sync_call(fn,{'synthetic':True})[0]=='ok'
 assert calls==expected_calls

def test_cancel_inflight_accounts_once_and_resume_replays_known_response(tmp_path):
 from backend.tasks.context import JOB
 from uuid import uuid4
 async def case():
  m=manager(tmp_path);r=m.journal.repo;r.submit('chat',{'message':'synthetic'},str(uuid4()));task=r.claim('first');ctx=task|{'step':0};token=JOB.set(ctx);calls=0;started=asyncio.Event()
  async def external():
   nonlocal calls
   calls+=1;started.set();await asyncio.sleep(.04);return ({'role':'assistant','content':'synthetic output'},{'prompt_tokens':20,'completion_tokens':4,'total_tokens':24})
  try:
   pending=asyncio.create_task(m.async_call(external,{'messages':['synthetic']}));await started.wait();r.cancel(task['id']);pending.cancel()
   with pytest.raises(asyncio.CancelledError):await pending
   with r.connect() as db:assert db.execute('SELECT state FROM task_provider_calls').fetchone()[0]=='completed'
   r.finish(task,'cancelled');r.resume(task['id']);new=r.claim('second');JOB.reset(token);token=JOB.set(new|{'step':0})
   output,usage=await m.async_call(external,{'messages':['synthetic']});assert calls==1 and usage['replayed'] and output['content']=='synthetic output'
  finally:JOB.reset(token)
 asyncio.run(case())

def test_local_saturation_does_not_open_upstream_circuit(tmp_path):
 m=manager(tmp_path,circuit_enabled=True,concurrency_enabled=True,provider_concurrency=1,admission_queue_size=0)
 calls=0
 def external():
  nonlocal calls
  calls+=1;return ('ok',{})
 with m.admission.sync('provider'):
  with pytest.raises(AppError) as e:m.sync_call(external,{'synthetic':True})
 assert e.value.code=='ADMISSION_QUEUE_FULL' and calls==0 and m.breaker.state()['state']=='closed' and m.breaker.state()['failures']==0

def test_replay_binds_model_and_provider_identity(tmp_path):
 from backend.tasks.context import JOB
 from uuid import uuid4
 class P:
  async def complete(self,messages,allow_tools):return ({'content':'synthetic'},{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2})
 async def case():
  m=manager(tmp_path);r=m.journal.repo;r.submit('chat',{'message':'synthetic'},str(uuid4()));ctx=r.claim('x')|{'step':0};token=JOB.set(ctx)
  try:
   p=P();m.install(p);await p.complete([],True);ctx['step']=0;m.settings.model='synthetic-other-model'
   with pytest.raises(AppError) as e:await p.complete([],True)
   assert e.value.code=='TASK_INPUT_CHANGED'
  finally:JOB.reset(token)
 asyncio.run(case())
