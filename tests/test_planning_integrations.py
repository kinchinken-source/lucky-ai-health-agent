import asyncio
import json
from uuid import uuid4
import pytest
from backend.database.store import Store
from backend.models.schemas import DailyInput
from backend.planning.mcp_client import session,query
from backend.planning.mcp_server import ReadOnlyStore,server
from backend.evaluation.frameworks import langchain_agent


@pytest.fixture
def store(tmp_path):
    s=Store(tmp_path/'synthetic.db','Asia/Shanghai');s.initialize()
    s.save_health(DailyInput(date=s.today(),steps=8123));return s


def test_real_stdio_discovery_data_and_argument_boundary(store):
    async def run():
        async with session(store.path) as client:
            listing=await client.list_tools()
            names={t.name for t in listing.tools}
            assert names=={'get_today_health','get_health_trend'}
            result=await client.call_tool('get_today_health',arguments={})
            assert '8123' in str(result)
            bad=await client.call_tool('get_today_health',arguments={'user_id':99})
            assert bad.is_error
        with pytest.raises(ValueError):await query(store.path,'purchase')
        with pytest.raises(ValueError):await query(store.path,'get_today_health',{'sql':'DELETE'})
    asyncio.run(run())


def test_mcp_sql_permissions_and_missing_path(store):
    import sqlite3
    with ReadOnlyStore(store.path,'Asia/Shanghai').connect() as db:
        with pytest.raises(sqlite3.OperationalError):db.execute('DELETE FROM messages')
    with pytest.raises(ValueError):server(store.path.parent/'absent.db')


def test_langchain_create_agent_tools_and_middleware(store):
    agent,model=langchain_agent(store)
    result=agent.invoke({'messages':[{'role':'user','content':'synthetic today steps'}]})
    assert '8123' in result['messages'][-1].content
    assert model.calls==2


def test_mcp_timeout_disconnect_and_child_cleanup(store):
    import os
    from pathlib import Path
    def children():return set(Path(f"/proc/self/task/{os.getpid()}/children").read_text().split())
    async def run():
        before=children()
        with pytest.raises(TimeoutError):
            async with session(store.path,timeout=2) as client:
                assert (await client.list_tools()).tools
                await asyncio.sleep(5)
        # Context exit must reap its stdio server after cancellation.
        assert not children()-before
        async with session(store.path) as client:
            bad=await client.call_tool('delete_records',arguments={})
            assert bad.is_error
        with pytest.raises(Exception):await client.list_tools()
    asyncio.run(run())


@pytest.mark.parametrize('arm',['A','B','C'])
@pytest.mark.parametrize('fail',[False,True])
def test_abc_real_runtime_contract_comparison(store,arm,fail):
    from backend.evaluation.planning_comparison import compare
    result=asyncio.run(compare(store,arm,fail))
    assert result['observed_steps']==8123
    assert result['model_requests']<=4 and result['duplicate_tool_executions']==0
    assert result['preview_allowed']==(not fail) and result['uncertain']==fail
    if arm=='C':assert result['research_health_isolated']
