from uuid import uuid4
from test_planning_workflow import client, start, approve
from backend.planning.skills import SkillRegistry


def test_execution_corrections_and_next_week_never_publish_automatically(client):
    p=start(client);assert approve(client,p).status_code==200
    prefix=f"/api/planning/plans/{p['id']}"
    body={'day':1,'status':'skipped','note':'synthetic schedule conflict','actual_minutes':None,'version':0}
    assert client.post(prefix+'/execution',json=body).status_code==200
    assert client.post(prefix+'/execution',json=body).status_code==409
    body.update(day=2)
    assert client.post(prefix+'/execution',json=body).status_code==200
    key=str(uuid4())
    r=client.post(prefix+'/review',json={'idempotency_key':key,'feedback':'安排太满'});assert r.status_code==200,r.text
    data=r.json();assert data['review']['unrecorded']==5 and data['review']['counts']['skipped']==2
    nxt=data['next_plan'];assert nxt['status']=='awaiting_approval'
    assert nxt['draft']['days'][0]['items'][0]['minutes']==10
    assert client.get(prefix).json()['status']=='published'
    assert client.post(prefix+'/review',json={'idempotency_key':key,'feedback':'安排太满'}).json()['next_plan']['id']==nxt['id']
    assert client.post(prefix+'/review',json={'idempotency_key':key,'feedback':'不同反馈'}).status_code==409
    assert approve(client,nxt,action='reject').json()['status']=='rejected'
    assert client.get(prefix).json()['published_version']==1


def test_skill_discovery_and_bounded_triggering():
    registry=SkillRegistry();meta=registry.metadata()
    assert len(meta)==4 and all('instructions' not in s for s in meta)
    assert [s['id'] for s in registry.select('strength')]==['training','evidence']
    assert [s['id'] for s in registry.select('general',True)]==['review']
    import pytest
    with pytest.raises(ValueError):registry.load('../../script')


def test_plan_preference_remains_pending_until_confirmed(client):
    store=client.app.state.store
    store.save_turn(str(uuid4()),'我的计划偏好是晚上安排','synthetic',synthetic=True)
    memory=client.get('/api/memories').json()
    assert memory[0]['slot']=='plan_preference' and memory[0]['status']=='pending'
