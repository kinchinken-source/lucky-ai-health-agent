"""Protected entrypoints use the normal app and the normal separate Worker."""
import os,json,fcntl,logging,threading
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime
from backend.release.config import ReleaseConfig,settings
from backend.api.app import create_app

def create_core(cfg,provider=None,planner=None):
    # Held for the process lifetime. Maintenance takes an exclusive lock.
    if cfg.fake:
        from backend.release.testadapter import ChatFixture,PlannerFixture
        provider,planner=provider or ChatFixture(),planner or PlannerFixture()
    app=create_app(settings(cfg),provider,planner);app.state.release_config=cfg
    app.state.tasks.worker_heartbeat_path=cfg.root/'worker.heartbeat'
    original=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(current):
        lock=(cfg.root/'runtime.lock').open('a');fcntl.flock(lock,fcntl.LOCK_SH)
        stop=threading.Event();role=os.getenv('LUCKY_PROCESS_ROLE','api')
        def beat():
            while not stop.is_set():
                (cfg.root/(role+'.heartbeat')).touch(mode=0o600)
                stop.wait(2)
        thread=threading.Thread(target=beat,daemon=True)
        try:
            async with original(current):
                thread.start()
                meta=cfg.root/(role+'-runtime.json');meta.write_text(json.dumps(dict(pid=os.getpid(),source=str(cfg.source),model_configured=bool(app.state.settings.api_key) and not cfg.fake,synthetic=cfg.synthetic)))
                meta.chmod(0o600)
                yield
        finally:
            stop.set()
            if thread.is_alive():thread.join(timeout=3)
            lock.close()
    app.router.lifespan_context=lifespan
    if cfg.synthetic:
        clock=cfg.root/'data/clock.json'
        app.state.store.now=lambda:datetime.fromisoformat(json.loads(clock.read_text())['now'] if clock.exists() else '2026-11-14T12:00:00+00:00')
    # Private mode does not emit HTTP paths/query strings or SDK bodies.
    logging.getLogger('httpx').setLevel(logging.WARNING);logging.getLogger('openai').setLevel(logging.WARNING)
    return app

def create_protected(cfg,provider=None,planner=None):
    from backend.release.web import ProtectedApp
    from backend.release.api import mount
    from fastapi.responses import FileResponse,HTMLResponse,JSONResponse
    from backend.release.auth import AccessError
    app=create_core(cfg,provider,planner);protected=ProtectedApp(app,cfg);mount(app,protected.access,cfg)
    @app.exception_handler(AccessError)
    async def access_error(request,exc):return JSONResponse({'error':{'code':exc.code,'message':exc.message}},status_code=exc.status)
    @app.get('/{path:path}',include_in_schema=False)
    async def frontend(path:str):
        if path.startswith(('api/','access/')):raise AccessError('NOT_FOUND','地址不存在。',404)
        target=(cfg.frontend/path).resolve()
        if not target.is_relative_to(cfg.frontend):raise AccessError('NOT_FOUND','地址不存在。',404)
        if target.is_file() and target.name!='index.html':return FileResponse(target)
        html=(cfg.frontend/'index.html').read_text().replace('</head>','<meta name="lucky-protected" content="1"></head>')
        return HTMLResponse(html)
    return protected
