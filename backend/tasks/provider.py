"""Bounded retries and task-scoped durable response replay; no prompt logging."""
import asyncio,hashlib,json,time,random
from contextlib import contextmanager
from backend.errors import AppError
from backend.tasks.context import JOB,guard
from backend.observability.performance import observe

class ProviderJournal:
 def __init__(self,repo,after_complete=None):self.repo,self.after_complete=repo,after_complete
 def before(self,request):
  ctx=JOB.get()
  if not ctx:return None
  step=ctx['step'];digest=hashlib.sha256(json.dumps(request,sort_keys=True,ensure_ascii=False,separators=(',',':'),default=str).encode()).hexdigest()
  with self.repo.connect() as db:
   db.execute('BEGIN IMMEDIATE');guard(db)
   row=db.execute('SELECT * FROM task_provider_calls WHERE task_id=? AND step=?',(ctx['id'],step)).fetchone()
   if row:
    if row['request_hash']!=digest:raise AppError(409,'TASK_INPUT_CHANGED','恢复输入已变化，请核对已有结果后重新提出任务。')
    if row['state']!='completed':raise AppError(409,'PROVIDER_OUTCOME_UNKNOWN','前次模型请求结果未知，禁止自动重复收费请求。')
    ctx['step']+=1;return json.loads(row['response'])
   db.execute("INSERT INTO task_provider_calls VALUES(?,?,?,'reserved',NULL,?)",(ctx['id'],step,digest,time.time()))
  return None
 def complete(self,response):
  ctx=JOB.get()
  if not ctx:return
  with self.repo.connect() as db:
   db.execute("UPDATE task_provider_calls SET state='completed',response=? WHERE task_id=? AND step=? AND state='reserved'",(json.dumps(response,ensure_ascii=False),ctx['id'],ctx['step']))
  ctx['step']+=1
  if self.after_complete:self.after_complete(ctx)
 def failed(self,known_rejection=False):
  ctx=JOB.get()
  if not ctx:return
  with self.repo.connect() as db:
   # Explicit pre-acceptance rejection may be retried in this bounded call.
   if known_rejection:db.execute("DELETE FROM task_provider_calls WHERE task_id=? AND step=? AND state='reserved'",(ctx['id'],ctx['step']))
   else:db.execute("UPDATE task_provider_calls SET state='unknown' WHERE task_id=? AND step=? AND state='reserved'",(ctx['id'],ctx['step']))


def upstream_failure(exc):
 code=getattr(exc,'code','');status=getattr(exc,'status_code',0) or 0
 return isinstance(exc,(TimeoutError,ConnectionError)) or status==429 or status>=500 or code in ('MODEL_TIMEOUT','MODEL_CONNECTION','MODEL_UNAVAILABLE','MODEL_UPSTREAM','MODEL_OUTPUT_INCOMPLETE')

def retryable(exc):
 # Timeouts and connection loss may have consumed tokens; never blindly retry.
 # 429 is a known rejection. 503 needs an explicit pre-acceptance guarantee
 # (used by controlled fault adapters); generic real 503 remains uncertain.
 return getattr(exc,'status_code',None)==429 or bool(getattr(exc,'before_accept',False) and getattr(exc,'status_code',None)==503)

class ManagedProvider:
 def __init__(self,admission,settings,journal):
  self.admission,self.settings,self.journal=admission,settings,journal
  from backend.tasks.circuit import Circuit
  self.breaker=Circuit(journal.repo,settings.circuit_threshold,settings.circuit_cooldown,settings.llm_timeout+1) if settings.circuit_enabled else None
 def install(self,chat,planner=None):
  raw=chat.complete;chat_identity=type(chat).__module__+'.'+type(chat).__qualname__
  async def complete(messages,allow_tools):return await self.async_call(lambda:raw(messages,allow_tools),{'messages':messages,'allow_tools':allow_tools,'model':self.settings.model,'provider':chat_identity})
  chat.complete=complete
  if planner and hasattr(planner,'complete'):
   original=planner.complete;planner_identity=type(planner).__module__+'.'+type(planner).__qualname__
   def sync(messages):return self.sync_call(lambda:original(messages),{'messages':messages,'planning':True,'model':self.settings.model,'provider':planner_identity})
   planner.complete=sync
 def delay(self,attempt):return min(2,self.settings.provider_retry_base*(2**attempt))*(.75+random.random()*.5)
 async def async_call(self,fn,request):
  cached=await asyncio.to_thread(self.journal.before,request)
  if cached is not None:
   observe('cache.hit',0,detail='hit');return (cached[0],cached[1]|{'replayed':True})
  for attempt in range(self.settings.provider_retries+1):
   probe=None;attempted=False
   try:
    if self.breaker:probe=await asyncio.to_thread(self.breaker.enter)
    async with self.admission.async_slot('provider'):
     attempted=True
     task=asyncio.create_task(fn())
     try:result=await asyncio.shield(task)
     except asyncio.CancelledError:
      # Finish accounting the already-sent request; cancellation is not a retry.
      try:result=await task;await asyncio.to_thread(self.journal.complete,result)
      except BaseException:await asyncio.to_thread(self.journal.failed)
      raise
     await asyncio.to_thread(self.journal.complete,result)
    if self.breaker:await asyncio.to_thread(self.breaker.success,probe)
    return result
   except asyncio.CancelledError:raise
   except Exception as exc:
    if self.breaker:
     if attempted and upstream_failure(exc):await asyncio.to_thread(self.breaker.failure,probe)
     elif probe:await asyncio.to_thread(self.breaker.abandon,probe)
    safe=retryable(exc);known=safe or getattr(exc,'code','') in ('ADMISSION_TIMEOUT','ADMISSION_QUEUE_FULL','TASK_CANCELLED','TASK_LEASE_LOST','PROVIDER_CIRCUIT_OPEN')
    await asyncio.to_thread(self.journal.failed,known)
    if not safe or attempt>=self.settings.provider_retries:raise
    observe('retry',0,retries=1);await asyncio.sleep(self.delay(attempt))
    await asyncio.to_thread(self.journal.before,request)
 def sync_call(self,fn,request):
  cached=self.journal.before(request)
  if cached is not None:observe('cache.hit',0,detail='hit');return (cached[0],cached[1]|{'replayed':True})
  for attempt in range(self.settings.provider_retries+1):
   probe=None;attempted=False
   try:
    if self.breaker:probe=self.breaker.enter()
    with self.admission.sync('provider'):
     attempted=True
     result=fn();self.journal.complete(result)
    if self.breaker:self.breaker.success(probe)
    return result
   except Exception as exc:
    if self.breaker:
     if attempted and upstream_failure(exc):self.breaker.failure(probe)
     elif probe:self.breaker.abandon(probe)
    safe=retryable(exc);known=safe or getattr(exc,'code','') in ('ADMISSION_TIMEOUT','ADMISSION_QUEUE_FULL','TASK_CANCELLED','TASK_LEASE_LOST','PROVIDER_CIRCUIT_OPEN');self.journal.failed(known)
    if not safe or attempt>=self.settings.provider_retries:raise
    observe('retry',0,retries=1);time.sleep(self.delay(attempt));self.journal.before(request)
