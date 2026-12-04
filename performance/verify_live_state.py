"""Cold process reopen: inspect durable business and checkpoints, replay approvals.
Does not dispatch Agent work and must not create a model request.
"""
import os,sys,json,concurrent.futures
from pathlib import Path
from fastapi.testclient import TestClient

def main():
 root=Path(sys.argv[1]).resolve();name=sys.argv[2];os.environ.update(LUCKY24_LIVE_ROOT=str(root),LUCKY24_SCENARIO=name,LUCKY_SYNTHETIC='1',LUCKY_RAG_INDEX_DIR=str(root/'rag'))
 from performance.live_app import app,ledger
 from backend.planning.rolling import RollingPlanningService
 before=len(json.loads((root/'usage.json').read_text())['requests']);result=dict(synthetic=True,scenario=name)
 with TestClient(app) as c:
  cycles=c.get('/api/planning/rolling/cycles').json();result['cycle_count']=len(cycles);result['published_versions']=[v['published_version'] for v in cycles]
  service=app.state.planning
  if name=='mobile-final':
   assert len(cycles)==2 and all(v['published_version'] is not None for v in cycles)
   result['checkpoints']=[]
   for cy in cycles:
    with service.graph(RollingPlanningService(service)) as graph:state=graph.get_state({'configurable':{'thread_id':'rolling:'+cy['id']+':'+cy['generation_id']}})
    result['checkpoints'].append(dict(plan_id=cy['id'],next=list(state.next)));assert not state.next
   with app.state.store.connect() as db:
    receipt=dict(db.execute("SELECT * FROM planning_operations WHERE kind='decision' AND state='succeeded' ORDER BY rowid DESC LIMIT 1").fetchone());count_before=db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0]
   body=json.loads(receipt['audit_metadata'])|dict(idempotency_key=receipt['request_key']);path='/api/planning/rolling/cycles/'+receipt['plan_id']+'/decisions'
   with concurrent.futures.ThreadPoolExecutor(2) as pool:statuses=list(pool.map(lambda _:c.post(path,json=body).status_code,range(2)))
   assert statuses==[200,200]
   with app.state.store.connect() as db:assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0]==count_before
   result['concurrent_same_approval_receipt_http']=statuses
  else:
   cy=cycles[0];r=c.post('/api/planning/rolling/cycles/'+cy['id']+'/generations',json=dict(idempotency_key=__import__('uuid').uuid4().hex,base_version=cy['version'],expected_cycle_revision=cy['revision']));assert r.status_code==409 and r.json()['error']['code']=='CYCLE_ENDED';result['expired_generation']=r.json()
 after=len(json.loads((root/'usage.json').read_text())['requests']);assert after==before;result.update(passed=True,model_requests_added=0);ledger.save(Path(name+'-cold-restart.json'),result);print('COLD_RESTART',name,True,flush=True)
if __name__=='__main__':main()
