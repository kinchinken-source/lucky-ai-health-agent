"""Opt-in browser app: fake LLM only; real tools, RAG, SQLite and HTTP stack."""
import json
from backend.api.app import create_app
from backend.config import Settings

class BrowserProvider:
    async def complete(self,messages,allow_tools):
        if messages[-1]['role']=='tool':
            results=[]
            for m in reversed(messages):
                if m['role']!='tool':break
                results.append(json.loads(m['content']))
            evidence=next((r for r in results if 'evidence' in r),None)
            if evidence is not None:
                reply='一般资料：\n\n'+'\n\n'.join(c['text']+'[资料:'+c['id']+']' for c in evidence['evidence'][:2])
                if not evidence['evidence']:reply='当前证据不足。'
                return {'role':'assistant','content':reply},{'total_tokens':0}
            health=results[0];steps=health.get('steps')
            reply=('演示记录：' if health.get('is_demo') else '你今天的手动记录：')+(f'{steps}步。' if steps is not None else '步数未记录。')
            return {'role':'assistant','content':reply},{'total_tokens':0}
        question=messages[-1]['content']
        knowledge=any(w in question for w in ('资料','指南','睡眠建议','火星'))
        function={'name':'search_health_knowledge','arguments':json.dumps({'query':question},ensure_ascii=False)} if knowledge else {'name':'get_today_health','arguments':'{}'}
        return {'role':'assistant','content':None,'tool_calls':[{'id':'browser-query','type':'function','function':function}]},{'total_tokens':0}
    async def close(self):pass

settings=Settings.from_env()
settings.api_key='fake-provider-no-network';settings.model='fake-provider-browser'
app=create_app(settings,BrowserProvider())
