"""Budgeted V2.5 regression wrapper for the existing real acceptance runners.
No replacement Provider or business logic. Requires LUCKY25_ALLOW_PAID=1.
"""
from pathlib import Path
import os,tempfile,json,subprocess,sys

REOPEN='''
import os,json
from pathlib import Path
from fastapi.testclient import TestClient
from performance.live_app import app,ledger,ROOT,name
from backend.planning.rolling import RollingPlanningService
import httpx
_sync=httpx.Client.send
_async=httpx.AsyncClient.send
def sync_send(client,request,*a,**kw):
 if (request.url.host or '').endswith('deepseek.com'):raise RuntimeError('Read-only restore prohibits model I/O')
 return _sync(client,request,*a,**kw)
async def async_send(client,request,*a,**kw):
 if (request.url.host or '').endswith('deepseek.com'):raise RuntimeError('Read-only restore prohibits model I/O')
 return await _async(client,request,*a,**kw)
httpx.Client.send=sync_send;httpx.AsyncClient.send=async_send
before=len(json.loads((ROOT/'usage.json').read_text())['requests'])
with TestClient(app) as c:
 cycles=c.get('/api/planning/rolling/cycles').json();assert len(cycles)==1,cycles
 cycle=cycles[0];assert cycle['published_version'] is None and cycle['status'] in ('awaiting_approval','needs_review')
 with app.state.planning.graph(RollingPlanningService(app.state.planning)) as graph:
  state=graph.get_state({'configurable':{'thread_id':'rolling:'+cycle['id']+':'+cycle['generation_id']}})
  assert state.values.get('operation_id')==cycle['generation_id']
  if cycle['status']=='awaiting_approval':assert state.next==('approval',),state.next
 after=len(json.loads((ROOT/'usage.json').read_text())['requests']);assert before==after
 ledger.save(Path(name+'-reopened.json'),dict(passed=True,plan_id=cycle['id'],status=cycle['status'],checkpoint_next=state.next,model_requests_before=before,model_requests_after=after,published_version=None))
'''

def reopen_existing(root):
 root=Path(root).resolve()
 if root.parent!=Path('/tmp') or not root.name.startswith('lucky24-live-v25-'):raise ValueError('Dedicated V25 synthetic root required')
 repo=Path(__file__).resolve().parents[1];py=str(repo/'.venv-2/bin/python');out=[]
 import time
 stamp=str(time.time_ns())
 for name in ('activity-strength-live','nutrition-balanced-live','activity-mobility-live'):
  env=os.environ|{'LUCKY_SYNTHETIC':'1','TMPDIR':str(root),'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','LUCKY24_LIVE_ROOT':str(root),'LUCKY24_SCENARIO':name,'LUCKY_RAG_INDEX_DIR':str(root/'rag'),'LUCKY_DB_CONNECTION_CACHE':'1','LUCKY_DB_WRITE_FAIRNESS':'1','PYTHONPATH':str(repo)}
  with (root/(name+'-reopen-'+stamp+'.log')).open('w') as log:r=subprocess.run(['bwrap','--ro-bind','/','/','--bind',str(root),str(root),'--proc','/proc','--dev','/dev','--chdir',str(repo),py,'-B','-c',REOPEN],env=env,stdout=log,stderr=subprocess.STDOUT)
  out.append(dict(scenario=name,reopen_exit=r.returncode))
 (root/('v25-reopen-exits-'+stamp+'.json')).write_text(json.dumps(out,indent=2))
 if any(x['reopen_exit'] for x in out):raise RuntimeError('Read-only restore failed; inspect saved logs')
 return out

def main():
 if os.getenv('LUCKY25_ALLOW_PAID')!='1':raise RuntimeError('Explicit paid acceptance switch required')
 from performance import live
 from performance.live_support import Ledger
 from backend.observability.pricing import SOURCE
 root=Path(tempfile.mkdtemp(prefix='lucky24-live-v25-'))
 limits=dict(budget_cny=5,request_limit=40,concurrency=3,price_source=SOURCE,price_checked='2026-11-13',stop=None,requests=[])
 (root/'usage.json').write_text(json.dumps(limits));(root/'usage.json').chmod(0o600)
 (root/'v25-started').write_text('one-shot')
 results=Path(os.getenv('LUCKY24_RESULTS_DIR','/tmp/lucky25-results'));results.mkdir(exist_ok=True,parents=True);(results/'v25-live-root.txt').write_text(str(root))
 class BudgetLedger(Ledger):
  def save(self,path,data):
   if str(path)=='preflight.json':data=data|{k:limits[k] for k in ('budget_cny','request_limit','concurrency')}
   super().save(path,data)
 live.Ledger=BudgetLedger;sys.argv=[sys.argv[0],str(root)];live.main()
 usage=json.loads((root/'usage.json').read_text())
 if usage['stop'] or not usage['requests']:raise RuntimeError('PAID_ACCEPTANCE_STOP: '+str(usage['stop'] or 'preflight'))
 repo=Path(live.REPO);py=str(repo/'.venv-2/bin/python');out=[]
 for module in ('performance.live_followup','performance.live_crash'):
  if json.loads((root/'usage.json').read_text())['stop']:break
  with (root/(module.rsplit('.',1)[-1]+'-runner.log')).open('w') as log:r=subprocess.run([py,'-B','-m',module,str(root)],cwd=repo,stdout=log,stderr=subprocess.STDOUT)
  out.append(dict(module=module,exit=r.returncode))
 # Recreate each application and read the actual interrupted LangGraph state.
 # No graph invoke, task resume, approval, or model call is permitted here.

 out+=reopen_existing(root)
 (root/'v25-regression-exits.json').write_text(json.dumps(out,indent=2))
 if any(x.get('exit',0) or x.get('reopen_exit',0) for x in out):raise RuntimeError('Live regression failed; inspect saved results')
 print('V25_LIVE_COMPLETE',root,flush=True)
if __name__=='__main__':
 if len(sys.argv)==3 and sys.argv[1]=='--reopen-only':
  reopen_existing(Path(sys.argv[2]));print('READ_ONLY_RESTORE_PASSED',flush=True)
 else:main()
