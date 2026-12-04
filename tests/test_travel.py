from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from test_backend import FakeProvider

@pytest.fixture
def client(tmp_path):
    app=create_app(Settings(db_path=tmp_path/'travel.db'),FakeProvider());app.state.store.now=lambda:datetime(2026,10,15,4,tzinfo=timezone.utc)
    with TestClient(app) as c:
        c.post('/api/pets',json={'name':'Traveler','species':'cat'})
        yield c

def health(c,steps=1000,kcal=15000,offset=0,**kw):
    return c.post('/api/health/daily',json=dict(date=str(c.app.state.store.today()+timedelta(days=offset)),steps=steps,active_kcal=kcal,**kw))
def travel(c,scope='real'):
    r=c.get('/api/travel',params={'scope':scope});assert r.status_code==200,r.text
    return r.json()
def start(c,route='zhengzhou_luoyang',key=None,scope='real',**kw):
    return c.post('/api/travel/trips',params={'scope':scope},json=dict(route_id=route,request_id=str(key or uuid4()),**kw))
def city_coins(c):
    return [e for e in c.get('/api/coins/ledger').json() if e['event_type'] in ('city','travel')]


def test_minor_locked_permanent_adult_unlock(client):
    assert not travel(client)['unlocked']
    assert start(client).status_code==409
    health(client);health(client,kcal=0)
    assert travel(client)['unlocked']
    assert start(client).status_code==200
    assert client.get('/api/pets/current').json()['pet']['stage']=='adult'


def test_start_snapshot_excludes_history_and_day_baseline(client):
    health(client,steps=900000,offset=-1,kcal=100)
    health(client,steps=10000)
    s=start(client).json()['travel'];assert s['current']['start_steps']==10000
    assert s['current']['eligible_steps']==0 and s['current']['node_progress']==0
    health(client,steps=12000);s=travel(client);assert s['current']['eligible_steps']==2000
    health(client,steps=12000);assert travel(client)['current']['eligible_steps']==2000
    health(client,steps=8000);assert travel(client)['current']['node_progress']==0
    health(client,steps=13000);assert travel(client)['current']['node_progress']==3000
    health(client,steps=1000000,offset=-1);assert travel(client)['current']['node_progress']==3000


def test_unknown_start_day_cannot_be_backfilled_as_new_activity(client):
    health(client,steps=None)
    assert start(client).json()['travel']['current']['start_steps'] is None
    health(client,steps=100000);assert travel(client)['current']['eligible_steps']==0
    client.app.state.store.now=lambda:datetime(2026,10,16,4,tzinfo=timezone.utc)
    health(client,steps=28000,kcal=0);s=travel(client)
    assert s['current'] is None and s['history'][0]['eligible_steps']==28000


def test_multinode_rewards_once_and_souvenir_unlock(client):
    health(client);start(client,'zhengzhou_wuhan')
    health(client,steps=57000);s=travel(client)
    assert s['current'] is None and s['history'][0]['completed_nodes']==2
    assert s['history'][0]['total_target']==56000
    assert {c['id'] for c in s['cities'] if c['unlocked']}=={'xinyang','wuhan'}
    assert len([e for e in s['events'] if e['kind']=='city'])==2
    before=city_coins(client);assert sum(e['amount'] for e in before)==140
    health(client,steps=57000);health(client,steps=1000);health(client,steps=57000)
    assert city_coins(client)==before
    product=next(p for p in client.get('/api/shop').json()['products'] if p['item_id']=='postcard_wuhan')
    assert product['unlocked']
    assert client.post('/api/shop/purchases',json={'item_id':'postcard_wuhan','request_id':str(uuid4())}).status_code==200


def test_revision_syncs_unfinished_node_without_reusing_completed_progress(client):
    health(client);start(client,'zhengzhou_wuhan')
    health(client,steps=31000);s=travel(client)
    assert s['current']['completed_nodes']==1 and s['current']['node_progress']==2000
    assert s['current']['current_node']=='wuhan'
    health(client,steps=2000);s=travel(client)
    assert s['current']['completed_nodes']==1 and s['current']['node_progress']==0
    assert next(c for c in s['cities'] if c['id']=='xinyang')['unlocked']
    health(client,steps=31000);assert travel(client)['current']['node_progress']==2000
    assert len(city_coins(client))==1


def test_post_start_historical_revision_and_cross_midnight(client):
    health(client);start(client,'zhengzhou_wuhan')
    client.app.state.store.now=lambda:datetime(2026,10,15,16,tzinfo=timezone.utc)
    health(client,steps=12000,kcal=0);assert travel(client)['current']['eligible_steps']==12000
    client.app.state.store.now=lambda:datetime(2026,10,17,4,tzinfo=timezone.utc)
    health(client,steps=4000,kcal=0);assert travel(client)['current']['eligible_steps']==16000
    health(client,steps=1000,kcal=0,offset=-1);assert travel(client)['current']['eligible_steps']==5000


def test_same_day_next_trip_no_old_overflow_and_no_repeat_destination_bonus(client):
    health(client);start(client);health(client,steps=80000)
    assert travel(client)['current'] is None
    first_coins=city_coins(client);assert sum(e['amount'] for e in first_coins)==120
    assert start(client).json()['travel']['current']['start_steps']==80000
    health(client,steps=80000);assert travel(client)['current']['eligible_steps']==0
    health(client,steps=108000);assert len(travel(client)['history'])==2
    assert city_coins(client)==first_coins


def test_start_idempotency_validation_and_concurrency(client):
    health(client);key=uuid4();r=start(client,key=key);assert r.status_code==200
    again=start(client,key=key);assert again.json()['replayed'] and again.json()['trip_id']==r.json()['trip_id']
    assert start(client,route='zhengzhou_wuhan',key=key).status_code==409
    assert start(client,steps=100000).status_code==422
    assert start(client).status_code==409
    assert start(client,key='bad').status_code==422


def test_simultaneous_start_creates_one_active_trip(client):
    health(client)
    with ThreadPoolExecutor(max_workers=6) as pool:results=list(pool.map(lambda _:start(client),range(6)))
    assert sum(r.status_code==200 for r in results)==1
    assert sum(r.status_code==409 for r in results)==5


def test_trip_snapshot_keeps_original_threshold_and_route(client):
    health(client);start(client)
    from backend.services.travel_config import travel_config
    cfg=travel_config();old=cfg.steps_per_waypoint
    try:
        cfg.steps_per_waypoint=7
        health(client,steps=1008)
        assert travel(client)['current']['route']['steps_per_waypoint']==28000
        assert travel(client)['current']['eligible_steps']==8
    finally:cfg.steps_per_waypoint=old


def test_city_settlement_failure_rolls_back_record_rewards_progress(client):
    health(client);start(client)
    with client.app.state.store.connect() as db:
        db.execute("CREATE TRIGGER fail_city BEFORE INSERT ON travel_events WHEN NEW.kind='city' BEGIN SELECT RAISE(ABORT,'private city failure'); END")
    r=health(client,steps=29000);assert r.status_code==503 and 'private city failure' not in r.text
    assert travel(client)['current']['eligible_steps']==0
    assert client.app.state.store.day(client.app.state.store.today())['steps']==1000
    assert city_coins(client)==[]


def test_demo_travel_shop_reset_isolation_and_manual_demo_exclusion(client):
    health(client);start(client,'zhengzhou_wuhan');before=travel(client);shop_before=client.get('/api/shop').json()
    client.post('/api/game/demo/reset',json={'stage':'adult','species':'dog'})
    assert start(client,'zhengzhou_wuhan',scope='demo').status_code==200
    r=client.post('/api/game/demo/steps',json={'steps':62000});assert r.status_code==200,r.text
    assert r.json()['history'][0]['completed_nodes']==2
    assert client.post('/api/shop/purchases?scope=demo',json={'item_id':'postcard_wuhan','request_id':str(uuid4())}).status_code==200
    assert travel(client)==before and client.get('/api/shop').json()==shop_before
    client.post('/api/game/demo/reset',json={'stage':'baby','species':'cat','funds':'empty'})
    demo=travel(client,'demo');assert demo['history']==[] and demo['events']==[] and not any(c['unlocked'] for c in demo['cities'])
    assert client.get('/api/shop?scope=demo').json()['inventory']==[]
    health(client,steps=100000,source='demo',confirm_replace=True)
    assert travel(client)['current']['eligible_steps']==0
    assert client.post('/api/game/demo/steps',json={'steps':-1}).status_code==422
    assert client.post('/api/game/demo/steps',json={'steps':True}).status_code==422


def test_diary_is_explicit_stub_and_routes_sourced(client):
    assert client.get('/api/travel/diary').json()['available'] is False
    s=travel(client)
    assert all(c['source_url'].startswith('https://') and '.gov.cn/' in c['source_url'] for c in s['cities'])
    assert [r['stops'][-1]['id'] for r in s['routes']]==['luoyang','wuhan']
