"""E-H1: synthetic databases, fake providers and injected faults only."""
import asyncio
import json
import sqlite3
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from backend.errors import AppError
from backend.memory.service import MemoryService
from backend.observability.trace import RunTrace,JsonlSink
from backend.agent.policy import tool_policy
from test_backend import FakeProvider,call,tool_message

SECRET='SENSITIVE_SENTINEL_DO_NOT_LOG'

def events(c,run_id=None):
    data=[json.loads(s) for s in c.app.state.trace_sink.path.read_text().splitlines()]
    return [e for e in data if run_id is None or e['run_id']==run_id]

def terminal(c,response):
    rid=response.headers['x-lucky-run-id'];ev=events(c,rid)
    assert len([e for e in ev if e['event']=='terminal'])==1
    assert [e['seq'] for e in ev]==list(range(1,len(ev)+1))
    assert SECRET not in json.dumps(ev)
    return ev,ev[-1]

@pytest.fixture
def traced(tmp_path):
    app=create_app(Settings(db_path=tmp_path/'isolated.db',synthetic=True),FakeProvider())
    with TestClient(app,raise_server_exceptions=False) as c:yield c

@pytest.mark.parametrize('scenario,status,code,layer',[
 ('request_json',422,'VALIDATION_ERROR','validation'),('tool_json',200,'INVALID_TOOL_ARGUMENTS','validation'),
 ('unknown',200,'UNKNOWN_TOOL','tool'),('args',200,'INVALID_TOOL_ARGUMENTS','validation'),
 ('db_read',200,'TOOL_FAILED','tool'),('history_db',503,'DATABASE_UNAVAILABLE','history'),
 ('context_db',503,'DATABASE_UNAVAILABLE','context'),('rag_timeout',200,'TOOL_TIMEOUT','rag'),
 ('rag_busy',200,'KNOWLEDGE_BUSY','rag'),('provider429',503,'MODEL_UNAVAILABLE','llm'),
 ('connection',502,'MODEL_CONNECTION','llm'),('empty',502,'EMPTY_MODEL_REPLY','request'),
 ('tool_budget',502,'TOOL_LIMIT','budget'),('context_budget',422,'CONTEXT_BUDGET_EXCEEDED','context'),
 ('save',503,'DATABASE_UNAVAILABLE','persistence'),('malformed_call',502,'INVALID_TOOL_CALL','request'),
 ('tool_timeout',200,'TOOL_TIMEOUT','tool'),('agent_timeout',504,'AGENT_TIMEOUT','request'),
 ('unknown_usage',200,None,'llm'),('repeat',200,None,'tool'),
])
def test_fault_matrix(traced,monkeypatch,scenario,status,code,layer):
    a=traced.app.state.agent;s=traced.app.state.store
    replies=[tool_message(call()),{'role':'assistant','content':'模拟查询完成或明确失败。'}]
    def fail(*args,**kwargs):raise sqlite3.OperationalError(SECRET)
    if scenario=='tool_json':replies[0]=tool_message(call(arguments='{'+SECRET))
    if scenario=='unknown':replies[0]=tool_message(call(name=SECRET))
    if scenario=='args':replies[0]=tool_message(call(arguments=json.dumps({'user_id':SECRET})))
    if scenario=='db_read':monkeypatch.setattr(s,'day',fail)
    if scenario=='history_db':monkeypatch.setattr(s,'history',fail)
    if scenario=='context_db':monkeypatch.setattr(MemoryService,'control',fail)
    if scenario in ('rag_timeout','rag_busy'):
        class K:
            async def search(self,q):
                if scenario=='rag_timeout':raise TimeoutError(SECRET)
                return {'error':{'code':'KNOWLEDGE_BUSY'},'evidence':[]}
            async def close(self):pass
        a.knowledge=K();replies[0]=tool_message(call('search_health_knowledge','{"query":"睡眠"}'))
    if scenario=='provider429':replies=[AppError(503,'MODEL_UNAVAILABLE',SECRET)]
    if scenario=='connection':replies=[AppError(502,'MODEL_CONNECTION',SECRET)]
    if scenario=='empty':replies=[{'role':'assistant','content':''}]
    if scenario=='tool_budget':replies=[tool_message(*(call(id=str(i)) for i in range(7)))]
    if scenario=='context_budget':a.settings.context_budget=100
    if scenario=='save':monkeypatch.setattr(s,'save_turn',fail)
    if scenario=='malformed_call':replies=[{'role':'assistant','tool_calls':[{'invalid':SECRET}]}]
    if scenario=='repeat':replies=[tool_message(call()),tool_message(call(id='repeat')),replies[-1]]
    if scenario=='tool_timeout':
        import time
        monkeypatch.setattr(s,'day',lambda *args:time.sleep(.03));a.settings.tool_timeout=.001
    a.provider=FakeProvider(replies)
    if scenario=='unknown_usage':
        class Unknown(FakeProvider):
            async def complete(self,*args):return {'role':'assistant','content':'模拟'},{}
        a.provider=Unknown()
    if scenario=='agent_timeout':
        class Slow(FakeProvider):
            async def complete(self,*args):await asyncio.sleep(1)
        a.provider=Slow();a.settings.agent_timeout=.001
    r=traced.post('/api/chat',content='{'+SECRET,headers={'content-type':'application/json'}) if scenario=='request_json' else traced.post('/api/chat',json={'message':'查询 '+SECRET})
    assert r.status_code==status,r.text
    ev,end=terminal(traced,r)
    if code:assert any(e.get('error_code')==code for e in ev),(code,ev)
    assert any(e['stage']==layer for e in ev)
    assert end['persisted']==(status==200)
    if status!=200:
        with s.connect() as db:assert db.execute('SELECT COUNT(*) FROM messages').fetchone()[0]==0
    if scenario in ('provider429','connection','agent_timeout','unknown_usage'):assert end['unknown_usage_requests']==1
    if scenario=='repeat':
        results=[e for e in ev if e['stage']=='tool' and e['event']=='result']
        assert [e['cache_hit'] for e in results]==[False,True]
        assert [e['executed'] for e in results]==[True,False]


def test_success_trace_and_concurrency(traced):
    class Constant:
        async def complete(self,*args):
            await asyncio.sleep(.003)
            return {'role':'assistant','content':SECRET},{'prompt_tokens':12,'completion_tokens':3,'total_tokens':15}
        async def close(self):pass
    traced.app.state.agent.provider=Constant()
    with ThreadPoolExecutor(max_workers=4) as pool:
        rs=list(pool.map(lambda i:traced.post('/api/chat',json={'message':SECRET}),range(8)))
    ids=set()
    for r in rs:
        ev,end=terminal(traced,r);ids.add(end['run_id'])
        assert r.json()['run_id']==end['run_id']
        assert end['outcome']=='succeeded' and end['known_total_tokens']==15
        assert {'context','llm','result','persistence'}<=set(e['stage'] for e in ev)
    assert len(ids)==8


def test_sink_failure_never_retries_or_loses_saved_chat(traced,monkeypatch):
    monkeypatch.setattr(traced.app.state.trace_sink,'write',lambda event:False)
    r=traced.post('/api/chat',json={'message':SECRET})
    assert r.status_code==200 and r.headers['x-lucky-trace-status']=='unavailable'
    with traced.app.state.store.connect() as db:assert db.execute('SELECT COUNT(*) FROM messages').fetchone()[0]==2


def test_trace_schema_drops_arbitrary_strings(tmp_path):
    sink=JsonlSink(tmp_path/'test.jsonl');trace=RunTrace(sink)
    trace.emit('tool','result',tool=SECRET,error_code=SECRET,prompt=SECRET,arguments=SECRET,reply=SECRET)
    trace.finish(200);trace.finish(500)
    assert SECRET not in sink.path.read_text()
    assert sink.path.stat().st_mode & 0o777==0o600
    assert sink.path.read_text().count('"terminal"')==1

@pytest.mark.parametrize('q,expected',[
 ('现在我的运动偏好是什么？','memory_only'),('我以前喜欢什么运动？','memory_only'),
 ('我的运动偏好是什么，今天走了多少步？','default'),('我喜欢运动，请根据健康记录分析','default'),
 ('只依据我喜欢的活动给出资料建议','default'),('我还差多少步到洛阳？','default'),
 ('你好','default'),('我的饮食偏好是什么？','memory_only'),
])
def test_narrow_policy(q,expected):assert tool_policy(q)==expected


def test_preference_guard_blocks_access_not_answer(traced):
    MemoryService(traced.app.state.store,True).change(slot='activity',content='游泳')
    class Adversarial(FakeProvider):
        pass
    traced.app.state.agent.provider=Adversarial([tool_message(call('get_pet_status'),call()),{'role':'assistant','content':'模拟已确认偏好：游泳'}])
    r=traced.post('/api/chat',json={'message':'现在我的运动偏好是什么？'})
    ev,end=terminal(traced,r)
    results=[e for e in ev if e['stage']=='tool' and e['event']=='result']
    assert len(results)==2 and not any(e['executed'] for e in results)
    assert all(e['error_code']=='TOOL_NOT_NEEDED' for e in results)
    assert '游泳' in r.json()['reply']


def test_disconnect_cancels_generation_and_records_terminal(tmp_path):
    async def run():
        started=asyncio.Event()
        class Slow:
            async def complete(self,*args):started.set();await asyncio.sleep(30)
            async def close(self):pass
        app=create_app(Settings(db_path=tmp_path/'cancel.db',synthetic=True),Slow())
        body=json.dumps({'message':SECRET}).encode();first=True
        async def receive():
            nonlocal first
            if first:first=False;return {'type':'http.request','body':body,'more_body':False}
            await started.wait();return {'type':'http.disconnect'}
        async def send(message):pass
        scope={'type':'http','asgi':{'version':'3.0'},'method':'POST','path':'/api/chat','raw_path':b'/api/chat',
            'root_path':'','scheme':'http','query_string':b'','headers':[(b'host',b'testserver'),(b'content-type',b'application/json')],
            'server':('testserver',80),'client':('127.0.0.1',1234),'http_version':'1.1'}
        async with app.router.lifespan_context(app):
            with pytest.raises(asyncio.CancelledError):await app(scope,receive,send)
            data=[json.loads(s) for s in app.state.trace_sink.path.read_text().splitlines()]
            assert data[-1]['outcome']=='cancelled' and not data[-1]['persisted']
            assert data[-1]['unknown_usage_requests']==1
            assert SECRET not in str(data)
    asyncio.run(run())


@pytest.mark.parametrize('save_fails',[False,True])
def test_cancel_during_save_joins_commit_and_reports_persisted(tmp_path,save_fails):
    import threading
    import time
    async def run():
        saving=threading.Event()
        app=create_app(Settings(db_path=tmp_path/'save-cancel.db',synthetic=True),FakeProvider())
        original=app.state.store.save_turn
        def delayed(*args,**kwargs):
            saving.set();time.sleep(.03)
            if save_fails:raise sqlite3.OperationalError(SECRET)
            return original(*args,**kwargs)
        app.state.store.save_turn=delayed
        first=True
        async def receive():
            nonlocal first
            if first:first=False;return {'type':'http.request','body':b'{"message":"synthetic"}','more_body':False}
            while not saving.is_set():await asyncio.sleep(.001)
            return {'type':'http.disconnect'}
        async def send(message):pass
        scope={'type':'http','asgi':{'version':'3.0'},'method':'POST','path':'/api/chat','raw_path':b'/api/chat',
            'root_path':'','scheme':'http','query_string':b'','headers':[(b'host',b'testserver'),(b'content-type',b'application/json')],
            'server':('testserver',80),'client':('127.0.0.1',1234),'http_version':'1.1'}
        async with app.router.lifespan_context(app):
            with pytest.raises(asyncio.CancelledError):await app(scope,receive,send)
            ev=[json.loads(s) for s in app.state.trace_sink.path.read_text().splitlines()]
            assert ev[-1]['outcome']=='cancelled' and ev[-1]['persisted']==(not save_fails)
            with app.state.store.connect() as db:assert db.execute('SELECT COUNT(*) FROM messages').fetchone()[0]==(0 if save_fails else 2)
    asyncio.run(run())


def test_v5_to_v6_preserves_synthetic_business_history(tmp_path):
    from backend.database.store import Store
    from backend.models.schemas import DailyInput,PetCreate
    from uuid import uuid4
    store=Store(tmp_path/'migration.db','Asia/Shanghai');store.initialize()
    store.create_pet(PetCreate(name='Synthetic',species='dog'))
    store.save_health(DailyInput(date=store.today(),steps=1234,active_kcal=40,sleep_hours=7))
    store.save_turn(str(uuid4()),'synthetic question','synthetic answer')
    names=['users','pets','daily_health','conversations','messages','game_state','coin_ledger']
    with store.connect() as db:
        before={n:[tuple(r) for r in db.execute('SELECT * FROM '+n)] for n in names}
        # Downgrade ONLY this new synthetic fixture to reproduce the resident v5 schema.
        for table in ('context_summaries','memories','memory_tombstones','memory_control'):db.execute('DROP TABLE '+table)
        db.execute('DELETE FROM schema_migrations WHERE version=6')
    store.initialize()
    with store.connect() as db:
        after={n:[tuple(r) for r in db.execute('SELECT * FROM '+n)] for n in names}
        assert db.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0]==6
    assert before==after

@pytest.mark.parametrize('q',['我的偏好适合怎样的运动计划？','结合我的偏好给我建议','我喜欢跑步，如何按一般指南安排？'])
def test_advice_is_not_misclassified_as_preference_recall(q):assert tool_policy(q)=='default'


def test_unhandled_exception_has_run_id_safe_body_and_one_terminal(traced,monkeypatch):
    def fail(*args):raise RuntimeError(SECRET)
    monkeypatch.setattr(traced.app.state.store,'history',fail)
    r=traced.post('/api/chat',json={'message':SECRET})
    ev,end=terminal(traced,r)
    assert r.status_code==500 and SECRET not in r.text
    assert end['outcome']=='failed' and end['error_code']=='INTERNAL_ERROR'


def test_preference_denied_rag_does_not_replace_memory_answer(traced):
    MemoryService(traced.app.state.store,True).change(slot='activity',content='游泳')
    traced.app.state.agent.provider=FakeProvider([
        tool_message(call('search_health_knowledge','{"query":"运动"}')),
        {'role':'assistant','content':'模拟已确认活动偏好：游泳'}])
    r=traced.post('/api/chat',json={'message':'我的活动偏好是什么？'})
    ev,end=terminal(traced,r)
    assert '游泳' in r.json()['reply'] and r.json()['evidence_status']=='not_requested'
    assert not any(e['stage']=='rag' for e in ev)
