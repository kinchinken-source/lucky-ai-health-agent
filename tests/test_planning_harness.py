"""All databases/providers are synthetic; no paid or formal-service requests."""
import json
import time
import subprocess
import sys
from pathlib import Path
from uuid import uuid4
import pytest
from test_planning_workflow import client, prepare, start, approve
from backend.planning.provider import DemoPlanner
from backend.errors import AppError


class CorrectablePlanner(DemoPlanner):
    def __init__(self, mode='once'):self.calls=0;self.mode=mode;self.feedback=[]
    def generate(self, ctx, correction=None):
        self.calls+=1;self.feedback.append(correction)
        if self.mode=='network':raise AppError(503,'MODEL_UNAVAILABLE','synthetic failure')
        if self.calls==1 or self.mode=='always':return '{bad json',{'prompt_tokens':12,'completion_tokens':3,'total_tokens':15}
        return super().generate(ctx,correction)


def test_one_correction_token_trace_and_privacy(client):
    svc=client.app.state.planning;provider=CorrectablePlanner();svc.provider=provider
    p=start(client)
    assert provider.calls==2 and provider.feedback[0] is None and provider.feedback[1]
    assert p['status']=='awaiting_approval' and p['runs'][0]['status']=='awaiting_approval'
    events=[json.loads(l) for l in svc.sink.path.read_text().splitlines()]
    terminal=next(e for e in events if e['event']=='terminal')
    assert terminal['run_id']==p['runs'][0]['run_id']
    assert terminal['known_total_tokens']==15 and terminal['unknown_usage_requests']==1
    assert {'context','rag','llm','plan_approval'}<={e['stage'] for e in events}
    assert 'synthetic regular habits' not in svc.sink.path.read_text()
    # Inspect serialized checkpoint bytes only in this newly created test DB.
    assert b'synthetic regular habits' not in svc.checkpoint_path.read_bytes()


def test_bad_json_stops_after_one_correction_then_resume_same_plan(client):
    svc=client.app.state.planning;provider=CorrectablePlanner('always');svc.provider=provider
    gid=prepare(client)
    response=client.post('/api/planning/plans',json={'goal_id':gid,'idempotency_key':str(uuid4())})
    assert response.status_code==422 and provider.calls==2
    p=svc.list()[0];assert p['status']=='failed' and p['version']==0
    svc.provider=DemoPlanner()
    recovered=approve(client,p,action='resume')
    assert recovered.status_code==200,recovered.text
    assert recovered.json()['id']==p['id'] and recovered.json()['status']=='awaiting_approval'


def test_provider_failure_is_not_automatically_retried(client):
    svc=client.app.state.planning;provider=CorrectablePlanner('network');svc.provider=provider
    gid=prepare(client)
    response=client.post('/api/planning/plans',json={'goal_id':gid,'idempotency_key':str(uuid4())})
    assert response.status_code==503 and provider.calls==1
    assert svc.list()[0]['runs'][0]['error_code']=='MODEL_UNAVAILABLE'


def test_plan_lease_prevents_concurrent_approval_and_records_cancel(client):
    p=start(client);svc=client.app.state.planning
    with svc.lease(p['id']):
        assert approve(client,p).status_code==409
    assert svc.get(p['id'])['status']=='awaiting_approval'
    cancelled=approve(client,p,action='cancel').json()
    assert cancelled['status']=='cancelled'
    assert cancelled['runs'][-1]['action']=='cancel'
    assert approve(client,p).status_code==409


def test_sigkill_restart_recovers_pending_checkpoint(tmp_path):
    script='''
import json,sys,time
from pathlib import Path
from uuid import uuid4
from backend.config import Settings
from backend.database.store import Store
from backend.planning.service import PlanningService
from backend.planning.provider import DemoPlanner
from backend.planning.models import Profile,Goal,StartPlan,Decision
p=Path(sys.argv[1]);s=Store(p,'Asia/Shanghai');s.initialize()
svc=PlanningService(s,Settings(db_path=p,synthetic=True),DemoPlanner());svc.initialize()
if sys.argv[2]=='start':
 svc.repo.save_profile(Profile(available_minutes=[20]*7,adult_confirmed=True,general_lifestyle_confirmed=True))
 g=svc.repo.create_goal(Goal(title='synthetic kill recovery',start_date='2026-11-04'))
 out=svc.start(StartPlan(goal_id=g['id'],idempotency_key=uuid4()))
 print(json.dumps({'id':out['id'],'status':out['status']}),flush=True)
 time.sleep(60)
else:
 out=svc.decide(sys.argv[3],Decision(version=1,action='approve',idempotency_key=uuid4(),evidence_reviewed=True))
 print(json.dumps({'id':out['id'],'status':out['status']}),flush=True)
'''
    import os
    env={k:v for k,v in os.environ.items() if 'KEY' not in k and 'TOKEN' not in k}
    proc=subprocess.Popen([sys.executable,'-c',script,str(tmp_path/'kill.db'),'start'],stdout=subprocess.PIPE,text=True,env=env)
    try:
        import select
        assert select.select([proc.stdout],[],[],20)[0], 'subprocess did not reach interrupt'
        pending=json.loads(proc.stdout.readline());assert pending['status']=='awaiting_approval'
        proc.kill();proc.wait(timeout=5);assert proc.returncode<0
        resumed=subprocess.run([sys.executable,'-c',script,str(tmp_path/'kill.db'),'resume',pending['id']],capture_output=True,text=True,check=True,timeout=20,env=env)
        assert json.loads(resumed.stdout)=={'id':pending['id'],'status':'published'}
    finally:
        if proc.poll() is None:proc.kill();proc.wait(timeout=5)


def test_invalid_user_edit_is_422_and_never_creates_version(client):
    p=start(client);p['draft']['days'][0]['items'][0]['minutes']=100
    r=client.put(f"/api/planning/plans/{p['id']}/draft",json={'version':1,'draft':p['draft']})
    assert r.status_code==422
    assert client.app.state.planning.get(p['id'])['version']==1


def test_additive_planning_migration_preserves_existing_records(tmp_path):
    from backend.database.store import Store
    from backend.models.schemas import DailyInput
    from backend.config import Settings
    from backend.planning.service import PlanningService
    s=Store(tmp_path/'migration.db','Asia/Shanghai');s.initialize()
    s.save_health(DailyInput(date=s.today(),steps=555))
    cid=str(uuid4());s.save_turn(cid,'synthetic prior question','synthetic answer',synthetic=True)
    with s.connect() as db:
        before=[tuple(r) for r in db.execute('SELECT * FROM messages')]
        coins=[tuple(r) for r in db.execute('SELECT * FROM coin_ledger')]
        assert db.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0]==6
    svc=PlanningService(s,Settings(db_path=s.path,synthetic=True),DemoPlanner());svc.initialize();svc.initialize()
    with s.connect() as db:
        assert [tuple(r) for r in db.execute('SELECT * FROM messages')]==before
        assert [tuple(r) for r in db.execute('SELECT * FROM coin_ledger')]==coins
        assert db.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0]==9
    assert s.day(s.today())['steps']==555


def test_planning_uses_confirmed_new_memory_slots_and_excludes_demo_days(client):
    for slot,content in [('plan_preference','晚上安排'),('feedback_preference','每周简短复盘')]:
        assert client.post('/api/memories',json={'slot':slot,'content':content}).status_code==201
    assert client.post('/api/health/daily',json={'date':str(client.app.state.store.today()),'steps':9999,'source':'demo'}).status_code==200
    p=start(client);ctx=client.app.state.planning.context(p['id'])
    assert ctx['health']['excluded_demo_days']==1
    assert all(not d['is_demo'] for d in ctx['health']['days'])
    encoded=json.dumps(ctx['memory_context'],ensure_ascii=False)
    assert '晚上安排' in encoded and '每周简短复盘' in encoded
