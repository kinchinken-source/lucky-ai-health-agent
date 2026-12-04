"""SIGKILL a real synthetic Worker after its first billed response is saved.
A second process must replay that response, not buy it again.
"""
from pathlib import Path
import os,sys,json,subprocess,signal,time,sqlite3,hashlib
from uuid import uuid4
from performance.faults import wait_for

def main():
 root=Path(sys.argv[1]).resolve();os.environ.update(LUCKY24_LIVE_ROOT=str(root),LUCKY24_SCENARIO='real-crash',LUCKY_SYNTHETIC='1',LUCKY_RAG_INDEX_DIR=str(root/'rag'),PYTHONDONTWRITEBYTECODE='1',TMPDIR=str(root))
 from performance.live_app import app,ledger
 from fastapi.testclient import TestClient
 if (root/'real-crash-result.json').exists():raise RuntimeError('Refuse automatic paid crash rerun')
 repo=Path(__file__).resolve().parents[1];worker=None;result=dict(synthetic=True);marker=root/'real-provider-completed.json';started=time.perf_counter()
 def count():return len(json.loads((root/'usage.json').read_text())['requests'])
 def launch(pause=False):
  log=(root/('real-worker-before-kill.log' if pause else 'real-worker-after-restart.log')).open('w');env=os.environ.copy()
  if pause:env['LUCKY24_PAUSE_AFTER_PROVIDER']=str(marker)
  return subprocess.Popen(['bwrap','--ro-bind','/','/','--bind',str(root),str(root),'--proc','/proc','--dev','/dev','--chdir',str(repo),str(repo/'.venv-2/bin/python'),'-B','-m','performance.live_app'],env=env,stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,start_new_session=True)
 try:
  with TestClient(app) as c:
   assert c.post('/api/pets',json={'name':'Synthetic Crash Lucky','species':'cat'}).status_code==201
   assert c.post('/api/health/daily',json={'date':str(app.state.store.today()),'steps':4321}).status_code==200
   before=count();body={'idempotency_key':str(uuid4()),'kind':'chat','payload':{'message':'这是合成恢复测试。请查询今天健康记录和宠物状态，说明缺失指标是未知，只描述记录，不给健康建议。'}}
   task=c.post('/api/tasks',json=body).json();worker=launch(True);wait_for(marker.exists,120);assert count()==before+1
   os.killpg(worker.pid,signal.SIGKILL);worker.wait(timeout=10);worker=launch(False)
   def done():
    d=c.get('/api/tasks/'+task['id']).json();return d if d['state'] not in ('queued','running') else None
   recovered=wait_for(done,120);result['task']=recovered;assert recovered['state']=='succeeded' and recovered['attempts']==2,recovered
   with app.state.store.connect() as db:
    rows=[dict(r) for r in db.execute('SELECT step,state,request_hash FROM task_provider_calls WHERE task_id=? ORDER BY step',(task['id'],))];messages=db.execute('SELECT COUNT(*) FROM messages WHERE conversation_id=?',(recovered['result']['conversation_id'],)).fetchone()[0]
   assert count()-before==len(rows) and messages==2 and all(r['state']=='completed' for r in rows)
   first=json.loads((root/f'requests/{before+1:03}-request.json').read_text());all_bodies=[json.loads(p.read_text()) for p in (root/'requests').glob('*-request.json')];assert sum(v==first for v in all_bodies)==1
   result.update(passed=True,actual_requests=count()-before,journal_steps=rows,messages=messages,first_request_billed_once=True,recovery_seconds=time.perf_counter()-started)
 except Exception as e:result.update(passed=False,error_type=type(e).__name__,error=str(e)[:1200]);raise
 finally:
  ledger.save(Path('real-crash-result.json'),result)
  if worker and worker.poll() is None:os.killpg(worker.pid,signal.SIGINT);worker.wait(timeout=25)
 print('REAL_WORKER_CRASH',result['passed'],result.get('actual_requests'),flush=True)
if __name__=='__main__':main()
