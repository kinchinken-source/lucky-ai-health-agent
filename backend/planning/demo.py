"""Explicit isolated, persistent demo entrypoint. Never loads .env or an API key."""
import os
from pathlib import Path
from backend.api.app import create_app
from backend.config import Settings, ROOT


class DemoChat:
    async def complete(self,messages,allow_tools):
        return {'role':'assistant','content':'这是隔离演示环境，请在计划中心体验草稿、审批与执行。'},{}
    async def close(self):pass


directory=Path(os.environ.get('LUCKY_DEMO_DIR',ROOT/'artifacts/lucky2/demo')).resolve()
if directory==ROOT/'data' or ROOT/'data' in directory.parents:
    raise ValueError('Demo must not use product data')
app=create_app(Settings(db_path=directory/'demo.db',synthetic=True,planning_enabled=True,planning_demo=True,
    planning_rolling_enabled=os.environ.get('LUCKY_PLANNING_ROLLING_ENABLED')=='1',
    synthetic_date=os.environ.get('LUCKY_SYNTHETIC_DATE')),DemoChat())
