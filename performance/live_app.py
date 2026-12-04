"""Dedicated synthetic API or separate Worker for V2.4 live acceptance."""
import os,json,asyncio,signal
from pathlib import Path
from datetime import datetime
from dataclasses import replace
from backend.config import Settings
from backend.api.app import create_app
from performance.live_support import Ledger,CASE
ROOT=Path(os.environ['LUCKY24_LIVE_ROOT']).resolve();name=os.environ.get('LUCKY24_SCENARIO','mobile-browser')
if ROOT.parent!=Path('/tmp') or not ROOT.name.startswith('lucky24-live-') or not name.replace('-','').isalnum():raise ValueError('Dedicated synthetic root/scenario required')
folder=ROOT/name;folder.mkdir(exist_ok=True)
os.environ['LUCKY_DB_PATH']=str(folder/'synthetic.sqlite')
cfg=Settings.from_env();cfg=replace(cfg,synthetic=True,synthetic_date='2026-11-10',planning_enabled=True,planning_rolling_enabled=True,agent_product_enabled=True,planning_demo=False,tasks_enabled=True,performance_enabled=True,performance_run_id=name,performance_workload='live',performance_path=folder/'metrics.jsonl',concurrency_enabled=True,provider_concurrency=3,worker_concurrency=2,agent_requests_per_minute=60,db_batch_reads=True,public_cache_enabled=True,llm_stream_metrics=True,llm_timeout=90,agent_timeout=180,tool_timeout=15,rag_timeout=45,context_budget=32000,context_tool_budget=12000,task_timeout=210)
ledger=Ledger(ROOT,cfg.api_key);CASE.set(name)
accounting=ledger.instrumentation();accounting.__enter__()
app=create_app(cfg)
marker=os.getenv('LUCKY24_PAUSE_AFTER_PROVIDER')
if marker:
 if not cfg.synthetic or not Path(marker).resolve().is_relative_to(ROOT):raise ValueError('Synthetic marker path required')
 def pause(ctx):
  import time
  Path(marker).write_text(json.dumps({'task_id':ctx['id'],'step':ctx['step']}));time.sleep(120)
 app.state.provider_manager.journal.after_complete=pause
clock=ROOT/'mobile-clock.json'
def now():return datetime.fromisoformat(json.loads(clock.read_text())['now'] if clock.exists() else '2026-11-10T12:00:00+00:00')
app.state.store.now=now
if __name__=='__main__':
 from backend.tasks.worker import Worker
 worker=Worker(app,app.state.tasks);loop=asyncio.new_event_loop();asyncio.set_event_loop(loop)
 for sig in (signal.SIGTERM,signal.SIGINT):loop.add_signal_handler(sig,worker.stop.set)
 loop.run_until_complete(worker.run());loop.close()
