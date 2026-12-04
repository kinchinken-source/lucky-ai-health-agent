"""Executable failure evidence on isolated services and a real separate worker."""
from pathlib import Path
import os,json,tempfile,subprocess,time,signal,sqlite3,sys,socket
import httpx
from uuid import uuid4
REPO=Path(__file__).resolve().parents[1];PY=REPO/'.venv-2/bin/python'

def wait_for(fn,timeout=15):
 end=time.time()+timeout
 while time.time()<end:
  result=fn()
  if result:return result
  time.sleep(.05)
 raise TimeoutError('Bounded fault assertion did not become true')

def main():
 root=Path(tempfile.mkdtemp(prefix='lucky24-fault-'));base=Path(os.getenv('LUCKY24_RESULTS_DIR','/tmp/lucky24-results'));base.mkdir(exist_ok=True,parents=True);(base/'fault-root.txt').write_text(str(root));result={'synthetic':True,'cases':[]}
 env=os.environ|{'PYTHONPATH':str(REPO),'PYTHONDONTWRITEBYTECODE':'1','DEEPSEEK_API_KEY':'','OPENAI_API_KEY':'','LUCKY24_ROOT':str(root),'LUCKY_DB_PATH':str(root/'synthetic.sqlite'),'LUCKY_SYNTHETIC':'1','LUCKY_SYNTHETIC_DATE':'2026-11-12','LUCKY_PLANNING_ENABLED':'1','LUCKY_PLANNING_ROLLING_ENABLED':'1','LUCKY_AGENT_PRODUCT_ENABLED':'1','LUCKY_PERFORMANCE_ENABLED':'1','LUCKY_PERFORMANCE_RUN_ID':'faults','LUCKY_PERFORMANCE_WORKLOAD':'fault','LUCKY_PERFORMANCE_PATH':str(root/'metrics.jsonl'),'LUCKY_CONCURRENCY_ENABLED':'1','LUCKY_TASKS_ENABLED':'1','LUCKY_WORKER_LEASE_SECONDS':'5','LUCKY_WORKER_CONCURRENCY':'1','LUCKY_TASK_QUEUE_SIZE':'2','LUCKY_DB_WAL':os.getenv('LUCKY_DB_WAL','1'),'LUCKY_CONTEXT_BUDGET':'32000','TMPDIR':str(root)}
 handles=[]
 def launch(args,name,extra=None):
  log=(root/(name+'.log')).open('w');handles.append(log)
  cmd=['bwrap','--ro-bind','/','/','--bind',str(root),str(root),'--proc','/proc','--dev','/dev','--chdir',str(REPO),str(PY),'-B',*args]
  return subprocess.Popen(cmd,env=env|(extra or {}),stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
 def stop(p,hard=False):
  if p and p.poll() is None:os.killpg(p.pid,signal.SIGKILL if hard else signal.SIGTERM);p.wait(timeout=15)
 with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
 server=launch(['-m','uvicorn','performance.fixture:app','--host','127.0.0.1','--port',str(port),'--no-access-log'],'api');worker=None;standby=None
 client=httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=10)
 def ready():
  try:return client.get('/api/healthcheck').status_code==200
  except httpx.HTTPError:return False
 def submit(message,key=None):return client.post('/api/tasks',json={'idempotency_key':key or str(uuid4()),'kind':'chat','payload':{'message':message}})
 def terminal(tid):
  d=client.get('/api/tasks/'+tid).json();return d if d['state'] in ('succeeded','failed','cancelled','needs_review','awaiting_approval') else None
 try:
  wait_for(ready);client.post('/api/pets',json={'name':'Synthetic Worker','species':'cat'})
  key=str(uuid4());a=submit('合成任务：查询今天记录与宠物',key).json();assert submit('合成任务：查询今天记录与宠物',key).json()['id']==a['id'];b=submit('second').json();full=submit('third');assert full.status_code==429 and full.headers.get('retry-after')
  assert client.post('/api/tasks/'+b['id']+'/cancel').json()['state']=='cancelled'
  result['cases'].append({'name':'queue_bound_duplicate_and_cancel','passed':True,'full_http':full.status_code})
  worker=launch(['-m','backend.tasks.worker','--fake'],'worker-normal')
  done=wait_for(lambda:terminal(a['id']));assert done['state']=='succeeded',done
  receipt=done['result'];assert len(receipt['tools_used'])==2
  before=client.get('/api/tasks/'+a['id']).json();assert submit('合成任务：查询今天记录与宠物',key).json()['state']=='succeeded'
  with sqlite3.connect(root/'synthetic.sqlite') as db:assert db.execute('SELECT COUNT(*) FROM messages WHERE conversation_id=?',(receipt['conversation_id'],)).fetchone()[0]==2
  result['cases'].append({'name':'separate_worker_task_and_reply_once','passed':True,'result_state':done['state']})
  stop(worker);worker=None
  # Kill after a complete Provider response is durably journaled but before the Agent can continue.
  marker=root/'provider-completed.json';c=submit('合成恢复任务：查询今天记录与宠物').json();worker=launch(['-m','backend.tasks.worker','--fake','--pause-after-provider',str(marker)],'worker-kill')
  wait_for(marker.exists);standby=launch(['-m','backend.tasks.worker','--fake'],'worker-standby');recovery_started=time.monotonic();stop(worker,True);worker=standby;standby=None
  recovered=wait_for(lambda:terminal(c['id']),30);assert recovered['state']=='succeeded',recovered
  with sqlite3.connect(root/'synthetic.sqlite') as db:
   calls=db.execute('SELECT COUNT(*) FROM task_provider_calls WHERE task_id=?',(c['id'],)).fetchone()[0];msgs=db.execute('SELECT COUNT(*) FROM messages WHERE conversation_id=?',(recovered['result']['conversation_id'],)).fetchone()[0]
  assert calls==2 and msgs==2 and recovered['attempts']==2,(calls,msgs,recovered)
  result['cases'].append({'name':'two_worker_processes_sigkill_cached_response_recovery','passed':True,'attempts':recovered['attempts'],'provider_journal_steps':calls,'messages':msgs,'recovery_seconds':time.monotonic()-recovery_started})
  stop(worker);worker=None
  # Unknown in-flight Provider result is held for review, never resubmitted.
  d=submit('合成未知结果：查询记录').json();worker=launch(['-m','backend.tasks.worker','--fake'],'worker-unknown',{'LUCKY_FAKE_LLM_DELAY':'3'})
  def reserved():
   with sqlite3.connect(root/'synthetic.sqlite') as db:return db.execute("SELECT 1 FROM task_provider_calls WHERE task_id=? AND state='reserved'",(d['id'],)).fetchone()
  wait_for(reserved);stop(worker,True);worker=launch(['-m','backend.tasks.worker','--fake'],'worker-hold')
  held=wait_for(lambda:terminal(d['id']),30);assert held['state']=='needs_review' and held['error_code']=='PROVIDER_OUTCOME_UNKNOWN',held
  result['cases'].append({'name':'unknown_provider_outcome_no_automatic_rebill','passed':True,'state':held['state'],'code':held['error_code']})
  # Losing the HTTP response after submission does not lose the job or duplicate its reply.
  network_key=str(uuid4());payload=json.dumps({'kind':'chat','idempotency_key':network_key,'payload':{'message':'合成网络断开后恢复查询'}}).encode()
  wire=b'POST /api/tasks HTTP/1.1\r\nHost: 127.0.0.1:'+str(port).encode()+b'\r\nContent-Type: application/json\r\nContent-Length: '+str(len(payload)).encode()+b'\r\nConnection: close\r\n\r\n'+payload
  with socket.create_connection(('127.0.0.1',port)) as dropped:dropped.sendall(wire)
  def persisted():
   with sqlite3.connect(root/'synthetic.sqlite') as db:return db.execute('SELECT id FROM durable_tasks WHERE request_key=?',(network_key,)).fetchone()
  original=wait_for(persisted)[0];retry=submit('合成网络断开后恢复查询',network_key).json();assert retry['id']==original
  completed=wait_for(lambda:terminal(original));assert completed['state']=='succeeded',completed
  result['cases'].append({'name':'http_response_lost_same_idempotency_key','passed':True,'task_id_unchanged':True,'final_state':completed['state']})
  # Resume a queued cancellation with the original task identity.
  resumed=client.post('/api/tasks/'+b['id']+'/resume').json();assert resumed['id']==b['id']
  assert wait_for(lambda:terminal(b['id']))['state']=='succeeded'
  refused=client.post('/api/tasks/'+d['id']+'/resume');assert refused.status_code==409
  result['cases'].append({'name':'explicit_resume_safe_cancel_but_unknown_held','passed':True,'unknown_http':refused.status_code})
  # Busy timeout is bounded; it is reported as 503 with retry guidance.
  with sqlite3.connect(root/'synthetic.sqlite') as locked:
   locked.execute('BEGIN IMMEDIATE');start=time.perf_counter();r=client.post('/api/health/daily',json={'date':'2026-11-12','steps':5000});elapsed=time.perf_counter()-start;locked.rollback()
  assert r.status_code==503 and elapsed<4,(r.status_code,elapsed)
  result['cases'].append({'name':'sqlite_lock_timeout','passed':True,'http':r.status_code,'seconds':elapsed})
  result['passed']=True
 except Exception as e:
  result.update(passed=False,error_type=type(e).__name__,error=str(e)[:1500]);raise
 finally:
  (root/'fault-results.json').write_text(json.dumps(result,indent=2));stop(standby);stop(worker);stop(server);client.close()
 print('FAULT_RESULTS',root,flush=True)
if __name__=='__main__':main()
