import asyncio,pytest
from backend.rag.public_cache import AsyncPublicCache,cacheable_query
from backend.database.store import Store
from backend.models.schemas import DailyInput
from datetime import timedelta

def test_singleflight_cache_ttl_and_version_never_return_stale():
 async def scenario():
  cache=AsyncPublicCache(ttl=.02);calls=0
  async def fetch():
   nonlocal calls
   calls+=1;await asyncio.sleep(.01);return {'status':'ok','evidence':[{'id':'public-guideline'}]}
  results=await asyncio.gather(*[cache.get(('v1','topic'),fetch,1) for _ in range(20)])
  assert calls==1 and len(results)==20
  results[0]['evidence'].clear();assert (await cache.get(('v1','topic'),fetch,1))['evidence']
  await cache.get(('v2','topic'),fetch,1);assert calls==2
  await asyncio.sleep(.03);await cache.get(('v2','topic'),fetch,1);assert calls==3
 asyncio.run(scenario())

def test_failure_not_cached_or_shared_cancellation_propagated():
 async def scenario():
  cache=AsyncPublicCache();calls=0
  async def fail():
   nonlocal calls
   calls+=1;return {'status':'unavailable','evidence':[]}
  await cache.get('key',fail,1);await cache.get('key',fail,1);assert calls==2
 asyncio.run(scenario())

def test_private_queries_are_not_shared():
 assert not cacheable_query('我的记录每天4000步')
 assert not cacheable_query('user@example.com exercise')
 assert cacheable_query('adults over 65 physical activity guideline')

def test_batched_health_projection_preserves_missingness(tmp_path):
 store=Store(tmp_path/'health.sqlite','Asia/Shanghai');store.initialize()
 store.save_health(DailyInput(date=store.today(),steps=0,active_kcal=None,sleep_hours=7))
 before=store.summary();store.batch_reads=True
 assert store.summary()==before and before['days'][-1]['steps']==0
 assert before['days'][-2]['steps'] is None

def test_rag_timeout_kills_child_and_version_change_restarts_it(monkeypatch):
 from backend.rag.service import KnowledgeService
 import sys,time,json
 async def scenario():
  service=KnowledgeService(timeout=.05);monkeypatch.setattr(service,'cache_version',lambda:'v1')
  child=await asyncio.create_subprocess_exec(sys.executable,'-u','-c','import time;time.sleep(20)',stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE)
  service.process=child;service.worker_version='v1';started=time.perf_counter();result=await service.uncached_search('public question','bm25')
  assert result['error']['code']=='TOOL_TIMEOUT' and time.perf_counter()-started<1 and child.returncode is not None
  real_spawn=asyncio.create_subprocess_exec
  async def echo(*a,**kw):return await real_spawn(sys.executable,'-u','-c','import sys,json\nfor line in sys.stdin: print(json.dumps({"status":"ok","evidence":[]}),flush=True)',stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE)
  monkeypatch.setattr(asyncio,'create_subprocess_exec',echo);service.timeout=2
  assert (await service.uncached_search('first','bm25'))['status']=='ok';old=service.process
  monkeypatch.setattr(service,'cache_version',lambda:'v2')
  assert (await service.uncached_search('second','bm25'))['status']=='ok';assert old.returncode is not None and old.pid!=service.process.pid
  await service.close()
 asyncio.run(scenario())
