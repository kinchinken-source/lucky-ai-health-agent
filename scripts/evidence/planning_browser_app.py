"""Serve a COPY of a real-model synthetic case. All new model calls are disabled."""
import os
from pathlib import Path
from backend.api.app import create_app
from backend.config import Settings
root=Path(os.environ['LUCKY_RESEARCH_BROWSER_ROOT']).resolve()
if root.parent!=Path('/tmp') or not root.name.startswith('lucky-evidence-planning-'):raise ValueError('Synthetic browser root required')
class ReadOnlyChat:
    async def complete(self,*args,**kwargs):raise RuntimeError('Browser inspection must not issue a model request')
    async def close(self):pass
class ReadOnlyPlanner:
    synthetic=False
    def generate(self,*args,**kwargs):raise RuntimeError('Browser inspection must not generate or approve')
settings=Settings(db_path=root/'browser.sqlite',synthetic=True,synthetic_date='2026-11-17',planning_enabled=True,planning_rolling_enabled=True,agent_product_enabled=True,planning_demo=False)
app=create_app(settings,ReadOnlyChat(),ReadOnlyPlanner())
