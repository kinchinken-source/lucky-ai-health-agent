import asyncio
import sqlite3
from contextlib import asynccontextmanager
from uuid import UUID, uuid4
from fastapi import FastAPI, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from backend.config import Settings
from backend.database.store import Store
from backend.errors import AppError
from backend.models.schemas import (PetCreate, PetResponse, DailyInput, DailyRecord, HealthSummary,
                                    ChatInput, ChatResponse, History, Healthcheck, KnowledgeStatus)
from backend.agent.runtime import Agent, DeepSeekProvider
from backend.observability.trace import CURRENT, JsonlSink, span, emit, error_info
from backend.observability.middleware import ChatTraceMiddleware


def create_app(settings=None, provider=None, planning_provider=None):
    settings = settings or Settings.from_env()
    store = Store(settings.db_path, settings.timezone,timed=settings.performance_enabled,lock_timeout=settings.db_lock_timeout,wal=settings.db_wal,batch_reads=settings.db_batch_reads,connection_cache=settings.db_connection_cache,write_fairness=settings.db_write_fairness)
    if settings.synthetic_date:
        from datetime import datetime
        frozen=datetime.fromisoformat(settings.synthetic_date+'T12:00:00+00:00')
        store.now=lambda: frozen
    store.public_cache_enabled=settings.public_cache_enabled
    provider = provider or DeepSeekProvider(settings)
    agent = Agent(store, settings, provider)
    busy = set()
    task_repo=None;admission=None
    if settings.tasks_enabled or settings.concurrency_enabled:
        from backend.tasks.repository import TaskRepository
        from backend.tasks.admission import Admission
        from backend.tasks.provider import ManagedProvider,ProviderJournal
        task_repo=TaskRepository(settings.db_path,settings.task_queue_size,settings.worker_concurrency,settings.worker_lease_seconds,connection_cache=store.connection_cache)
        admission=Admission(task_repo,settings)
    planning = None
    if settings.planning_enabled:
        from backend.planning.service import PlanningService
        from backend.planning.provider import SlotDemoPlanner, SlotDeepSeekPlanner
        planning = PlanningService(store, settings, planning_provider or (SlotDemoPlanner() if settings.planning_demo else SlotDeepSeekPlanner(settings)))
        agent.planning=planning
    manager=None
    if admission:
        manager=ManagedProvider(admission,settings,ProviderJournal(task_repo))
        manager.install(provider,planning.provider if planning else None)

    @asynccontextmanager
    async def lifespan(app):
        store.initialize()
        if planning:
            planning.initialize()
        if task_repo:task_repo.initialize()
        import threading
        stop=threading.Event()
        def sample():
            while not stop.wait(1):
                metrics.sample_resource()
                if task_repo:
                    try:
                        with task_repo.connect() as db:
                            queued=db.execute("SELECT COUNT(*) FROM durable_tasks WHERE state='queued'").fetchone()[0]
                            running=db.execute("SELECT COUNT(*) FROM durable_tasks WHERE state='running'").fetchone()[0]
                            agents=db.execute("SELECT COUNT(*) FROM resource_permits WHERE kind='agent' AND state='active'").fetchone()[0]
                            providers=db.execute("SELECT COUNT(*) FROM resource_permits WHERE kind='provider' AND state='active'").fetchone()[0]
                        metrics.observe('resource',0,active_tasks=running,queue_length=queued,active_agents=agents,active_providers=providers)
                    except sqlite3.Error:pass
        sampler=threading.Thread(target=sample,daemon=True) if settings.performance_enabled else None
        if sampler:sampler.start()
        yield
        stop.set()
        if sampler:sampler.join(timeout=2)
        await provider.close()
        await agent.knowledge.close()
        store.close()
        metrics.close()

    app = FastAPI(title='Lucky AI Health Companion', version='0.6.0', lifespan=lifespan)
    from backend.observability.performance import Metrics,PerformanceMiddleware
    metrics=Metrics(settings.performance_run_id,settings.performance_workload,settings.performance_path,settings.performance_enabled)
    app.state.metrics=metrics
    app.add_middleware(PerformanceMiddleware,metrics=metrics,route_templates=lambda:tuple(app.openapi()['paths']))
    sink=JsonlSink(settings.trace_path or settings.db_path.with_suffix('.trace.jsonl'))
    app.state.trace_sink=sink
    app.add_middleware(ChatTraceMiddleware,sink=sink,synthetic=settings.synthetic)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost','127.0.0.1','testserver'])
    app.state.store, app.state.agent, app.state.settings = store, agent, settings
    app.state.planning = planning
    app.state.tasks,app.state.provider_manager=task_repo,manager

    @app.exception_handler(AppError)
    async def app_error(request, exc):
        if CURRENT.get():CURRENT.get().fail(exc.code)
        return JSONResponse(status_code=exc.status,headers={'Retry-After':'1'} if exc.status in (429,503) else {}, content={'error':{'code':exc.code,'message':exc.message}})

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        if CURRENT.get():CURRENT.get().fail('VALIDATION_ERROR')
        emit('validation','error',error_code='VALIDATION_ERROR',error_class='validation')
        return JSONResponse(status_code=422, content={'error':{'code':'VALIDATION_ERROR',
            'message':'输入无效，请检查日期、非负数值和必填字段。',
            'fields':['.'.join(str(v) for v in e['loc'][1:]) for e in exc.errors()]}})

    @app.exception_handler(sqlite3.Error)
    async def db_error(request, exc):
        if CURRENT.get():CURRENT.get().fail('DATABASE_UNAVAILABLE')
        return JSONResponse(status_code=503, headers={'Retry-After':'1'},content={'error':{'code':'DATABASE_UNAVAILABLE','message':'数据暂时无法读取或保存，请稍后重试；写入请沿用原请求编号。'}})

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return JSONResponse(status_code=exc.status_code, content={'error':{'code':'HTTP_ERROR','message':'请求的地址或方法不可用。'}})

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        return JSONResponse(status_code=500, content={'error':{'code':'INTERNAL_ERROR','message':'服务遇到异常，请稍后重试。'}})

    @app.get('/api/healthcheck', response_model=Healthcheck)
    def healthcheck():
        return dict(synthetic=settings.synthetic,planning_enabled=settings.planning_enabled,
                    agent_product_enabled=settings.agent_product_enabled,tasks_enabled=settings.tasks_enabled,
                    planning_rolling_enabled=settings.planning_rolling_enabled, timezone=settings.timezone,
                    today=store.today(), llm_configured=bool(settings.api_key), model=settings.model)

    @app.post('/api/pets', response_model=PetResponse, status_code=201)
    def create_pet(data: PetCreate):
        return {'pet':store.create_pet(data)}

    @app.get('/api/pets/current', response_model=PetResponse)
    def pet():
        return {'pet':store.pet()}

    @app.post('/api/health/daily', response_model=DailyRecord)
    def health(data: DailyInput):
        return store.save_health(data)

    @app.get('/api/health/summary', response_model=HealthSummary)
    def summary():
        return store.summary()

    @app.get('/api/chat/history', response_model=History)
    def history(conversation_id: UUID = Query(...)):
        cid = str(conversation_id)
        if not store.has_conversation(cid):
            raise AppError(404, 'CONVERSATION_NOT_FOUND', '此会话不存在，请开始新对话。')
        return {'conversation_id':cid,'messages':store.history(cid)}

    async def perform_chat(data: ChatInput):
        emit('validation','result')
        cid = str(data.conversation_id or uuid4())
        if cid in busy:
            raise AppError(409, 'CONVERSATION_BUSY', '此会话正在回复，请等待完成。')
        busy.add(cid)
        import time
        task_started=time.perf_counter();task_ok=False
        try:
            if data.conversation_id and not await asyncio.to_thread(store.has_conversation, cid):
                raise AppError(404, 'CONVERSATION_NOT_FOUND', '此会话不存在，请开始新对话。')
            with span('history'):
                previous = await asyncio.to_thread(store.history, cid)
            result = await agent.run(data.message, previous, cid=cid)
            reply, traces, usage = result
            metadata=dict(sources=getattr(result,'sources',[]),tools_used=traces,evidence_status=getattr(result,'evidence_status','not_requested'))
            if settings.agent_product_enabled:metadata['actions']=result.actions
            # A committing thread cannot be killed. Join it on cancellation and record
            # the actual persistence outcome before terminating the request trace.
            from backend.tasks.context import JOB
            ctx=JOB.get()
            receipt=dict(run_id=CURRENT.get().run_id if CURRENT.get() else None,conversation_id=cid,reply=reply,usage=usage,**metadata) if ctx else None
            with span('persistence',operation='chat_turn'):
                save=asyncio.create_task(asyncio.to_thread(store.save_turn, cid, data.message, reply, metadata, result.context_epoch, settings.synthetic,request_key=ctx['id'] if ctx else None,result=receipt))
                try:
                    await asyncio.shield(save)
                except asyncio.CancelledError:
                    try:
                        await save
                    except Exception as exc:
                        code,kind=error_info(exc)
                        emit('persistence','error',operation='chat_turn',error_code=code,error_class=kind,persisted=False)
                    else:
                        if CURRENT.get():CURRENT.get().persisted=True
                        emit('persistence','result',operation='chat_turn',persisted=True)
                    raise
                if CURRENT.get():CURRENT.get().persisted=True
                emit('persistence','result',operation='chat_turn',persisted=True)
            task_ok=True
            return dict(run_id=CURRENT.get().run_id if CURRENT.get() else None,conversation_id=cid, reply=reply, usage=usage, **metadata)
        finally:
            busy.discard(cid)
            from backend.observability.performance import observe
            observe('agent',time.perf_counter()-task_started,status='ok' if task_ok else 'error')
    @app.post('/api/chat',response_model=ChatResponse)
    async def chat(data:ChatInput):
        if admission:
            from contextlib import AsyncExitStack
            async with AsyncExitStack() as stack:
                await stack.enter_async_context(admission.async_slot('agent'))
                if data.conversation_id:await stack.enter_async_context(admission.async_slot('conversation:'+str(data.conversation_id)))
                return await perform_chat(data)
        return await perform_chat(data)
    app.state.chat_handler=chat
    if settings.tasks_enabled:
        from backend.tasks.api import router as task_router
        app.include_router(task_router(task_repo))

    @app.get('/api/knowledge/status',response_model=KnowledgeStatus)
    def knowledge_status():
        return agent.knowledge.status()

    if settings.performance_enabled:
        @app.get('/api/performance/metrics')
        def performance_metrics():
            metrics.sample_resource()
            return metrics.snapshot()

        @app.post('/api/performance/retrieval')
        async def performance_retrieval(data:dict):
            from backend.agent.runtime import KnowledgeArguments
            query=KnowledgeArguments.model_validate({'query':data.get('query')}).query
            result=await agent.knowledge.search(query,method='hybrid')
            return JSONResponse(status_code=503 if result['status']=='unavailable' else 200,content=result)

    from backend.api.game import game_router
    app.include_router(game_router(store))
    from backend.api.commerce import commerce_router
    app.include_router(commerce_router(store))
    from backend.api.travel import travel_router
    app.include_router(travel_router(store))
    from backend.api.memory import memory_router
    app.include_router(memory_router(store,settings))
    if planning:
        from backend.planning.api import planning_router
        app.include_router(planning_router(planning))
    return app
