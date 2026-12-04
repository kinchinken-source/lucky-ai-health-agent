"""One-host shared breaker; half-open allows one fenced probe."""
import time
from uuid import uuid4
from backend.errors import AppError
from backend.observability.performance import observe

class Circuit:
 def __init__(self,repo,threshold=3,cooldown=2,probe_timeout=50):self.repo,self.threshold,self.cooldown,self.probe_timeout=repo,threshold,cooldown,probe_timeout
 def enter(self):
  now=time.time();owner=str(uuid4())
  with self.repo.connect() as db:
   db.execute('BEGIN IMMEDIATE')
   db.execute("INSERT OR IGNORE INTO provider_circuit VALUES('deepseek','closed',0,0,NULL)")
   r=db.execute("SELECT * FROM provider_circuit WHERE name='deepseek'").fetchone()
   if r['state']=='closed':return None
   if r['until_at']>now:raise AppError(503,'PROVIDER_CIRCUIT_OPEN','模型服务暂时熔断，请稍后查询原任务，避免重复提交。')
   db.execute("UPDATE provider_circuit SET state='half_open',owner=?,until_at=? WHERE name='deepseek'",(owner,now+self.probe_timeout));observe('circuit.half_open',0);return owner
 def success(self,owner):
  with self.repo.connect() as db:
   db.execute('BEGIN IMMEDIATE');r=db.execute("SELECT * FROM provider_circuit WHERE name='deepseek'").fetchone()
   if r and (r['state']=='closed' or r['state']=='half_open' and r['owner']==owner):
    db.execute("UPDATE provider_circuit SET state='closed',failures=0,until_at=0,owner=NULL WHERE name='deepseek'");observe('circuit.closed',0)
 def failure(self,owner):
  with self.repo.connect() as db:
   db.execute('BEGIN IMMEDIATE');r=db.execute("SELECT * FROM provider_circuit WHERE name='deepseek'").fetchone()
   if not r:return
   failures=r['failures']+1
   if r['state']=='closed' and failures>=self.threshold or r['state']=='half_open' and r['owner']==owner:
    db.execute("UPDATE provider_circuit SET state='open',failures=?,until_at=?,owner=NULL WHERE name='deepseek'",(failures,time.time()+self.cooldown));observe('circuit.open',0)
   elif r['state']=='closed':db.execute("UPDATE provider_circuit SET failures=? WHERE name='deepseek'",(failures,))
 def abandon(self,owner):
  # Local admission/DB failure says nothing about upstream health.
  with self.repo.connect() as db:
   db.execute("UPDATE provider_circuit SET state='open',until_at=?,owner=NULL WHERE name='deepseek' AND state='half_open' AND owner=?",(time.time(),owner))
 def state(self):
  with self.repo.connect() as db:
   r=db.execute("SELECT state,failures,until_at FROM provider_circuit WHERE name='deepseek'").fetchone();return dict(r) if r else dict(state='closed',failures=0,until_at=0)
