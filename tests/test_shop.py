from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from test_backend import FakeProvider

@pytest.fixture
def client(tmp_path):
    app=create_app(Settings(db_path=tmp_path/'shop.db'),FakeProvider())
    with TestClient(app) as c:
        c.post('/api/pets',json={'name':'Shop','species':'dog'})
        yield c

def fund(c,steps=500000,kcal=100000):
    assert c.post('/api/health/daily',json={'date':str(c.app.state.store.today()),'steps':steps,'active_kcal':kcal}).status_code==200

def buy(c,item='snack_fish',key=None,scope='real',**extra):
    return c.post('/api/shop/purchases',params={'scope':scope},json={'item_id':item,'request_id':str(key or uuid4()),**extra})

def test_purchase_inventory_signed_ledger_and_idempotency(client):
    fund(client);key=uuid4()
    first=buy(client,key=key);assert first.status_code==200,first.text
    s=first.json()['shop'];assert s['balance']==600 and s['inventory'][0]['quantity']==1
    again=buy(client,key=key).json();assert again['replayed'] and again['purchase_id']==first.json()['purchase_id']
    assert again['shop']['balance']==600 and len(again['shop']['purchases'])==1
    assert buy(client,item='toy_ball',key=key).status_code==409
    entries=client.get('/api/coins/ledger').json();assert entries[0]['amount']==-20 and sum(x['amount'] for x in entries)==600
    assert client.get('/api/game/summary').json()['balance']==600
    assert buy(client).json()['shop']['inventory'][0]['quantity']==2


def test_no_funds_no_inventory_or_purchase(client):
    r=buy(client);assert r.status_code==409 and r.json()['error']['code']=='INSUFFICIENT_COINS'
    s=client.get('/api/shop').json();assert s['balance']==0 and s['inventory']==s['purchases']==[]


def test_server_price_validation_and_nonrepeatable(client):
    fund(client)
    assert buy(client,price=1).status_code==422
    assert buy(client,quantity=100).status_code==422
    assert buy(client,key='not-uuid').status_code==422
    assert buy(client,item='not_found').status_code==404
    assert buy(client,item='clothing_scarf').json()['shop']['balance']==440
    r=buy(client,item='clothing_scarf');assert r.status_code==409 and r.json()['error']['code']=='ALREADY_OWNED'


def test_city_limited_and_catalog_categories(client):
    fund(client)
    r=buy(client,item='souvenir_postcard');assert r.status_code==409 and r.json()['error']['code']=='CITY_LOCKED'
    s=client.get('/api/shop').json()
    assert {x['category'] for x in s['products']}=={'food','toy','clothing','furniture','decor','souvenir'}
    assert not next(x for x in s['products'] if x['item_id']=='souvenir_postcard')['unlocked']
    with client.app.state.store.connect() as db:db.execute("INSERT INTO city_unlocks VALUES('real','luoyang','2026-10-15',20)")
    assert buy(client,item='souvenir_postcard').status_code==200


def test_concurrent_buy_and_same_key(client):
    fund(client,steps=10000,kcal=0) # 20 coins
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(lambda _:buy(client),range(8)))
    assert sum(r.status_code==200 for r in results)==1
    assert client.get('/api/shop').json()['balance']==0
    fund(client)
    key=uuid4()
    with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(lambda _:buy(client,key=key),range(8)))
    assert all(r.status_code==200 for r in results)
    s=client.get('/api/shop').json();assert len(s['purchases'])==2 and s['balance']==580


def test_transaction_rollback_on_inventory_failure(client):
    fund(client)
    with client.app.state.store.connect() as db:
        db.execute("CREATE TRIGGER inventory_fail BEFORE INSERT ON inventory BEGIN SELECT RAISE(ABORT,'private failure'); END")
    r=buy(client);assert r.status_code==503 and 'private failure' not in r.text
    s=client.get('/api/shop').json();assert s['balance']==620 and not s['purchases'] and not s['inventory']
    assert all(e['amount']>0 for e in client.get('/api/coins/ledger').json())


def test_demo_funding_reset_and_isolation(client):
    fund(client);before=client.get('/api/shop').json()
    for mode in ('standard','empty'):
        r=client.post('/api/game/demo/reset',json={'stage':'adult','species':'dog','funds':mode})
        assert r.status_code==200,r.text
        assert r.json()['balance']==(3000 if mode=='standard' else 0)
        bought=buy(client,scope='demo');assert bought.status_code==(200 if mode=='standard' else 409)
        assert client.get('/api/shop').json()==before
    assert client.get('/api/shop?scope=demo').json()['inventory']==[]
    entries=client.get('/api/coins/ledger?scope=demo').json();assert sum(e['amount'] for e in entries)==0


def test_migration_preserves_existing_ledger_magnitudes(tmp_path):
    import sqlite3
    from backend.database.store import Store
    from backend.database.migrations import migrate
    from pathlib import Path
    path=tmp_path/'phase2.db'
    with sqlite3.connect(path) as db:
        db.row_factory=sqlite3.Row;db.executescript((Path(__file__).parent/'fixtures/phase1_schema.sql').read_text());migrate(db,'before')
        db.execute("UPDATE game_state SET balance=5 WHERE scope='real'")
        db.execute("INSERT INTO coin_ledger VALUES(1,'real','old','task','daily_login','2026-10-14',5,5,'before','{}')")
    store=Store(path,'Asia/Shanghai');store.initialize();store.initialize()
    with store.connect() as db:
        row=dict(db.execute('SELECT * FROM coin_ledger WHERE id=1').fetchone());assert row['amount']==5 and row['direction']==1
        assert db.execute("SELECT balance FROM game_state WHERE scope='real'").fetchone()[0]==5
