import os,sys,json
from pathlib import Path
from datetime import timedelta
from uuid import uuid4
from fastapi.testclient import TestClient
from performance.fixture import app
root=Path(os.environ['LUCKY24_ROOT'])
with TestClient(app) as c:
 c.post('/api/pets',json=dict(name='Synthetic Load Lucky',species='cat'))
 store=app.state.store;now=store.today()
 with store.connect() as db:
  db.executemany('INSERT OR IGNORE INTO daily_health VALUES(1,?,?,?,?,\'manual\',0)',[(str(now-timedelta(days=i)),4000+i%200,150+i%20,7+i%2*.2) for i in range(730)])
  for n in range(100):
   cid=str(uuid4());db.execute('INSERT INTO conversations VALUES(?,1)',(cid,))
   db.executemany('INSERT INTO messages(conversation_id,role,content) VALUES(?,?,?)',[(cid,'user' if i%2==0 else 'assistant','synthetic historical message') for i in range(20)])
 c.put('/api/planning/profile',json=dict(age_years=34,adult_confirmed=True,general_lifestyle_confirmed=True,suitability_confirmed=True,available_minutes=[30]*7,training_days=[0,1,3,4,5],structured_constraints=dict(confirmed=True,legacy_reviewed=True,equipment_known=True,equipment_ids=['wall','chair','dumbbell'],experience_confirmed=True,allergy_status='known')))
 goal=c.post('/api/planning/rolling/goals',json=dict(contract_version='planning-v2.3',title='合成负载：基础力量',primary_domain='activity',focus='strength')).json()
 r=c.post('/api/planning/rolling/cycles',json=dict(idempotency_key=str(uuid4()),goal_id=goal['id'],start_date=str(now)));assert r.status_code==201,r.text
 cy=r.json();body=dict(idempotency_key=str(uuid4()),action='approve',version=cy['version'],generation_id=cy['generation_id'],snapshot_digest=cy['snapshot_digest'],expected_cycle_revision=cy['revision'],evidence_reviewed=True)
 r=c.post('/api/planning/rolling/cycles/'+cy['id']+'/decisions',json=body);assert r.status_code==200,r.text
 (root/'seed.json').write_text(json.dumps(dict(plan_id=cy['id'],approval=body,data=dict(health_days=730,conversations=100,messages=2000)),indent=2))
print('SYNTHETIC_SEED_OK')
