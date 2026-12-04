"""Real-provider synthetic application/Worker factory for V2.6 acceptance.
Uses the production create_app, durable Worker and existing transport ledger.
"""
from pathlib import Path
from dataclasses import replace
from datetime import datetime
import os,json,asyncio,signal
from backend.config import Settings
from backend.api.app import create_app
from performance.live_support import Ledger,CASE

def build(root,case_id):
    root=Path(root).resolve()
    if root.parent!=Path('/tmp') or not root.name.startswith('lucky24-live-v26-') or not case_id.replace('-','').isalnum():
        raise ValueError('Dedicated synthetic root and case required')
    folder=root/case_id;folder.mkdir(exist_ok=True)
    os.environ.update(LUCKY_SYNTHETIC='1',LUCKY_DB_PATH=str(folder/'synthetic.sqlite'),
        LUCKY_RAG_INDEX_DIR=str(root/'rag'),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',
        TOKENIZERS_PARALLELISM='false',PYTHONDONTWRITEBYTECODE='1')
    cfg=replace(Settings.from_env(),synthetic=True,synthetic_date='2026-11-14',model='deepseek-flash',
        planning_enabled=True,planning_rolling_enabled=True,agent_product_enabled=True,planning_demo=False,
        tasks_enabled=True,concurrency_enabled=True,worker_concurrency=1,worker_lease_seconds=5,
        task_queue_size=16,provider_concurrency=2,agent_requests_per_minute=0,
        db_batch_reads=True,public_cache_enabled=True,llm_stream_metrics=True,
        performance_enabled=True,performance_run_id=case_id,performance_workload='live',performance_path=folder/'metrics.jsonl',
        context_budget=48000,context_tool_budget=16000,llm_timeout=90,agent_timeout=210,tool_timeout=30,rag_timeout=45,task_timeout=240)
    ledger=Ledger(root,cfg.api_key);CASE.set(case_id);accounting=ledger.instrumentation();accounting.__enter__()
    app=create_app(cfg)
    def now():
        p=folder/'clock.json'
        return datetime.fromisoformat(json.loads(p.read_text())['now'] if p.exists() else '2026-11-14T04:00:00+00:00')
    app.state.store.now=now
    if os.getenv('LUCKY26_TOOL_FAULT')=='1':
        original=app.state.agent.tool
        async def faulty(name,raw,*args,**kw):
            marker=folder/'tool-fault-injected.json'
            if name=='get_health_insights' and not marker.exists():
                marker.write_text(json.dumps({'tool':name,'fault':'synthetic_once_before_side_effect'}))
                # Return the same safe tool error shape consumed by the real loop.
                return {'error':{'code':'TOOL_FAILED','message':'合成故障：查询暂不可用，请显式重试或说明局限。'}}
            return await original(name,raw,*args,**kw)
        app.state.agent.tool=faulty
    marker=os.getenv('LUCKY26_PAUSE_AFTER_PROVIDER')
    if marker:
        target=Path(marker).resolve()
        if not target.is_relative_to(root):raise ValueError('Synthetic marker required')
        def pause(ctx):
            import time
            target.write_text(json.dumps({'task_id':ctx['id'],'step':ctx['step']}));time.sleep(120)
        app.state.provider_manager.journal.after_complete=pause
    return app,ledger,accounting

def main():
    from backend.tasks.worker import Worker
    app,ledger,accounting=build(os.environ['LUCKY26_ROOT'],os.environ['LUCKY26_CASE'])
    worker=Worker(app,app.state.tasks);loop=asyncio.new_event_loop();asyncio.set_event_loop(loop)
    for sig in (signal.SIGTERM,signal.SIGINT):loop.add_signal_handler(sig,worker.stop.set)
    try:loop.run_until_complete(worker.run())
    finally:loop.close();accounting.__exit__(None,None,None)
if __name__=='__main__':main()
