import asyncio
import json
import time
from datetime import timedelta
import pytest
from test_backend import client,record,FakeProvider,call,tool_message
from backend.agent.tools import DESCRIPTIONS,readonly

@pytest.mark.parametrize('name',list(DESCRIPTIONS))
def test_each_tool_empty_database_and_no_writes(client,name):
    store=client.app.state.store
    with store.connect() as db: before='\n'.join(db.iterdump())
    result=asyncio.run(client.app.state.agent.tool(name,'{}'))
    assert 'error' not in result
    with store.connect() as db: assert before=='\n'.join(db.iterdump())

@pytest.mark.parametrize('name',list(DESCRIPTIONS))
def test_each_tool_rejects_model_selected_scope_or_mutation(client,name):
    result=asyncio.run(client.app.state.agent.tool(name,'{"scope":"demo","balance":99999}'))
    assert result['error']['code']=='INVALID_TOOL_ARGUMENTS'

@pytest.mark.parametrize('question,name',[
    ('今天多少步','get_today_health'),('近七天睡眠趋势','get_health_trend'),
    ('宠物心情和等级','get_pet_status'),('金币和背包','get_inventory'),
    ('旅行下一站还差多少步','get_travel_status'),('今天还有哪些任务','get_daily_tasks'),
])
def test_scripted_selection_dispatch_and_parameters(client,question,name):
    # Contract test, not evidence that a real model selected the tool correctly.
    provider=FakeProvider([tool_message(call(name)),{'role':'assistant','content':'已查询实际记录。'}])
    client.app.state.agent.provider=provider
    r=client.post('/api/chat',json={'message':question})
    assert r.status_code==200 and r.json()['tools_used']==[{'name':name,'status':'ok'}]
    assert provider.seen[1][0][-1]['role']=='tool'

@pytest.mark.parametrize('names',[
    ['get_today_health','get_pet_status'],['get_inventory','get_daily_tasks'],
    ['get_health_trend','get_travel_status','get_daily_tasks'],
])
def test_multi_tool_queries(client,names):
    client.app.state.agent.provider=FakeProvider([tool_message(*(call(n,id=n) for n in names)),{'role':'assistant','content':'查询完成。'}])
    r=client.post('/api/chat',json={'message':'请汇总这些状态'})
    assert r.status_code==200 and [t['name'] for t in r.json()['tools_used']]==names

def test_trend_missing_demo_and_real(client):
    record(client,steps=8000,sleep_hours=None)
    record(client,date=str(client.app.state.store.today()-timedelta(days=1)),steps=999999,source='demo')
    result=asyncio.run(client.app.state.agent.tool('get_health_trend','{}'))
    assert len(result['days'])==7
    assert result['metrics']['steps']=={'observed_days':1,'mean':8000}
    assert result['metrics']['sleep_hours']=={'observed_days':0,'mean':None}
    assert result['days'][-2]['is_demo']

def test_demo_playground_not_visible_to_real_tools(client):
    client.post('/api/game/demo/reset',json={'stage':'adult','species':'cat'})
    inv=asyncio.run(client.app.state.agent.tool('get_inventory','{}'))
    trip=asyncio.run(client.app.state.agent.tool('get_travel_status','{}'))
    assert inv['balance']==0 and inv['inventory']==[] and not inv['is_demo']
    assert trip['unlocked'] is False and trip['current'] is None

def test_pet_mood_and_tasks_reuse_rules_readonly(client):
    client.post('/api/pets',json={'name':'Lucky','species':'dog'})
    client.post('/api/pets/interact')
    pet=asyncio.run(client.app.state.agent.tool('get_pet_status','{}'))
    tasks=asyncio.run(client.app.state.agent.tool('get_daily_tasks','{}'))
    assert pet['mood']=='开心被陪伴'
    assert next(t for t in tasks['tasks'] if t['id']=='daily_pet_interaction')['completed']

def test_readonly_connection_denies_sql_write(client):
    import sqlite3
    with readonly(client.app.state.store) as db:
        with pytest.raises(sqlite3.OperationalError):db.execute("UPDATE game_state SET balance=999")

def test_new_tool_timeout_and_no_private_error(client,monkeypatch):
    from backend.agent.tools import BusinessTools
    monkeypatch.setattr(BusinessTools,'execute',lambda *a:time.sleep(.03))
    client.app.state.settings.tool_timeout=.001
    assert asyncio.run(client.app.state.agent.tool('get_inventory','{}'))['error']['code']=='TOOL_TIMEOUT'

def test_repeated_calls_still_bound_by_budget(client):
    client.app.state.agent.provider=FakeProvider([tool_message(*(call('get_inventory',id=str(i)) for i in range(7)))])
    r=client.post('/api/chat',json={'message':'重复查询直到无限次'})
    assert r.status_code==502 and r.json()['error']['code']=='TOOL_LIMIT'

def test_inventory_and_travel_return_populated_sqlite_state(client):
    from uuid import uuid4
    client.post('/api/pets',json={'name':'旅行Lucky','species':'dog'})
    assert record(client,active_kcal=15000).status_code==200
    purchase=client.post('/api/shop/purchases',json={'item_id':'snack_fish','request_id':str(uuid4())})
    assert purchase.status_code==200
    inventory=asyncio.run(client.app.state.agent.tool('get_inventory','{}'))
    assert inventory['balance']==purchase.json()['shop']['balance']
    assert inventory['inventory'][0]['item_id']=='snack_fish' and inventory['inventory'][0]['quantity']==1
    assert client.post('/api/travel/trips',json={'route_id':'zhengzhou_wuhan','request_id':str(uuid4())}).status_code==200
    record(client,steps=36000,active_kcal=15000)
    travel=asyncio.run(client.app.state.agent.tool('get_travel_status','{}'))
    assert travel['next_city']=='武汉' and travel['remaining_game_steps']==28000
    assert travel['current']['completed_nodes']==1
    with client.app.state.store.connect() as db: before='\n'.join(db.iterdump())
    asyncio.run(client.app.state.agent.tool('get_travel_status','{}'))
    with client.app.state.store.connect() as db: assert before=='\n'.join(db.iterdump())
