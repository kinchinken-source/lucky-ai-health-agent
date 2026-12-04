"""Bounded FIFO admission across API + worker processes on one local SQLite DB."""
import asyncio,time,random
from contextlib import contextmanager,asynccontextmanager
from uuid import uuid4
from backend.errors import AppError
from backend.observability.performance import observe
from backend.tasks.context import JOB
import os

class Admission:
 def __init__(self,repo,settings):self.repo,self.settings=repo,settings
 def try_enter(self,kind,ticket,limit,queue_size,deadline):
  now=time.time();ctx=JOB.get();owner=ctx['id']+':'+str(ctx['fence']) if ctx else 'process:'+str(os.getpid())+':'+ticket
  with self.repo.connect() as db:
   # Waiting behind a full budget does not need a write transaction.
   old=db.execute("SELECT state FROM resource_permits WHERE id=? AND expires_at>?",(ticket,now)).fetchone()
   if old and old['state']=='waiting':
    active=db.execute("SELECT COUNT(*) FROM resource_permits WHERE kind=? AND state='active' AND expires_at>?",(kind,now)).fetchone()[0]
    if active>=limit:return False
   db.execute('BEGIN IMMEDIATE');db.execute('DELETE FROM resource_permits WHERE expires_at<?',(now,))
   exists=db.execute('SELECT * FROM resource_permits WHERE id=?',(ticket,)).fetchone()
   active=db.execute("SELECT COUNT(*) FROM resource_permits WHERE kind=? AND state='active'",(kind,)).fetchone()[0]
   first=db.execute("SELECT id FROM resource_permits WHERE kind=? AND state='waiting' ORDER BY created_at,id LIMIT 1",(kind,)).fetchone()
   if active<limit and (not first or first[0]==ticket):
    if kind=='agent' and self.settings.agent_requests_per_minute:
     quota_id=ctx['id'] if ctx else ticket
     db.execute('DELETE FROM admission_events WHERE at<?',(now-60,))
     prior=db.execute('SELECT 1 FROM admission_events WHERE id=?',(quota_id,)).fetchone()
     used=db.execute("SELECT COUNT(*) FROM admission_events WHERE kind='agent'").fetchone()[0]
     if not prior and used>=self.settings.agent_requests_per_minute:raise AppError(429,'RATE_LIMITED','本机 Agent 每分钟请求限额已满，请稍后查询原任务或重试。')
     db.execute("INSERT OR IGNORE INTO admission_events VALUES(?,'agent',?)",(quota_id,now))
    if exists:db.execute("UPDATE resource_permits SET state='active',expires_at=? WHERE id=?",(now+max(self.settings.agent_timeout,self.settings.llm_timeout)*2+10,ticket))
    else:db.execute("INSERT INTO resource_permits VALUES(?,?,?,'active',?,?)",(kind,ticket,owner,now,now+max(self.settings.agent_timeout,self.settings.llm_timeout)*2+10))
    return True
   if not exists:
    waiting=db.execute("SELECT COUNT(*) FROM resource_permits WHERE kind=? AND state='waiting'",(kind,)).fetchone()[0]
    if waiting>=queue_size:raise AppError(429,'ADMISSION_QUEUE_FULL','并发预算与等待队列已满，请稍后重试；已有任务请查询原编号。')
    db.execute("INSERT INTO resource_permits VALUES(?,?,?,'waiting',?,?)",(kind,ticket,owner,now,deadline+1))
   return False
 def release(self,ticket):
  with self.repo.connect() as db:db.execute('DELETE FROM resource_permits WHERE id=?',(ticket,))
 def params(self,kind):
  if kind.startswith('conversation:'):return (1,0)
  return (self.settings.agent_concurrency if kind=='agent' else self.settings.provider_concurrency,self.settings.admission_queue_size)
 @contextmanager
 def sync(self,kind):
  if not (self.settings.concurrency_enabled or self.settings.tasks_enabled):yield;return
  ticket=str(uuid4());started=time.perf_counter();deadline=time.time()+self.settings.admission_timeout;limit,size=self.params(kind)
  try:
   while not self.try_enter(kind,ticket,limit,size,deadline):
    if time.time()>=deadline:raise AppError(503,'ADMISSION_TIMEOUT','等待并发额度超时，请稍后沿用原任务编号查询或重试。')
    time.sleep(.05)
   observe(kind+'.queue' if kind=='agent' else 'provider.queue',time.perf_counter()-started)
   yield
  finally:self.release(ticket)
 @asynccontextmanager
 async def async_slot(self,kind):
  if not (self.settings.concurrency_enabled or self.settings.tasks_enabled):yield;return
  ticket=str(uuid4());started=time.perf_counter();deadline=time.time()+self.settings.admission_timeout;limit,size=self.params(kind)
  try:
   while not await asyncio.to_thread(self.try_enter,kind,ticket,limit,size,deadline):
    if time.time()>=deadline:raise AppError(503,'ADMISSION_TIMEOUT','等待并发额度超时，请稍后沿用原任务编号重试。')
    await asyncio.sleep(.05)
   observe(kind+'.queue' if kind=='agent' else 'provider.queue',time.perf_counter()-started)
   yield
  finally:await asyncio.to_thread(self.release,ticket)
