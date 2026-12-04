"""Separate durable worker process, no in-process FastAPI task queue."""
import asyncio,os,time,json,signal,argparse,sqlite3
from uuid import uuid4,uuid5,NAMESPACE_URL
from backend.tasks.context import JOB
from backend.tasks.repository import TaskRepository
from backend.observability.performance import CONTEXT,observe
from backend.observability.trace import CURRENT,RunTrace
from backend.errors import AppError

def busy(exc):return (getattr(exc,'sqlite_errorcode',0)&255) in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED) or str(exc) in ('database is locked','database table is locked')

class Worker:
 def __init__(self,app,repo):self.app,self.repo=app,repo;self.stop=asyncio.Event();self.owner=str(uuid4());self.active=set();self.app.state.metrics.role='worker'
 async def heartbeat(self,task,execution):
  while True:
   await asyncio.sleep(max(.1,self.repo.lease_seconds/3))
   try:ok=await asyncio.to_thread(self.repo.heartbeat,task)
   except sqlite3.OperationalError as exc:
    if not busy(exc):raise
    observe('retry',0,retries=1);continue
   if not ok:execution.cancel();return
 async def dispatch(self,task):
  from backend.models.schemas import ChatInput
  from backend.planning.models import StartCycle,GenerateV22,ReviewV22,ResumeV22,CloseCycle
  from backend.planning.intake import IntakeService,ConfirmIntake
  from backend.planning.rolling import RollingPlanningService
  from backend.planning.agent_tools import ResearchArguments
  planning=self.app.state.planning;body=task['payload'].copy();kind=task['kind']
  if kind=='chat':
   with self.app.state.store.connect() as db:
    old=db.execute('SELECT result FROM task_chat_receipts WHERE task_id=?',(task['id'],)).fetchone()
    if old:return json.loads(old[0])
   if not body.get('conversation_id'):
    body['conversation_id']=str(uuid5(NAMESPACE_URL,task['id']))
    with self.app.state.store.connect() as db:db.execute('INSERT OR IGNORE INTO conversations VALUES(?,1)',(body['conversation_id'],))
   return await self.app.state.chat_handler(ChatInput.model_validate(body))
  if not planning:raise AppError(422,'PLANNING_DISABLED','规划功能尚未启用。')
  rolling=RollingPlanningService(planning)
  def business():
   if kind=='research':
    args=ResearchArguments.model_validate(body);return planning.evidence.research(args.query,args.source,args.obtain_open_fulltext)
   if kind=='review':
    pid=body.pop('plan_id');return rolling.review(pid,ReviewV22.model_validate(body))
   if kind=='intake_confirm':
    iid=body.pop('intake_id');return IntakeService(planning).confirm(iid,ConfirmIntake.model_validate(body))
   # Reuse the exact interrupted generation, its snapshot and remaining budget.
   with self.app.state.store.connect() as db:
    operation=db.execute("SELECT * FROM planning_operations WHERE kind='generation' AND json_extract(audit_metadata,'$.task_id')=? ORDER BY rowid DESC LIMIT 1",(task['id'],)).fetchone()
   if operation:
    recovered=rolling.resume(operation['id'],ResumeV22(idempotency_key=uuid5(NAMESPACE_URL,task['id']+'/recover/'+str(task['fence'])),expected_operation_revision=operation['revision']))
    if kind=='close_cycle':return dict(next_cycle=recovered,next_plan_id=recovered['id'],next_error=None,closed_cycle=rolling.get(body['plan_id']))
    return recovered
   if kind=='close_cycle':
    pid=body.pop('plan_id');return rolling.close(pid,CloseCycle.model_validate(body))
   if kind=='start_cycle':return rolling.start(StartCycle.model_validate(body))
   pid=body.pop('plan_id');return rolling.generate(pid,GenerateV22.model_validate(body))
  future=asyncio.create_task(asyncio.to_thread(business))
  try:return await asyncio.shield(future)
  except asyncio.CancelledError:
   # A running sync planner cannot be killed safely; its business fence observes cancellation.
   try:await future
   except BaseException:pass
   raise
 async def execute(self,task):
  ctx=dict(id=task['id'],owner=task['owner'],fence=task['fence'],step=0);token=JOB.set(ctx)
  metrics=self.app.state.metrics;ptoken=CONTEXT.set((metrics,lambda:'/api/tasks/'+task['kind']))
  trace=RunTrace(self.app.state.trace_sink,self.app.state.settings.synthetic);ttoken=CURRENT.set(trace);started=time.perf_counter();state='failed';error=None;result=None
  execution=None;beat=None;budget=None
  try:
   def link_trace():
    with self.repo.connect() as db:db.execute("UPDATE durable_tasks SET trace_run_id=? WHERE id=? AND owner=? AND fence=?",(trace.run_id,task['id'],task['owner'],task['fence']))
   await asyncio.to_thread(link_trace)
   await asyncio.to_thread(self.repo.clear_abandoned_workflow_lease,task)
   observe('task.queue',max(0,time.time()-task['created_at']))
   if task['attempts']>1:observe('task.recovered',0)
   execution=asyncio.create_task(self.dispatch(task));beat=asyncio.create_task(self.heartbeat(task,execution))
   async def deadline():
    await asyncio.sleep(self.app.state.settings.task_timeout)
    ctx['timed_out']=True
    await asyncio.to_thread(self.repo.cancel,task['id'])
    execution.cancel()
   budget=asyncio.create_task(deadline())
   result=await execution
   status=(result.get('next_cycle') or result.get('cycle') or result).get('status') if isinstance(result,dict) else None
   state='awaiting_approval' if status=='awaiting_approval' else 'needs_review' if status in ('needs_review','needs_information','running') else 'failed' if status in ('failed','rejected') else 'succeeded'
   if isinstance(result,dict) and result.get('narrative_status')=='failed':state='needs_review';error=result.get('narrative_error_code')
   if state=='failed':error=result.get('error_code') or (result.get('operation') or {}).get('error_code') or 'TASK_FAILED'
  except asyncio.CancelledError:state='cancelled';error='TASK_TIMEOUT' if ctx.get('timed_out') else 'TASK_CANCELLED'
  except Exception as exc:
   error=getattr(exc,'code','TASK_FAILED')
   import logging
   logging.getLogger('lucky.worker').warning('task_failed code=%s reason=%s',error,getattr(exc,'reason','unspecified'))
   state='needs_review' if error in ('PROVIDER_OUTCOME_UNKNOWN','TASK_INPUT_CHANGED','PLAN_STALE','REVIEW_STALE') else 'failed'
  finally:
   if beat:beat.cancel();await asyncio.gather(beat,return_exceptions=True)
   if budget:budget.cancel();await asyncio.gather(budget,return_exceptions=True)
   committed=False
   for attempt in range(3):
    try:
     committed=await asyncio.to_thread(self.repo.finish,task,state,result,error);break
    except sqlite3.OperationalError as exc:
     if not busy(exc):raise
     observe('retry',0,retries=1);await asyncio.sleep(.05*(2**attempt))
   else:
    import logging
    logging.getLogger('lucky.worker').warning('task_result_commit_deferred; fenced lease recovery required')
   if not committed:state='cancelled'
   observe('task',time.perf_counter()-started,status='ok' if state in ('succeeded','awaiting_approval') else 'cancelled' if state=='cancelled' else 'error')
   trace.finish(200 if state in ('succeeded','awaiting_approval','needs_review') else 503)
   CURRENT.reset(ttoken);CONTEXT.reset(ptoken);JOB.reset(token)
 async def run(self):
  async with self.app.router.lifespan_context(self.app):
   try:
    while not self.stop.is_set():
     self.active={t for t in self.active if not t.done()}
     if len(self.active)<self.repo.concurrency:
      try:task=await asyncio.to_thread(self.repo.claim,self.owner)
      except sqlite3.OperationalError as exc:
       if not busy(exc):raise
       observe('retry',0,retries=1);await asyncio.sleep(.1);continue
      if task:self.active.add(asyncio.create_task(self.execute(task)));continue
     try:await asyncio.wait_for(self.stop.wait(),.1)
     except asyncio.TimeoutError:pass
   finally:
    if not self.stop.is_set():
     for t in self.active:t.cancel()
    # Graceful shutdown drains already accepted work within its task deadline.
    # Abrupt process death is handled by lease reclaim, never an invisible retry.
    await asyncio.gather(*self.active,return_exceptions=True)

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--fake',action='store_true');parser.add_argument('--pause-after-provider',type=str);args=parser.parse_args()
 from backend.api.app import create_app
 from backend.config import Settings
 settings=Settings.from_env();settings.tasks_enabled=True
 if args.fake:
  if not settings.synthetic:raise ValueError('Fake worker requires synthetic data')
  from performance.fixture import LatencyProvider,FixturePlanner
  # Seed fixture imports require the same isolated environment as the API server.
  app=create_app(settings,LatencyProvider(float(os.getenv('LUCKY_FAKE_LLM_DELAY','.08'))),FixturePlanner())
 else:app=create_app(settings)
 if args.pause_after_provider:
  if not settings.synthetic:raise ValueError('Fault injection requires synthetic mode')
  def pause(ctx):
   from pathlib import Path
   Path(args.pause_after_provider).write_text(json.dumps({'task_id':ctx['id'],'step':ctx['step']}))
   time.sleep(120)
  app.state.provider_manager.journal.after_complete=pause
 worker=Worker(app,app.state.tasks)
 loop=asyncio.new_event_loop();asyncio.set_event_loop(loop)
 for sig in (signal.SIGTERM,signal.SIGINT):loop.add_signal_handler(sig,worker.stop.set)
 loop.run_until_complete(worker.run());loop.close()
if __name__=='__main__':main()
