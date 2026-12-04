import asyncio
import json
import sqlite3
from datetime import timedelta
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from backend.errors import AppError
from backend.models.schemas import PetCreate

class FakeProvider:
    def __init__(self, replies=None):
        self.replies=list(replies or [{'role':'assistant','content':'你好，我是 Lucky。'}])
        self.seen=[]
    async def complete(self,messages,allow_tools):
        self.seen.append((json.loads(json.dumps(messages)),allow_tools))
        reply=self.replies.pop(0)
        if isinstance(reply,Exception): raise reply
        return reply, {'prompt_tokens':10,'completion_tokens':5,'total_tokens':15}
    async def close(self): pass

def call(name='get_today_health',arguments='{}',id='call-1'):
    return {'id':id,'type':'function','function':{'name':name,'arguments':arguments}}
def tool_message(*calls): return {'role':'assistant','content':None,'tool_calls':list(calls)}

@pytest.fixture
def client(tmp_path):
    app=create_app(Settings(db_path=tmp_path/'test.db'),FakeProvider())
    with TestClient(app) as c: yield c

def record(client,**changes):
    data=dict(date=str(client.app.state.store.today()),steps=8000,active_kcal=400,sleep_hours=7)
    return client.post('/api/health/daily',json={**data,**changes})

def test_healthcheck_no_key(client):
    r=client.get('/api/healthcheck')
    assert r.status_code==200 and not r.json()['llm_configured']

def test_pet_create_persists_and_duplicate_rejected(client):
    assert client.get('/api/pets/current').json()=={'pet':None}
    assert client.post('/api/pets',json={'name':'豆豆','species':'dog'}).status_code==201
    assert client.get('/api/pets/current').json()['pet']['name']=='豆豆'
    assert client.post('/api/pets',json={'name':'二号','species':'cat'}).status_code==409
    with client.app.state.store.connect() as db: assert db.execute('select count(*) from pets').fetchone()[0]==1

@pytest.mark.parametrize('payload',[{'name':' ','species':'cat'},{'name':'A','species':'fish'},{'name':'A','species':'dog','level':99}])
def test_pet_validation(client,payload): assert client.post('/api/pets',json=payload).status_code==422

@pytest.mark.parametrize('changes',[{'steps':-1},{'active_kcal':-1},{'sleep_hours':25},{'steps':1.5},{'steps':True},{'steps':'8000'},{'date':'bad'},{'steps':None,'active_kcal':None,'sleep_hours':None}])
def test_health_validation(client,changes): assert record(client,**changes).status_code==422

def test_future_date(client): assert record(client,date=str(client.app.state.store.today()+timedelta(days=1))).status_code==422

def test_upsert_not_sum_and_partial_unknown(client):
    assert record(client).status_code==200
    assert record(client).status_code==200
    assert record(client,steps=9000,active_kcal=None,sleep_hours=0).status_code==200
    day=client.get('/api/health/summary').json()['days'][-1]
    assert day['steps']==9000 and day['active_kcal'] is None and day['sleep_hours']==0
    with client.app.state.store.connect() as db: assert db.execute('select count(*) from daily_health').fetchone()[0]==1

def test_demo_conflict_requires_confirmation(client):
    assert record(client,source='demo').json()['is_demo']
    assert record(client,source='manual').status_code==409
    assert client.app.state.store.day(client.app.state.store.today())['source']=='demo'
    r=record(client,source='manual',confirm_replace=True)
    assert r.status_code==200 and not r.json()['is_demo']

def test_summary_seven_days_missing_unknown(client):
    summary=client.get('/api/health/summary').json()
    assert len(summary['days'])==7 and summary['timezone']=='Asia/Shanghai'
    assert all(d['steps'] is None and not d['recorded'] for d in summary['days'])

def test_actual_db_tool_roundtrip_and_history(client):
    record(client)
    provider=FakeProvider([tool_message(call()),{'role':'assistant','content':'你今天记录了8000步。'}])
    client.app.state.agent.provider=provider
    r=client.post('/api/chat',json={'message':'我今天走了多少步？'})
    assert r.status_code==200
    result=r.json();assert result['tools_used']==[{'name':'get_today_health','status':'ok'}]
    tool=json.loads(provider.seen[1][0][-1]['content'])
    assert tool['steps']==8000 and tool['active_kcal']==400 and tool['sleep_hours']==7
    cid=result['conversation_id']
    history=client.get('/api/chat/history',params={'conversation_id':cid}).json()['messages']
    assert [m['role'] for m in history]==['user','assistant']
    assert history[1]['content']==result['reply']

def test_pet_tool_and_unknown_health(client):
    client.post('/api/pets',json={'name':'咪咪','species':'cat'})
    agent=client.app.state.agent
    assert asyncio.run(agent.tool('get_pet_status','{}'))['pet']['name']=='咪咪'
    data=asyncio.run(agent.tool('get_today_health','{}'))
    assert not data['recorded'] and data['steps'] is None

@pytest.mark.parametrize('args',['[]','null','{bad','{"user_id":2}','{"date":"2026-01-01"}'])
def test_tool_parameter_validation(client,args):
    assert asyncio.run(client.app.state.agent.tool('get_today_health',args))['error']['code']=='INVALID_TOOL_ARGUMENTS'

def test_unknown_tool(client): assert asyncio.run(client.app.state.agent.tool('delete_data','{}'))['error']['code']=='UNKNOWN_TOOL'

def test_tool_database_failure_safe(client,monkeypatch):
    def fail(*a): raise sqlite3.OperationalError('SECRET_INTERNAL_PATH')
    monkeypatch.setattr(client.app.state.store,'day',fail)
    result=asyncio.run(client.app.state.agent.tool('get_today_health','{}'))
    assert result['error']['code']=='TOOL_FAILED' and 'SECRET' not in str(result)

def test_tool_timeout(client,monkeypatch):
    import time
    monkeypatch.setattr(client.app.state.store,'pet',lambda:time.sleep(.05))
    client.app.state.settings.tool_timeout=.001
    assert asyncio.run(client.app.state.agent.tool('get_pet_status','{}'))['error']['code']=='TOOL_TIMEOUT'

def test_max_tool_calls_and_no_history_on_failure(client):
    client.app.state.agent.provider=FakeProvider([tool_message(*(call(id=str(i)) for i in range(7)))])
    response=client.post('/api/chat',json={'message':'查询'})
    assert response.status_code==502 and response.json()['error']['code']=='TOOL_LIMIT'
    with client.app.state.store.connect() as db: assert db.execute('select count(*) from messages').fetchone()[0]==0

def test_final_round_disables_tools(client):
    provider=FakeProvider([tool_message(call(id=str(i))) for i in range(6)]+[{'role':'assistant','content':'已查询。'}])
    client.app.state.agent.provider=provider
    assert client.post('/api/chat',json={'message':'查询'}).status_code==200
    assert provider.seen[-1][1] is False and len(provider.seen)==7

def test_conversation_boundaries(client):
    store=client.app.state.store
    first,second=str(uuid4()),str(uuid4())
    store.save_turn(first,'first private','first reply');store.save_turn(second,'second private','second reply')
    provider=FakeProvider();client.app.state.agent.provider=provider
    assert client.post('/api/chat',json={'conversation_id':first,'message':'继续'}).status_code==200
    assert 'second private' not in str(provider.seen)
    assert client.get('/api/chat/history',params={'conversation_id':str(uuid4())}).status_code==404
    assert client.post('/api/chat',json={'conversation_id':str(uuid4()),'message':'继续'}).status_code==404
    assert client.get('/api/chat/history').status_code==422

def test_model_failure_does_not_write_partial_turn(client):
    client.app.state.agent.provider=FakeProvider([AppError(502,'MODEL_UNAVAILABLE','AI 服务不可用')])
    assert client.post('/api/chat',json={'message':'测试'}).status_code==502
    with client.app.state.store.connect() as db:
        assert db.execute('select count(*) from messages').fetchone()[0]==0
        assert db.execute('select count(*) from conversations').fetchone()[0]==0

def test_unconfigured_real_provider(tmp_path):
    with TestClient(create_app(Settings(db_path=tmp_path/'no-key.db'))) as c:
        assert c.get('/api/healthcheck').status_code==200
        assert c.post('/api/chat',json={'message':'你好'}).status_code==503

def test_persistence_across_app_restart(tmp_path):
    settings=Settings(db_path=tmp_path/'persist.db')
    with TestClient(create_app(settings,FakeProvider())) as c:
        c.post('/api/pets',json={'name':'Lucky','species':'cat'});record(c)
        cid=c.post('/api/chat',json={'message':'你好'}).json()['conversation_id']
    with TestClient(create_app(settings,FakeProvider())) as c:
        assert c.get('/api/pets/current').json()['pet']['species']=='cat'
        assert c.get('/api/health/summary').json()['days'][-1]['steps']==8000
        assert len(c.get('/api/chat/history',params={'conversation_id':cid}).json()['messages'])==2

def test_recent_history_bounded(client):
    cid=str(uuid4());store=client.app.state.store
    for n in range(15):store.save_turn(cid,f'q{n}',f'a{n}')
    history=store.history(cid)
    assert len(history)==20 and history[0]['content']=='q5'

def test_agent_deadline(client):
    class Slow(FakeProvider):
        async def complete(self,*a): await asyncio.sleep(.1)
    client.app.state.agent.provider=Slow();client.app.state.settings.agent_timeout=.001
    assert client.post('/api/chat',json={'message':'你好'}).json()['error']['code']=='AGENT_TIMEOUT'

def test_database_errors_have_safe_http_feedback(client,monkeypatch):
    def fail():raise sqlite3.OperationalError('private database path')
    monkeypatch.setattr(client.app.state.store,'pet',fail)
    r=client.get('/api/pets/current')
    assert r.status_code==503 and r.json()['error']['code']=='DATABASE_UNAVAILABLE'
    assert 'private database path' not in r.text

def test_validation_does_not_echo_private_input(client):
    r=client.post('/api/chat',json={'message':'sensitive-example','conversation_id':'not-a-uuid'})
    assert r.status_code==422 and 'sensitive-example' not in r.text
