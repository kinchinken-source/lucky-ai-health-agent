"""Read-only application/Checkpoint restore; any DeepSeek HTTP is prohibited."""
from pathlib import Path
import argparse,json,time
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from backend.planning.rolling import RollingPlanningService
from scripts.acceptance.v26_live_support import build

def run(root):
 root=Path(root).resolve()
 if root.parent!=Path('/tmp') or not root.name.startswith('lucky24-live-v26-'):raise ValueError('Synthetic root required')
 count=lambda:len(json.loads((root/'usage.json').read_text())['requests'])
 before=count();results=[]
 sync,asynchronous=httpx.Client.send,httpx.AsyncClient.send
 def safe(client,request,*a,**kw):
  if (request.url.host or '').endswith('deepseek.com'):raise RuntimeError('Read-only restore forbids model I/O')
  return sync(client,request,*a,**kw)
 async def safe_async(client,request,*a,**kw):
  if (request.url.host or '').endswith('deepseek.com'):raise RuntimeError('Read-only restore forbids model I/O')
  return await asynchronous(client,request,*a,**kw)
 with patch.object(httpx.Client,'send',safe),patch.object(httpx.AsyncClient,'send',safe_async):
  for folder in sorted(root.iterdir()):
   outcome=folder/'result.json';mobile=folder/'browser-product-result.json'
   if not outcome.exists() and not mobile.exists():continue
   data=json.loads((outcome if outcome.exists() else mobile).read_text())
   if outcome.exists() and not data.get('machine_contract_passed'):continue
   app,ledger,accounting=build(root,folder.name)
   try:
    with TestClient(app) as c:
     response=c.get('/api/planning/rolling/cycles');assert response.status_code==200
     cycles=response.json()
     for cy in cycles:
      if not cy['version']:continue
      with app.state.planning.graph(RollingPlanningService(app.state.planning)) as graph:
       state=graph.get_state({'configurable':{'thread_id':'rolling:'+cy['id']+':'+cy['generation_id']}})
      assert state.values.get('operation_id')==cy['generation_id']
      if cy['status']=='awaiting_approval':assert state.next==('approval',)
      results.append(dict(case=folder.name,plan_id=cy['id'],status=cy['status'],published_version=cy['published_version'],checkpoint_next=state.next,stale=cy['stale'],passed=True))
   finally:accounting.__exit__(None,None,None)
 after=count();assert before==after
 result=dict(passed=True,model_requests_before=before,model_requests_after=after,restored=results)
 (root/('restore-results-'+str(time.time_ns())+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2));return result
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);a=p.parse_args();r=run(a.root);print('RESTORED',len(r['restored']),'model requests',r['model_requests_before'],'→',r['model_requests_after'])
