"""Phase 2 settlement, isolation, migration and time-boundary regression tests."""
import asyncio
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from backend.database.store import Store
from backend.models.schemas import DailyInput, PetCreate
from backend.services.game import GameService, progression_for
from backend.services.game_config import game_config, read_config
from test_backend import FakeProvider, call, tool_message

@pytest.fixture
def client(tmp_path):
    app=create_app(Settings(db_path=tmp_path/'game.db'),FakeProvider())
    app.state.store.now=lambda: datetime(2026,10,15,4,tzinfo=timezone.utc)
    with TestClient(app) as c:
        assert c.post('/api/pets',json={'name':'Lucky','species':'cat'}).status_code==201
        yield c

def summary(c):
    r=c.get('/api/game/summary'); assert r.status_code==200,r.text
    return r.json()

def health(c,kcal=400,steps=8000,offset=0,**extra):
    return c.post('/api/health/daily',json=dict(date=str(c.app.state.store.today()+timedelta(days=offset)),steps=steps,active_kcal=kcal,**extra))

def claim(c,task):
    return c.post(f'/api/tasks/{task}/claim')

@pytest.mark.parametrize('xp,level,stage,remaining',[(4999,5,'baby',1),(5000,6,'youth',1000),(14999,15,'youth',1),(15000,16,'adult',1200),(16199,16,'adult',1),(16200,17,'adult',1400),(17600,18,'adult',1600)])
def test_xp_boundaries(client,xp,level,stage,remaining):
    assert health(client,kcal=xp).status_code==200
    s=summary(client);p=s['progression']
    assert (p['level'],p['stage'],p['xp_to_next_level'])==(level,stage,remaining)
    assert s['pet']['level']==level
    with client.app.state.store.connect() as db:
        pet=dict(db.execute('SELECT * FROM pets').fetchone())
    assert pet['total_xp']==p['total_xp']==xp and pet['stage']==stage


def test_revision_recompute_permanent_unlock_and_appearance(client):
    health(client,kcal=15000)
    r=client.patch('/api/pets/appearance',json={'stage':'baby'})
    assert r.status_code==200
    assert r.json()['pet']['stage']=='adult' and r.json()['pet']['appearance_stage']=='baby'
    health(client,kcal=1000)
    health(client,kcal=2000,offset=-1)
    health(client,kcal=2000,offset=-1)
    s=summary(client)
    assert s['progression']['total_xp']==3000 and s['pet']['stage']=='adult'
    assert s['progression']['xp_stage']=='baby' and s['pet']['appearance_stage']=='baby'
    assert s['progression']['unlocked_stages']==['baby','youth','adult']
    assert s['balance']==70 # 2 days >=10k steps and original >=10k kcal
    with client.app.state.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM daily_health').fetchone()[0]==2
        assert db.execute("SELECT COUNT(*) FROM game_events WHERE kind='health_revision'").fetchone()[0]==3
    assert client.patch('/api/pets/appearance',json={'stage':'adult'}).status_code==200


def test_locked_appearance_and_input_validation(client):
    assert client.patch('/api/pets/appearance',json={'stage':'adult'}).status_code==409
    for path,body in [('/pets/appearance',{'stage':'dragon'}),('/settings/rest-day',{'rest_day':'yes'}),('/settings/goals',{'steps':-1,'active_kcal':300}),('/settings/goals',{'steps':True,'active_kcal':300}),('/settings/goals',{'steps':6000,'active_kcal':0})]:
        assert client.patch('/api'+path,json=body).status_code==422
    assert client.get('/api/game/summary?scope=other').status_code==422
    assert client.get('/api/coins/ledger?limit=10000').status_code==422
    assert claim(client,'not_a_task').status_code==404


def test_all_daily_rewards_and_ledger_consistency(client):
    assert claim(client,'daily_login').status_code==409
    client.post('/api/game/check-in')
    health(client)
    client.post('/api/pets/interact')
    for task in ('daily_login','daily_steps_goal','daily_active_kcal_goal','daily_pet_interaction'):
        assert claim(client,task).status_code==200
        assert claim(client,task).status_code==200
    s=summary(client)
    assert s['balance']==s['daily_earned']==40
    assert all(t['claimed'] and not t['claimable'] for t in s['tasks'])
    running=0
    for row in reversed(s['ledger']):
        running+=row['amount']; assert running==row['balance_after']
    assert running==s['balance']
    client.post('/api/pets/interact')
    assert summary(client)['closeness']==2
    page=client.get('/api/coins/ledger?limit=2').json()
    next_page=client.get('/api/coins/ledger',params={'before_id':page[-1]['id'],'limit':2}).json()
    assert len({r['id'] for r in page+next_page})==4


def test_concurrent_claims_serialized(client):
    client.post('/api/game/check-in')
    def run(_): return GameService(client.app.state.store).act('claim',data='daily_login')['balance']
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert set(pool.map(run,range(16)))=={5}
    assert len(summary(client)['ledger'])==1


def test_achievement_reward_once_and_zero_growth_rewards(client):
    health(client,kcal=100000,steps=500000)
    first=summary(client)
    assert len(first['achievements'])==9 and all(a['unlocked'] for a in first['achievements'])
    assert first['balance']==620
    assert len(first['ledger'])==7
    growth=[a for a in first['achievements'] if a['id'].startswith('growth:')]
    assert [a['reward'] for a in growth]==[0,0]
    health(client,kcal=0,steps=0)
    health(client,kcal=100000,steps=500000,offset=-1)
    assert summary(client)['balance']==620
    assert len(summary(client)['ledger'])==7


def test_goal_change_next_day_and_reward_revision_rule(client):
    client.post('/api/game/check-in');health(client)
    claim(client,'daily_steps_goal')
    r=client.patch('/api/settings/goals',json={'steps':9000,'active_kcal':450}).json()
    assert r['goals']['steps']==6000 and r['goals']['pending']['effective_date']=='2026-10-16'
    health(client,kcal=0,steps=0)
    s=summary(client); assert s['balance']==15 and s['tasks'][1]['claimed']
    health(client)
    assert claim(client,'daily_steps_goal').json()['balance']==15
    client.app.state.store.now=lambda: datetime(2026,10,15,16,tzinfo=timezone.utc)
    s=summary(client)
    assert s['date']=='2026-10-16' and s['goals']['steps']==9000 and s['goals']['pending'] is None
    assert s['daily_earned']==0 and not s['tasks'][1]['claimed']
    assert claim(client,'daily_steps_goal').status_code==409


def test_rest_unknown_zero_and_no_inactivity_penalty(client):
    s=summary(client); assert s['tasks'][1]['current'] is None
    health(client,steps=0,kcal=0);s=summary(client);assert s['tasks'][1]['current']==0
    health(client,kcal=5000)
    client.post('/api/pets/interact')
    s=client.patch('/api/settings/rest-day',json={'rest_day':True}).json()
    assert s['mood']=='安心休息' and s['vitality']=='休息中'
    assert s['tasks'][1]['paused'] and not s['tasks'][1]['claimable']
    assert claim(client,'daily_steps_goal').status_code==409
    assert claim(client,'daily_pet_interaction').status_code==200
    client.app.state.store.now=lambda: datetime(2026,11,20,0,tzinfo=timezone.utc)
    s=summary(client)
    assert s['pet']['level']==6 and s['progression']['total_xp']==5000 and s['closeness']==2


@pytest.mark.parametrize('tz,before,after,first_day,next_day',[
    ('Asia/Shanghai','2026-10-15T15:59:59+00:00','2026-10-15T16:00:00+00:00','2026-10-15','2026-10-16'),
    ('America/Los_Angeles','2026-11-01T06:59:59+00:00','2026-11-01T07:00:00+00:00','2026-10-31','2026-11-01'),
])
def test_local_midnight_boundaries(client,tz,before,after,first_day,next_day):
    store=client.app.state.store;store.timezone=tz;store.now=lambda:datetime.fromisoformat(before)
    client.post('/api/game/check-in');claim(client,'daily_login')
    assert summary(client)['date']==first_day
    store.now=lambda:datetime.fromisoformat(after)
    assert summary(client)['date']==next_day
    assert claim(client,'daily_login').status_code==409
    client.post('/api/game/check-in');claim(client,'daily_login')
    assert summary(client)['balance']==10
    # Repeated hour during DST rollback remains the same local day.
    if tz.startswith('America'):
        for hour in (8,9):
            store.now=lambda hour=hour:datetime(2026,11,1,hour,30,tzinfo=timezone.utc)
            client.post('/api/game/check-in');claim(client,'daily_login')
        assert summary(client)['balance']==10


def test_transaction_day_snapshot(client):
    store=client.app.state.store
    store.now=lambda:datetime(2026,10,15,15,59,59,tzinfo=timezone.utc)
    service=GameService(store)
    store.now=lambda:datetime(2026,10,15,16,tzinfo=timezone.utc)
    s=service.act('check_in')
    assert s['date']=='2026-10-15'
    assert summary(client)['date']=='2026-10-16'


def test_demo_isolation_and_old_demo_excluded(client):
    health(client,kcal=100000,steps=500000,source='demo')
    s=summary(client);assert s['progression']['total_xp']==s['balance']==0
    assert s['tasks'][1]['current'] is None
    health(client,kcal=400,source='manual',confirm_replace=True)
    client.post('/api/game/check-in');claim(client,'daily_login')
    store=client.app.state.store
    store.save_turn('saved','hello','hi')
    with store.connect() as db:
        original={t:[tuple(r) for r in db.execute(f'SELECT * FROM {t}')] for t in ('daily_health','messages','pets')}
    for stage in ('youth','adult','baby'):
        r=client.post('/api/game/demo/reset',json={'stage':stage,'species':'dog'})
        assert r.status_code==200,r.text
        assert r.json()['is_demo'] and r.json()['pet']['species']=='dog'
        client.post('/api/pets/interact?scope=demo')
        client.post('/api/tasks/daily_login/claim?scope=demo')
    with store.connect() as db:
        for table,rows in original.items(): assert [tuple(r) for r in db.execute(f'SELECT * FROM {table}')]==rows
    s=summary(client);assert s['balance']==5 and s['progression']['total_xp']==400
    assert store.history('saved')[0]['content']=='hello'
    assert len([r for r in s['ledger'] if r['event_type']=='task'])==1


def test_failed_settlement_rolls_back_health_and_balance(client):
    store=client.app.state.store
    with store.connect() as db:
        db.execute("CREATE TRIGGER fail_award BEFORE INSERT ON coin_ledger BEGIN SELECT RAISE(ABORT,'test failure'); END")
    assert health(client,kcal=10000,steps=10000).status_code==503
    assert summary(client)['balance']==0
    assert not store.day(store.today())['recorded']
    with store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM achievements').fetchone()[0]==0
        with pytest.raises(sqlite3.IntegrityError):db.execute("UPDATE game_state SET balance=-1 WHERE scope='real'")


def test_tools_read_updated_real_state_and_saved_history(client):
    health(client,kcal=15000)
    client.patch('/api/pets/appearance',json={'stage':'baby'})
    client.post('/api/game/demo/reset',json={'stage':'baby','species':'dog'})
    provider=FakeProvider([tool_message(call('get_pet_status',id='p'),call(id='h')),
        {'role':'assistant','content':'你今天8000步；我已成年，现在用幼崽外观。'}])
    client.app.state.agent.provider=provider
    r=client.post('/api/chat',json={'message':'今天步数和宠物状态？'})
    assert r.status_code==200,r.text
    tool_results=[json.loads(m['content']) for m in provider.seen[1][0] if m['role']=='tool']
    assert tool_results[0]['pet']['stage']=='adult' and tool_results[0]['pet']['appearance_stage']=='baby'
    assert tool_results[1]['steps']==8000 and not tool_results[1]['is_demo']
    assert len(client.get('/api/chat/history',params={'conversation_id':r.json()['conversation_id']}).json()['messages'])==2


def test_no_pet_cannot_claim_but_health_can_precede_pet(tmp_path):
    app=create_app(Settings(db_path=tmp_path/'empty.db'),FakeProvider())
    with TestClient(app) as c:
        assert c.get('/api/game/summary').json()['pet'] is None
        assert c.post('/api/pets/interact').status_code==409
        health(c,kcal=5000)
        assert c.post('/api/pets',json={'name':'Later','species':'dog'}).json()['pet']['stage']=='youth'


def test_config_formula_and_bad_values(tmp_path):
    cfg=game_config();assert cfg.next_cost(16)==1200 and cfg.next_cost(17)==1400
    data=yaml.safe_load(Path('config/game.yaml').read_text())
    for change in ('formula','reward','threshold'):
        bad=json.loads(json.dumps(data))
        if change=='formula': bad['xp']['adult_xp_to_next_level']['formula']='__import__("os")'
        if change=='reward': bad['coins']['rewards']['daily_login']['amount']=-1
        if change=='threshold':bad['xp']['stages']['youth']['min_total_xp']=20000
        path=tmp_path/'bad.yaml';path.write_text(yaml.safe_dump(bad))
        with pytest.raises(ValueError):read_config(path)


def test_additive_migration_idempotent_preserves_history(tmp_path):
    schema=(Path(__file__).parent/'fixtures/phase1_schema.sql').read_text()
    path=tmp_path/'old.db'
    with sqlite3.connect(path) as db:
        db.executescript(schema)
        db.execute("INSERT INTO pets(user_id,name,species) VALUES(1,'Preserved','cat')")
        db.execute("INSERT INTO daily_health VALUES(1,'2026-10-14',12345,5000,7,'manual',0)")
        db.execute("INSERT INTO conversations VALUES('c1',1)")
        db.execute("INSERT INTO messages(conversation_id,role,content) VALUES('c1','user','keep')")
        before={t:db.execute(f'SELECT * FROM {t}').fetchall() for t in ('daily_health','conversations','messages')}
    store=Store(path,'Asia/Shanghai');store.now=lambda:datetime(2026,10,15,tzinfo=timezone.utc)
    store.initialize(); first=GameService(store).summary();store.initialize()
    assert GameService(store).summary()==first
    assert store.pet()['name']=='Preserved' and store.pet()['total_xp']==5000
    with store.connect() as db:
        for t,rows in before.items():
            # Phase 4 adds message metadata; preserve every original column exactly.
            actual=[tuple(r) for r in db.execute(f'SELECT * FROM {t}')]
            assert [r[:len(rows[0])] for r in actual]==rows if rows else actual==[]
            if t=='messages':assert all(r[-1]=='{}' for r in actual)
        assert db.execute('SELECT COUNT(*) FROM schema_migrations WHERE version=2').fetchone()[0]==1


def test_fractional_kcal_and_levels_beyond_fifty(client):
    health(client,kcal=0.1,steps=None);health(client,kcal=0.2,steps=None,offset=-1)
    assert summary(client)['progression']['total_xp']==0.3
    cfg=game_config();xp=15000+sum(cfg.next_cost(level) for level in range(16,55))
    p=progression_for(xp,cfg)
    assert p['level']==55 and p['xp_to_next_level']==cfg.next_cost(55)


def test_pet_tool_does_not_write_game_records(client):
    health(client,kcal=5000)
    store=client.app.state.store
    with store.connect() as db:before='\n'.join(db.iterdump())
    asyncio.run(client.app.state.agent.tool('get_pet_status','{}'))
    with store.connect() as db:assert '\n'.join(db.iterdump())==before
