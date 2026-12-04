"""Bounded local MCP session; allowlist is enforced before invoking any tool."""
import asyncio
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from mcp import Client, StdioServerParameters
from backend.config import ROOT

ALLOWED=frozenset(('get_today_health','get_health_trend'))


@asynccontextmanager
async def session(path,timeout=5):
    env={k:v for k,v in os.environ.items() if k in ('PATH','HOME','LANG','PYTHONPATH')}
    env['PYTHONPATH']=str(ROOT)
    params=StdioServerParameters(command=sys.executable,args=['-m','backend.planning.mcp_server','--db',str(Path(path).resolve())],env=env)
    async with asyncio.timeout(timeout),Client(params,read_timeout_seconds=timeout) as client:
        yield client


async def query(path,name,args=None,timeout=5):
    if name not in ALLOWED or args not in (None,{}):
        raise ValueError('Only allowlisted zero-argument reads are authorized')
    async with session(path,timeout) as client:
        return await client.call_tool(name,arguments={})
