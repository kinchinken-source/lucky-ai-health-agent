import json
import os
import subprocess
import sys
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from test_backend import FakeProvider


@pytest.fixture
def client(tmp_path):
    settings=Settings(db_path=tmp_path/'plan.db',synthetic=True,planning_enabled=True,planning_demo=True)
    # Preserve the original V1/V2 workflow suite and assertions as legacy regression.
    # Default V2.1 path is covered separately by test_planning_v21.py.
    from backend.planning.provider import DemoPlanner
    with TestClient(create_app(settings,FakeProvider(),planning_provider=DemoPlanner()),raise_server_exceptions=False) as c:
        yield c


def prepare(client,weeks=4):
    assert client.put('/api/planning/profile',json={'available_minutes':[20]*7,'adult_confirmed':True,'general_lifestyle_confirmed':True}).status_code==200
    return client.post('/api/planning/goals',json={'title':'synthetic regular habits','weeks':weeks,'start_date':'2026-11-04'}).json()['id']


def start(client,gid=None):
    gid=gid or prepare(client)
    r=client.post('/api/planning/plans',json={'goal_id':gid,'idempotency_key':str(uuid4())})
    assert r.status_code==201,r.text
    return r.json()


def approve(client,plan,key=None,**changes):
    return client.post('/api/planning/plans/'+plan['id']+'/decision',json={
        'version':plan['version'],'action':'approve','idempotency_key':key or str(uuid4()),'evidence_reviewed':True,**changes})


def test_draft_edit_approval_idempotency(client):
    p=start(client)
    assert p['status']=='awaiting_approval' and p['published_version'] is None
    assert len(p['draft']['days'])==7 and len(p['draft']['weekly_outline'])==4
    draft=p['draft'];draft['days'][0]['items'][0]['title']='User edited choice'
    r=client.put(f"/api/planning/plans/{p['id']}/draft",json={'version':1,'draft':draft})
    assert r.status_code==200,r.text
    assert approve(client,p).status_code==409
    p=r.json();key=str(uuid4())
    assert approve(client,p,key).json()['status']=='published'
    assert approve(client,p,key).status_code==200
    assert approve(client,p).status_code==409
    with client.app.state.store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0]==1


@pytest.mark.parametrize('change',['profile','health','memory'])
def test_context_changes_reject_approval_and_hide_old_draft(client,change):
    p=start(client)
    if change=='profile':
        body=client.get('/api/planning/profile').json();body['constraints']='changed'
        assert client.put('/api/planning/profile',json=body).status_code==200
    elif change=='health':
        client.post('/api/health/daily',json={'date':str(client.app.state.store.today()),'steps':100})
    else:
        m=client.post('/api/memories',json={'slot':'activity','content':'散步'}).json()
        client.delete('/api/memories/'+m['id'],params={'version':m['version']})
    assert approve(client,p).status_code==409
    result=client.get('/api/planning/plans/'+p['id']).json()
    assert result['stale'] and result['draft'] is None


def test_pause_resume_cancel_and_missing_information(client):
    assert client.post('/api/planning/plans',json={'goal_id':str(uuid4()),'idempotency_key':str(uuid4())}).status_code==422
    p=start(client)
    def action(name):return approve(client,p,action=name).json()
    assert action('pause')['status']=='paused'
    assert approve(client,p).status_code==422
    assert action('resume')['status']=='awaiting_approval'
    assert action('cancel')['status']=='cancelled'
    assert approve(client,p).status_code==409


def test_database_failure_rolls_back_approval_and_can_retry(client):
    p=start(client);key=str(uuid4())
    with client.app.state.store.connect() as db:
        db.execute("CREATE TRIGGER fail_publish BEFORE UPDATE OF published_version ON plans BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
    assert approve(client,p,key).status_code==503
    with client.app.state.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM plan_approvals').fetchone()[0]==0
        db.execute('DROP TRIGGER fail_publish')
    r=approve(client,p,action='resume')
    assert r.status_code==200,r.text
    assert r.json()['status']=='published'


def test_checkpoint_survives_actual_process_exit(tmp_path):
    # Process 1 exits completely after interrupt; process 2 loads the same checkpoint.
    script='''
import json,sys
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
 g=svc.repo.create_goal(Goal(title='synthetic restart',start_date='2026-11-04'))
 out=svc.start(StartPlan(goal_id=g['id'],idempotency_key=uuid4()))
else:
 out=svc.decide(sys.argv[3],Decision(version=1,action='approve',idempotency_key=uuid4(),evidence_reviewed=True))
print(json.dumps({'id':out['id'],'status':out['status']}))
'''
    env={k:v for k,v in os.environ.items() if k not in ('DEEPSEEK_API_KEY','OPENAI_API_KEY','LANGSMITH_API_KEY')}
    first=subprocess.run([sys.executable,'-c',script,str(tmp_path/'restart.db'),'start'],capture_output=True,text=True,check=True,env=env)
    p=json.loads(first.stdout);assert p['status']=='awaiting_approval'
    second=subprocess.run([sys.executable,'-c',script,str(tmp_path/'restart.db'),'resume',p['id']],capture_output=True,text=True,check=True,env=env)
    resumed=json.loads(second.stdout)
    assert resumed=={'id':p['id'],'status':'published'}
