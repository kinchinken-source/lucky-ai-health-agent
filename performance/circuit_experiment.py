"""Same synthetic outage sequence, breaker off/on; never calls a remote API."""
from pathlib import Path
import json,tempfile,time
from backend.config import Settings
from backend.tasks.repository import TaskRepository
from backend.tasks.provider import ManagedProvider,ProviderJournal
from backend.tasks.admission import Admission

def main():
 root=Path(tempfile.mkdtemp(prefix='lucky24-circuit-'));results=[]
 for enabled in (False,True):
  repo=TaskRepository(root/('on.sqlite' if enabled else 'off.sqlite'));repo.initialize();s=Settings(db_path=repo.path,synthetic=True,circuit_enabled=enabled,circuit_threshold=3,circuit_cooldown=.08,provider_retries=0);m=ManagedProvider(Admission(repo,s),s,ProviderJournal(repo));actual=0;errors=[];start=time.perf_counter()
  def outage():
   nonlocal actual
   actual+=1;time.sleep(.05);e=Exception('synthetic pre-accept 503');e.status_code=503;e.before_accept=True;raise e
  for _ in range(8):
   try:m.sync_call(outage,{'synthetic':True})
   except Exception as e:errors.append(getattr(e,'code','UPSTREAM_503'))
  elapsed=time.perf_counter()-start
  row=dict(enabled=enabled,logical_requests=8,upstream_attempts=actual,elapsed_ms=elapsed*1000,errors=errors,states=[])
  if enabled:
   row['states'].append(m.breaker.state());time.sleep(.1)
   probe=m.breaker.enter();row['states'].append(m.breaker.state());m.breaker.success(probe);row['states'].append(m.breaker.state());assert [x['state'] for x in row['states']]==['open','half_open','closed']
  results.append(row)
 assert results[0]['upstream_attempts']==8 and results[1]['upstream_attempts']==3
 (root/'results.json').write_text(json.dumps(results,indent=2));print(root)
if __name__=='__main__':main()
