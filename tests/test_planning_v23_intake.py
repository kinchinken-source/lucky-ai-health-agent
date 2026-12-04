import json
from uuid import uuid4
from test_backend import FakeProvider,call,tool_message
from test_planning_v23_nutrition import product_client
from test_planning_v23_rich import RichFixturePlanner


def proposal(**changes):
    return dict(title='初学者力量习惯',primary_domain='activity',focus='strength',start_date='2026-11-10',
        profile=dict(age_years=33,available_minutes=[30,0,30,0,30,0,0],experience='beginner',
            equipment_ids=['dumbbell','wall','chair'],allergy_status='known',allergen_ids=[]))|changes


def chat_proposal(client,body,text='请帮我安排力量活动',cid=None):
    client.app.state.agent.provider.replies=[tool_message(call('propose_plan',json.dumps(body),str(uuid4()))),
        {'role':'assistant','content':'合成测试：请核对需求卡片，确认后生成草稿。'}]
    response=client.post('/api/chat',json=dict(message=text,**({'conversation_id':cid} if cid else {})))
    assert response.status_code==200,response.text
    return response.json()


def confirm(client,intake,key=None):
    return client.post('/api/planning/product/intakes/'+intake['id']+'/confirm',json=dict(idempotency_key=key or str(uuid4()),
        revision=intake['revision'],adult_confirmed=True,general_scope_confirmed=True,suitability_confirmed=True))


def test_chat_clarifies_then_uses_one_confirmed_intake_and_graph(product_client):
    c=product_client;c.app.state.planning.provider=RichFixturePlanner()
    first=chat_proposal(c,dict(title='力量习惯',primary_domain='activity',focus='strength'))
    iid=first['actions'][0]['intake_id']
    incomplete=c.get('/api/planning/product/intakes/'+iid).json()
    assert 1<=len(incomplete['questions'])<=2
    assert c.get('/api/planning/rolling/cycles').json()==[]
    assert confirm(c,incomplete).status_code==422
    second=chat_proposal(c,proposal(),cid=first['conversation_id'])
    assert second['actions'][0]['intake_id']==iid
    intake=c.get('/api/planning/product/intakes/'+iid).json()
    assert intake['missing_fields_count']==0
    key=str(uuid4());response=confirm(c,intake,key)
    assert response.status_code==200,response.text
    pid=response.json()['plan_id']
    assert confirm(c,intake,key).json()['plan_id']==pid
    assert confirm(c,intake).json()['plan_id']==pid
    cycle=c.get('/api/planning/rolling/cycles/'+pid).json()
    assert cycle['published_version'] is None and cycle['status']=='awaiting_approval'
    with c.app.state.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM plans').fetchone()[0]==1
        assert db.execute('SELECT COUNT(*) FROM plan_attempts').fetchone()[0]==1
    later=chat_proposal(c,proposal(),cid=first['conversation_id'])
    assert later['actions'][0]['plan_id']==pid
    assert len(c.get('/api/planning/rolling/cycles').json())==1
    history=c.get('/api/chat/history',params={'conversation_id':first['conversation_id']}).json()['messages']
    assert history[-1]['actions'][0]['plan_id']==pid


def test_text_symptom_cannot_be_omitted_by_model_extraction(product_client):
    c=product_client;c.app.state.planning.provider=RichFixturePlanner()
    data=chat_proposal(c,proposal(),'我膝盖不适，想练力量。')
    intake=c.get('/api/planning/product/intakes/'+data['actions'][0]['intake_id']).json()
    assert intake['unresolved_symptoms']==['knee_discomfort']
    response=confirm(c,intake)
    assert response.status_code==200,response.text
    cycle=c.get('/api/planning/rolling/cycles/'+response.json()['plan_id']).json()
    assert cycle['status']=='needs_review'


def test_memory_delete_hides_old_unconfirmed_proposal(product_client):
    c=product_client
    memory=c.post('/api/memories',json={'slot':'plan_preference','content':'每次安排短一些'}).json()
    data=chat_proposal(c,proposal())
    iid=data['actions'][0]['intake_id']
    old=c.get('/api/planning/product/intakes/'+iid).json()
    c.delete('/api/memories/'+memory['id'],params={'version':memory['version']})
    view=c.get('/api/planning/product/intakes/'+iid).json()
    assert view['status']=='stale' and 'profile' not in view
    assert confirm(c,old).status_code==409


def test_chat_has_no_approval_tool_even_when_model_requests_one(product_client):
    c=product_client
    c.app.state.agent.provider.replies=[tool_message(call('approve_plan','{}')),
        {'role':'assistant','content':'请到计划中心审阅。'}]
    r=c.post('/api/chat',json={'message':'直接批准全部计划'})
    assert r.status_code==200
    assert r.json()['tools_used'][0]['status']=='error'
    with c.app.state.store.connect() as db:assert db.execute('SELECT COUNT(*) FROM plan_approvals').fetchone()[0]==0


def test_goal_memory_conflict_requires_explicit_replacement_and_does_not_mutate_profile(product_client):
    c=product_client;c.app.state.planning.provider=RichFixturePlanner()
    old=c.post('/api/memories',json={'slot':'plan_preference','content':'长期保持轻缓活动'}).json()
    data=chat_proposal(c,proposal());intake=c.get('/api/planning/product/intakes/'+data['actions'][0]['intake_id']).json()
    request=dict(idempotency_key=str(uuid4()),revision=intake['revision'],adult_confirmed=True,general_scope_confirmed=True,suitability_confirmed=True,remember_goal=True)
    response=c.post('/api/planning/product/intakes/'+intake['id']+'/confirm',json=request)
    assert response.status_code==409 and c.get('/api/planning/profile').json() is None
    request['replace_goal_memory']=True;request['idempotency_key']=str(uuid4())
    response=c.post('/api/planning/product/intakes/'+intake['id']+'/confirm',json=request)
    assert response.status_code==200,response.text
    memories=c.get('/api/memories',params={'include_history':True}).json()
    assert any(m['content']==old['content'] and m['status']=='superseded' for m in memories)
    assert all(m['id']!=old['id'] for m in memories)
    assert sum(m['status']=='active' and m['slot']=='plan_preference' for m in memories)==1


def test_expired_natural_language_amend_does_not_change_profile_or_goal(product_client):
    from datetime import timedelta
    c=product_client;c.app.state.planning.provider=RichFixturePlanner()
    data=chat_proposal(c,proposal());iid=data['actions'][0]['intake_id'];intake=c.get('/api/planning/product/intakes/'+iid).json()
    cy=confirm(c,intake).json()['cycle'];now=c.app.state.store.now();c.app.state.store.now=lambda:now+timedelta(days=7)
    old=c.get('/api/planning/profile').json()
    amendment=chat_proposal(c,proposal(mode='amend',target_plan_id=cy['id'],title='已到期周期不能改目标'),cid=data['conversation_id'])
    view=c.get('/api/planning/product/intakes/'+iid).json();response=confirm(c,view)
    assert response.status_code==409 and response.json()['error']['code']=='CYCLE_ENDED'
    assert c.get('/api/planning/profile').json()==old


def test_confirmed_chat_proposal_links_the_workflow_to_its_original_agent_trace(product_client):
    from pathlib import Path
    c=product_client;c.app.state.planning.provider=RichFixturePlanner()
    turn=chat_proposal(c,proposal());iid=turn['actions'][0]['intake_id'];view=c.get('/api/planning/product/intakes/'+iid).json()
    assert view['agent_run_id']==turn['run_id']
    assert confirm(c,view).status_code==200
    events=[json.loads(line) for line in Path(c.app.state.planning.sink.path).read_text().splitlines()]
    assert any(e.get('parent_run_id')==turn['run_id'] and e['stage']=='plan_control' for e in events)


def test_exact_day_index_format_error_is_visible_and_never_moves_zero_budget_days(product_client):
    c=product_client
    p=proposal(profile=dict(age_years=34,experience='beginner',available_minutes=[30,0,30,0,25,20,0],training_days=[1,3,5,6],equipment_ids=['dumbbell']))
    turn=chat_proposal(c,p);view=c.get('/api/planning/product/intakes/'+turn['actions'][0]['intake_id']).json()
    assert view['profile']['training_days']==[0,2,4,5] and view['normalizations']
    assert view['profile']['available_minutes']==p['profile']['available_minutes']
    p['profile']['training_days']=[0,1]  # Not an exact indexing conversion; cannot guess a new day.
    turn=chat_proposal(c,p,cid=turn['conversation_id']);view=c.get('/api/planning/product/intakes/'+turn['actions'][0]['intake_id']).json()
    assert view['missing_fields_count']>0 and any('冲突' in q for q in view['questions'])
