"""Dedicated real-Provider app for synthetic browser acceptance only."""
import sys,json,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import v23_live_support as live
from backend.api.app import create_app
from backend.agent.runtime import DeepSeekProvider
from backend.planning.provider import SlotDeepSeekPlanner
from datetime import datetime
live.CASE='mobile-frontend'
cfg=live.settings(os.getenv('LUCKY23_SCENARIO','mobile-browser'))
if not cfg.api_key:raise RuntimeError('DEEPSEEK_API_KEY PRESENT=false; existing configuration was not changed')
# Budget instrumentation remains active for the process lifetime.
accounting=live.instrumentation();accounting.__enter__()
app=create_app(cfg,DeepSeekProvider(cfg),SlotDeepSeekPlanner(cfg))
clock=live.ROOT/'mobile-clock.json'
def synthetic_now():
 value=json.loads(clock.read_text())['now'] if clock.exists() else '2026-11-10T12:00:00+00:00'
 return datetime.fromisoformat(value)
app.state.store.now=synthetic_now
if __name__=='__main__':
 import uvicorn
 uvicorn.run(app,host='127.0.0.1',port=18063,access_log=False)
