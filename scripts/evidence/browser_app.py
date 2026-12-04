"""Loopback synthetic UI fixture: real RAG, no model or online API calls."""
import json,os
from pathlib import Path
from backend.api.app import create_app
from backend.config import Settings
root=Path(os.environ['LUCKY_EVIDENCE_TEST_ROOT']).resolve()
if not str(root).startswith('/tmp/lucky-evidence-v27-'):raise ValueError('Dedicated synthetic root required')
class ChatFixture:
    async def complete(self,messages,allow_tools):
        if messages[-1]['role']!='tool':
            return {'role':'assistant','content':None,'tool_calls':[dict(id='local',type='function',function=dict(name='search_health_knowledge',arguments=json.dumps({'query':messages[-1]['content']})))]},{'total_tokens':0}
        result=json.loads(messages[-1]['content']);sources=result.get('evidence',[])
        reply=('公开来源笔记：'+sources[0]['text']+'[资料:'+sources[0]['id']+']') if sources else '资料不足。'
        return {'role':'assistant','content':reply},{'total_tokens':0}
    async def close(self):pass
class NoPlanningFixture:
    synthetic=True
    def generate(self,*args,**kwargs):raise AssertionError('Planning is outside this UI fixture')
# Inert UI availability marker, not an API credential. Both injected providers
# make an external model call impossible, even if the fixture is misused.
app=create_app(Settings(db_path=root/'browser.sqlite',api_key='synthetic-ui-fixture',model='no-network-fixture',
    synthetic=True,synthetic_date='2026-11-17',planning_enabled=True,
    planning_rolling_enabled=True,agent_product_enabled=True,rag_timeout=60,agent_timeout=90),ChatFixture(),NoPlanningFixture())
# Network to primary literature is exercised separately by live_probe. A UI
# fixture must fail explicitly if a local-guidance request unexpectedly goes online.
def unexpected(*args,**kwargs):raise AssertionError('Unexpected online API in local browser fixture')
app.state.planning.evidence.research=unexpected
