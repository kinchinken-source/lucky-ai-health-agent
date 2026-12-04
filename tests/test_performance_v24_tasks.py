import time,json,sqlite3
from uuid import uuid4
import pytest
from backend.tasks.repository import TaskRepository
from backend.tasks.context import JOB,guard
from backend.tasks.provider import ProviderJournal
from backend.errors import AppError

@pytest.fixture
def repo(tmp_path):
 r=TaskRepository(tmp_path/'jobs.sqlite',capacity=2,concurrency=1,lease_seconds=1);r.initialize();return r

def test_queue_capacity_idempotency_and_atomic_claim(repo):
 key=str(uuid4());a=repo.submit('chat',{'message':'synthetic'},key)
 assert repo.submit('chat',{'message':'synthetic'},key)['id']==a['id']
 with pytest.raises(AppError):repo.submit('chat',{'message':'different'},key)
 repo.submit('chat',{'message':'second'},str(uuid4()))
 with pytest.raises(AppError) as error:repo.submit('chat',{'message':'third'},str(uuid4()))
 assert error.value.code=='TASK_QUEUE_FULL'
 task=repo.claim('owner-a');assert task['id']==a['id'] and repo.claim('owner-b') is None
 assert repo.finish(task,'succeeded',{'reply':'done'})
 assert repo.get(task['id'])['state']=='succeeded'

def test_expired_worker_is_fenced_and_new_owner_can_finish(repo):
 a=repo.submit('chat',{'message':'synthetic'},str(uuid4()));old=repo.claim('old')
 with repo.connect() as db:db.execute('UPDATE durable_tasks SET lease_until=0 WHERE id=?',(a['id'],))
 new=repo.claim('new');assert new['fence']==2
 token=JOB.set(old|{'step':0})
 try:
  with repo.connect() as db:
   with pytest.raises(AppError) as error:guard(db)
   assert error.value.code=='TASK_LEASE_LOST'
 finally:JOB.reset(token)
 assert not repo.finish(old,'succeeded',{'wrong':True})
 assert repo.finish(new,'succeeded',{'right':True})

def test_provider_response_replay_and_unknown_outcome_never_rebill(repo):
 task=repo.claim('x') if False else None
 repo.submit('chat',{'message':'synthetic'},str(uuid4()));task=repo.claim('x');ctx=task|{'step':0};token=JOB.set(ctx);journal=ProviderJournal(repo)
 try:
  assert journal.before({'messages':['private prompt']}) is None
  journal.complete(({'role':'assistant','content':'answer'},{'total_tokens':12}))
  ctx['step']=0;assert journal.before({'messages':['private prompt']})[0]['content']=='answer'
  assert journal.before({'messages':['another step']}) is None
  with pytest.raises(AppError) as error:journal.before({'messages':['another step']})
  assert error.value.code=='PROVIDER_OUTCOME_UNKNOWN'
 finally:JOB.reset(token)

def test_cancel_queued_is_terminal_and_running_cancellation_is_visible(repo):
 a=repo.submit('chat',{'message':'first'},str(uuid4()));assert repo.cancel(a['id'])['state']=='cancelled';assert repo.claim('x') is None
 b=repo.submit('chat',{'message':'second'},str(uuid4()));task=repo.claim('x');assert repo.cancel(b['id'])['cancel_requested']==1
 assert not repo.heartbeat(task)
 repo.finish(task,'succeeded',{});assert repo.get(b['id'])['state']=='cancelled'

def test_resume_safe_cancellation_same_task_but_unknown_is_blocked(repo):
 a=repo.submit('chat',{'message':'first'},str(uuid4()));repo.cancel(a['id']);assert repo.resume(a['id'])['state']=='queued'
 t=repo.claim('x');token=JOB.set(t|{'step':0})
 try:ProviderJournal(repo).before({'test':True})
 finally:JOB.reset(token)
 repo.finish(t,'needs_review',error='PROVIDER_OUTCOME_UNKNOWN')
 with pytest.raises(AppError) as e:repo.resume(a['id'])
 assert e.value.code=='PROVIDER_OUTCOME_UNKNOWN'

def test_expiry_without_new_claim_does_not_revoke_atomic_business_fence(repo):
 repo.submit('chat',{'message':'first'},str(uuid4()));t=repo.claim('x');token=JOB.set(t)
 try:
  with repo.connect() as db:
   db.execute('UPDATE durable_tasks SET lease_until=0');guard(db)
 finally:JOB.reset(token)

def test_worker_busy_claim_recovers_instead_of_exiting(tmp_path,monkeypatch):
 import asyncio
 from backend.api.app import create_app
 from backend.config import Settings
 from backend.tasks.worker import Worker
 from test_backend import FakeProvider
 async def scenario():
  app=create_app(Settings(db_path=tmp_path/'worker.sqlite',synthetic=True,tasks_enabled=True),FakeProvider());worker=Worker(app,app.state.tasks);calls=0;loop=asyncio.get_running_loop()
  def claim(owner):
   nonlocal calls
   calls+=1
   if calls==1:raise sqlite3.OperationalError('database is locked')
   loop.call_soon_threadsafe(worker.stop.set);return None
  monkeypatch.setattr(worker.repo,'claim',claim)
  await asyncio.wait_for(worker.run(),3);assert calls==2
 asyncio.run(scenario())

def test_replayed_usage_does_not_double_count_tokens_or_cost(tmp_path):
 from backend.observability.trace import RunTrace,JsonlSink
 t=RunTrace(JsonlSink(tmp_path/'trace.jsonl'),True)
 u=dict(prompt_tokens=20,completion_tokens=4,total_tokens=24,response_model='deepseek-flash')
 t.usage(u,True);t.usage(u|{'replayed':True},True);assert t.requests==1 and t.known_tokens==24

def test_task_schema_initialization_is_safe_for_concurrent_startup(tmp_path):
 from concurrent.futures import ThreadPoolExecutor
 path=tmp_path/'concurrent-start.sqlite'
 with ThreadPoolExecutor(2) as pool:list(pool.map(lambda _:TaskRepository(path).initialize(),range(2)))
 repo=TaskRepository(path)
 with repo.connect() as db:assert sum(r[1]=='trace_run_id' for r in db.execute('PRAGMA table_info(durable_tasks)'))==1

def test_superseded_worker_attempt_is_not_a_successful_completion_metric(tmp_path,monkeypatch):
 import asyncio
 from backend.api.app import create_app
 from backend.config import Settings
 from backend.tasks.worker import Worker
 from test_backend import FakeProvider
 async def scenario():
  app=create_app(Settings(db_path=tmp_path/'fenced.sqlite',synthetic=True,tasks_enabled=True,performance_enabled=True),FakeProvider());worker=Worker(app,app.state.tasks)
  async with app.router.lifespan_context(app):
   worker.repo.submit('chat',{'message':'synthetic'},str(uuid4()));task=worker.repo.claim(worker.owner)
   async def dispatch(task):return {'reply':'synthetic'}
   monkeypatch.setattr(worker,'dispatch',dispatch);monkeypatch.setattr(worker.repo,'finish',lambda *a:False)
   await worker.execute(task);groups=app.state.metrics.snapshot()['groups'];assert any(g['metric']=='task' and g['status']=='cancelled' for g in groups);assert not any(g['metric']=='task' and g['status']=='ok' for g in groups)
 asyncio.run(scenario())

@pytest.mark.parametrize('provider_state',['completed','unknown'])
def test_reclaim_releases_only_known_finished_upstream_capacity(repo,provider_state):
 repo.submit('chat',{'message':'synthetic'},str(uuid4()));old=repo.claim('old')
 with repo.connect() as db:
  db.execute("INSERT INTO task_provider_calls VALUES(?,0,'hash',?,NULL,0)",(old['id'],provider_state));db.execute("INSERT INTO resource_permits VALUES('provider','old-permit',?,'active',0,9999999999)",(old['id']+':'+str(old['fence']),));db.execute('UPDATE durable_tasks SET lease_until=0')
 new=repo.claim('new');token=JOB.set(new)
 try:repo.clear_abandoned_workflow_lease(new)
 finally:JOB.reset(token)
 with repo.connect() as db:assert bool(db.execute("SELECT 1 FROM resource_permits WHERE id='old-permit'").fetchone())==(provider_state=='unknown')
