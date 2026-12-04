"""Single bounded worker per application; kill on timeout, never leave inference threads running."""
import asyncio
import json
import os
import sys
import time
from backend.observability.performance import observe
from backend.config import ROOT
from backend.rag.corpus import config,load_chunks

class KnowledgeService:
    def __init__(self,timeout=30,cache_enabled=False,cache_ttl=60):
        self.timeout=timeout;self.process=None;self.lock=asyncio.Lock();self.worker_version=None
        from backend.rag.public_cache import AsyncPublicCache
        self.cache_enabled=cache_enabled;self.cache=AsyncPublicCache(cache_ttl)

    def cache_version(self):
        import hashlib
        cfg=config();manifest=(ROOT/cfg.index_dir/'manifest.json').read_bytes();corpus=(ROOT/cfg.corpus).read_bytes()
        ranking=b''.join((ROOT/'backend/rag'/name).read_bytes() for name in ('engine.py','ranking.py','support.py'))
        return hashlib.sha256(manifest+corpus+cfg.model_dump_json().encode()+ranking).hexdigest()

    async def search(self,query,method='vector',profile=None):
        profile={k:profile[k] for k in ('age_years','adult_confirmed') if k in profile} if profile is not None else None
        from backend.rag.public_cache import cacheable_query
        if self.cache_enabled and cacheable_query(query):
            try:version=self.cache_version()
            except (OSError,ValueError):return await self.uncached_search(query,method,profile)
            import hashlib
            key=(version,method,hashlib.sha256(query.encode()).hexdigest(),json.dumps(profile,sort_keys=True))
            return await self.cache.get(key,lambda:self.uncached_search(query,method,profile),self.timeout)
        return await self.uncached_search(query,method,profile)

    async def uncached_search(self,query,method='vector',profile=None):
        if method not in ('vector','bm25','hybrid','hybrid_reranker'):raise ValueError('Unknown retrieval method')
        if self.lock.locked():
            return {'status':'unavailable','evidence':[],'error':{'code':'KNOWLEDGE_BUSY','message':'知识查询正在处理另一条请求，请稍后再试。'}}
        started=time.perf_counter()
        async with self.lock:
            try:
                async with asyncio.timeout(self.timeout):
                    try:version=self.cache_version()
                    except (OSError,ValueError):version=None
                    if self.process and self.process.returncode is None and version!=self.worker_version:await self.close()
                    if self.process is None or self.process.returncode is not None:
                        env={k:v for k,v in os.environ.items() if k not in ('DEEPSEEK_API_KEY','OPENAI_API_KEY')}
                        env.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TOKENIZERS_PARALLELISM='false',ANONYMIZED_TELEMETRY='False')
                        spawn=asyncio.create_task(asyncio.create_subprocess_exec(sys.executable,'-m','backend.rag.worker',cwd=str(ROOT),env=env,
                            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL,limit=128*1024))
                        try:self.process=await asyncio.shield(spawn);self.worker_version=version
                        except asyncio.CancelledError:
                            self.process=await spawn
                            raise
                    # Only explicit age scope, never private logs or full profile.
                    scope={k:profile[k] for k in ('age_years','adult_confirmed') if k in profile} if profile is not None else None
                    self.process.stdin.write((json.dumps({'query':query,'method':method,'profile':scope},ensure_ascii=False)+'\n').encode())
                    await self.process.stdin.drain()
                    response=await self.process.stdout.readline()
                    result=json.loads(response)
                    for stage,ms in result.get('timings_ms',{}).items():observe(stage,ms/1000)
                    observe('rag',time.perf_counter()-started,status='ok' if result.get('status')=='ok' else 'error')
                    return result
            except (TimeoutError,asyncio.CancelledError):
                await self.close()
                if asyncio.current_task().cancelling():raise
                return {'status':'unavailable','evidence':[],'error':{'code':'TOOL_TIMEOUT','message':'知识检索超时，请稍后再试。'}}
            except Exception:
                await self.close()
                return {'status':'unavailable','evidence':[],'error':{'code':'KNOWLEDGE_UNAVAILABLE','message':'知识检索暂不可用。'}}

    async def close(self):
        if self.process and self.process.returncode is None:
            self.process.kill()
            await self.process.wait()
        self.process=None

    def status(self):
        cfg=config();path=ROOT/cfg.index_dir/'manifest.json'
        _,digest=load_chunks(cfg)
        try:
            m=json.loads(path.read_text());ready=m['corpus_sha256']==digest and m['embedding']==cfg.embedding.model_dump()
        except (OSError,ValueError,KeyError):ready=False
        return dict(kb_version=cfg.kb_version,index_ready=ready,model_runtime_verified=False,
                    reranker=cfg.reranker.mode,scope='一般均衡饮食、身体活动、睡眠习惯；非医疗诊断',
                    message='索引清单就绪；模型加载及可用性以实际检索为准。' if ready else '知识索引未就绪，请运行构建命令。')
