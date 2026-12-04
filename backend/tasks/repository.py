"""Single-host SQLite durable queue. Claims and business fences share one DB."""
import json,time,sqlite3,hashlib
from contextlib import contextmanager
from uuid import uuid4
from pathlib import Path
from backend.errors import AppError

TERMINAL={'awaiting_approval','succeeded','failed','cancelled','needs_review'}

class TaskRepository:
 def __init__(self,path,capacity=32,concurrency=2,lease_seconds=15,connection_cache=None):
  self.path=Path(path);self.capacity=capacity;self.concurrency=concurrency;self.lease_seconds=lease_seconds;self.connection_cache=connection_cache
 @contextmanager
 def connect(self):
  if self.connection_cache is not None and self.connection_cache.path==self.path.resolve():
   with self.connection_cache.connect() as db:
    try:
     yield db
     if db.in_transaction:db.commit()
    except BaseException:db.rollback();raise
   return
  from backend.observability.performance import CONTEXT
  from backend.database.timing import TimedConnection
  ctx=CONTEXT.get();timed=bool(ctx and ctx[0].enabled)
  db=sqlite3.connect(self.path,timeout=2,factory=TimedConnection if timed else sqlite3.Connection);db.row_factory=sqlite3.Row
  try:
   yield db
   if db.in_transaction:db.commit()
  except BaseException:db.rollback();raise
  finally:db.close()
 def initialize(self):
  with self.connect() as db:
   db.executescript('''
    CREATE TABLE IF NOT EXISTS durable_tasks(id TEXT PRIMARY KEY,user_id INTEGER NOT NULL DEFAULT 1,kind TEXT NOT NULL,
      request_key TEXT NOT NULL UNIQUE,payload_hash TEXT NOT NULL,payload TEXT NOT NULL,state TEXT NOT NULL,
      owner TEXT,fence INTEGER NOT NULL DEFAULT 0,lease_until REAL,attempts INTEGER NOT NULL DEFAULT 0,
      cancel_requested INTEGER NOT NULL DEFAULT 0,result TEXT,error_code TEXT,created_at REAL NOT NULL,updated_at REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS durable_tasks_claim ON durable_tasks(state,lease_until,created_at);
    CREATE TABLE IF NOT EXISTS task_events(seq INTEGER PRIMARY KEY,task_id TEXT NOT NULL,state TEXT NOT NULL,at REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS task_events_task ON task_events(task_id,seq);
    CREATE TABLE IF NOT EXISTS task_provider_calls(task_id TEXT NOT NULL,step INTEGER NOT NULL,request_hash TEXT NOT NULL,
      state TEXT NOT NULL,response TEXT,created_at REAL NOT NULL,PRIMARY KEY(task_id,step));
    CREATE TABLE IF NOT EXISTS task_chat_receipts(task_id TEXT PRIMARY KEY,result TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS admission_events(id TEXT PRIMARY KEY,kind TEXT NOT NULL,at REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS admission_events_window ON admission_events(kind,at);
    CREATE TABLE IF NOT EXISTS provider_circuit(name TEXT PRIMARY KEY,state TEXT NOT NULL,failures INTEGER NOT NULL,until_at REAL NOT NULL,owner TEXT);
    CREATE TABLE IF NOT EXISTS resource_permits(kind TEXT NOT NULL,id TEXT PRIMARY KEY,owner TEXT NOT NULL,state TEXT NOT NULL,
      created_at REAL NOT NULL,expires_at REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS resource_permits_active ON resource_permits(kind,state,expires_at,created_at);
   ''')
   db.execute('BEGIN IMMEDIATE')
   if 'trace_run_id' not in {r[1] for r in db.execute('PRAGMA table_info(durable_tasks)')}:db.execute('ALTER TABLE durable_tasks ADD COLUMN trace_run_id TEXT')
 def event(self,db,tid,state):db.execute('INSERT INTO task_events(task_id,state,at) VALUES(?,?,?)',(tid,state,time.time()))
 def submit(self,kind,payload,key):
  raw=json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(',',':'));digest=hashlib.sha256((kind+raw).encode()).hexdigest()
  with self.connect() as db:
   db.execute('BEGIN IMMEDIATE');old=db.execute('SELECT * FROM durable_tasks WHERE request_key=?',(key,)).fetchone()
   if old:
    if old['payload_hash']!=digest:raise AppError(409,'IDEMPOTENCY_CONFLICT','任务编号已经用于不同请求。')
    return self.view(old)
   count=db.execute("SELECT COUNT(*) FROM durable_tasks WHERE state IN ('queued','running')").fetchone()[0]
   if count>=self.capacity:raise AppError(429,'TASK_QUEUE_FULL','任务队列已满，请稍后沿用相同编号重试。')
   tid=str(uuid4());now=time.time()
   db.execute('''INSERT INTO durable_tasks(id,kind,request_key,payload_hash,payload,state,created_at,updated_at)
       VALUES(?,?,?,?,?,'queued',?,?)''',(tid,kind,key,digest,raw,now,now));self.event(db,tid,'queued')
   return self.view(db.execute('SELECT * FROM durable_tasks WHERE id=?',(tid,)).fetchone())
 def view(self,row):
  d=dict(row)
  return {k:d[k] for k in ('id','kind','state','fence','attempts','cancel_requested','error_code','created_at','updated_at','trace_run_id')}|{'result':json.loads(d['result']) if d['result'] else None}
 def get(self,tid):
  with self.connect() as db:r=db.execute('SELECT * FROM durable_tasks WHERE id=? AND user_id=1',(tid,)).fetchone()
  if not r:raise AppError(404,'TASK_NOT_FOUND','任务不存在。')
  return self.view(r)
 def list(self):
  with self.connect() as db:return [self.view(r) for r in db.execute('SELECT * FROM durable_tasks WHERE user_id=1 ORDER BY created_at DESC LIMIT 100')]
 def claim(self,owner):
  now=time.time()
  with self.connect() as db:
   pending=db.execute("SELECT 1 FROM durable_tasks WHERE state='queued' OR (state='running' AND lease_until<?) LIMIT 1",(now,)).fetchone()
   if not pending:return None
   db.execute('BEGIN IMMEDIATE')
   expired=db.execute("SELECT * FROM durable_tasks WHERE state='running' AND lease_until<?",(now,)).fetchall()
   for r in expired:
    state='cancelled' if r['cancel_requested'] else 'queued' if r['attempts']<3 else 'needs_review'
    db.execute('UPDATE durable_tasks SET state=?,owner=NULL,lease_until=NULL,error_code=?,updated_at=? WHERE id=?',
      (state,'WORKER_LEASE_EXPIRED',now,r['id']));self.event(db,r['id'],state)
   running=db.execute("SELECT COUNT(*) FROM durable_tasks WHERE state='running'").fetchone()[0]
   if running>=self.concurrency:return None
   row=db.execute("SELECT * FROM durable_tasks WHERE state='queued' ORDER BY created_at,id LIMIT 1").fetchone()
   if not row:return None
   db.execute("UPDATE durable_tasks SET state='running',owner=?,fence=fence+1,lease_until=?,attempts=attempts+1,updated_at=? WHERE id=?",(owner,now+self.lease_seconds,now,row['id']))
   self.event(db,row['id'],'running');r=dict(db.execute('SELECT * FROM durable_tasks WHERE id=?',(row['id'],)).fetchone());r['payload']=json.loads(r['payload']);return r
 def heartbeat(self,task):
  with self.connect() as db:
   row=db.execute('SELECT cancel_requested FROM durable_tasks WHERE id=? AND owner=? AND fence=? AND state=\'running\'',(task['id'],task['owner'],task['fence'])).fetchone()
   if not row:return False
   db.execute('UPDATE durable_tasks SET lease_until=?,updated_at=? WHERE id=? AND owner=? AND fence=?',(time.time()+self.lease_seconds,time.time(),task['id'],task['owner'],task['fence']))
   return not row['cancel_requested']
 def finish(self,task,state,result=None,error=None):
  assert state in TERMINAL
  with self.connect() as db:
   db.execute('BEGIN IMMEDIATE');r=db.execute("SELECT cancel_requested FROM durable_tasks WHERE id=? AND owner=? AND fence=? AND state='running'",(task['id'],task['owner'],task['fence'])).fetchone()
   if not r:return False
   if r['cancel_requested']:state='cancelled'
   db.execute('UPDATE durable_tasks SET state=?,result=?,error_code=?,owner=NULL,lease_until=NULL,updated_at=? WHERE id=?',
     (state,json.dumps(result,ensure_ascii=False) if result is not None else None,error,time.time(),task['id']));self.event(db,task['id'],state);return True
 def cancel(self,tid):
  with self.connect() as db:
   db.execute('BEGIN IMMEDIATE');r=db.execute('SELECT * FROM durable_tasks WHERE id=? AND user_id=1',(tid,)).fetchone()
   if not r:raise AppError(404,'TASK_NOT_FOUND','任务不存在。')
   if r['state']=='queued':db.execute("UPDATE durable_tasks SET state='cancelled',cancel_requested=1,updated_at=? WHERE id=?",(time.time(),tid));self.event(db,tid,'cancelled')
   elif r['state']=='running':db.execute('UPDATE durable_tasks SET cancel_requested=1,updated_at=? WHERE id=?',(time.time(),tid));self.event(db,tid,'cancel_requested')
  return self.get(tid)
 def resume(self,tid):
  with self.connect() as db:
   db.execute('BEGIN IMMEDIATE');row=db.execute('SELECT * FROM durable_tasks WHERE id=? AND user_id=1',(tid,)).fetchone()
   if not row:raise AppError(404,'TASK_NOT_FOUND','任务不存在。')
   if row['state'] in ('queued','running','succeeded','awaiting_approval'):return self.view(row)
   if row['attempts']>=3:raise AppError(409,'TASK_RETRY_BUDGET','该任务的恢复次数已达上限，请先核对结果。')
   if db.execute("SELECT 1 FROM task_provider_calls WHERE task_id=? AND state!='completed'",(tid,)).fetchone():
    raise AppError(409,'PROVIDER_OUTCOME_UNKNOWN','已有模型请求结果未知，不能自动重复收费；请先核实原请求。')
   if row['error_code'] in ('TASK_INPUT_CHANGED','PLAN_STALE','REVIEW_STALE','TASK_ARCHIVED','RESTORE_REVIEW_REQUIRED'):
    raise AppError(409,'TASK_INPUT_CHANGED','任务输入已失效，请核对资料后提出新的需求。')
   count=db.execute("SELECT COUNT(*) FROM durable_tasks WHERE state IN ('queued','running')").fetchone()[0]
   if count>=self.capacity:raise AppError(429,'TASK_QUEUE_FULL','队列已满，稍后可恢复此任务。')
   db.execute("UPDATE durable_tasks SET state='queued',cancel_requested=0,owner=NULL,lease_until=NULL,error_code=NULL,updated_at=? WHERE id=?",(time.time(),tid));self.event(db,tid,'queued')
  return self.get(tid)
 def clear_abandoned_workflow_lease(self,task):
  if task['attempts']<2:return
  with self.connect() as db:
   db.execute('BEGIN IMMEDIATE')
   from backend.tasks.context import guard
   guard(db)
   uncertain=bool(db.execute("SELECT 1 FROM task_provider_calls WHERE task_id=? AND state!='completed'",(task['id'],)).fetchone())
   # A known completed response no longer consumes upstream capacity. An
   # unknown in-flight call retains its permit until bounded expiry.
   db.execute("DELETE FROM resource_permits WHERE owner LIKE ? AND owner!=? AND (kind!='provider' OR ?=0)",(task['id']+':%',task['id']+':'+str(task['fence']),int(uncertain)))
   # Fencing first prevents the old task owner committing through the business guard.
   if not db.execute("SELECT 1 FROM sqlite_master WHERE name='planning_operations'").fetchone():return
   for op in db.execute("SELECT * FROM planning_operations WHERE json_extract(audit_metadata,'$.task_id')=?",(task['id'],)):
    db.execute('DELETE FROM workflow_leases WHERE plan_id=? AND owner=?',(op['plan_id'],op['owner_token']))
