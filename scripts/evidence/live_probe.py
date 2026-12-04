"""Real public retrieval through the normal synthetic app. Zero LLM calls.

The chat fixture derives its citation from the actual tool response; this tests
routing/persistence, not DeepSeek answer quality. Both public indexes are tried
once and failures are retained. No fallback source or clinical approval.
"""
import argparse,json,os,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--index',type=Path,required=True);a=p.parse_args()
    root=a.root.resolve()
    if not root.is_relative_to(Path('/tmp')):raise ValueError('Synthetic /tmp required')
    root.mkdir(parents=True,exist_ok=False)
    os.environ.pop('DEEPSEEK_API_KEY',None);os.environ.pop('OPENAI_API_KEY',None);os.environ.pop('LUCKY_PROTECTED_ROOT',None)
    os.environ.update(LUCKY_SYNTHETIC='1',LUCKY_EVIDENCE_CORE_ENABLED='1',LUCKY_RAG_INDEX_DIR=str(a.index.resolve()),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    from backend.api.app import create_app
    from backend.config import Settings
    from fastapi.testclient import TestClient
    class ChatTransportFixture:
        def __init__(self):self.calls=0
        async def complete(self,messages,allow_tools):
            self.calls+=1
            if self.calls==1:
                return ({'role':'assistant','content':None,'tool_calls':[dict(id='research',type='function',function=dict(name='search_health_knowledge',arguments=json.dumps({'query':'resistance training frequency hypertrophy systematic review','intent':'research'})))]},{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0})
            data=json.loads(messages[-1]['content']);source=next((s for s in data.get('evidence',[]) if s['id'].startswith('MED:')),None)
            reply=('索引返回：'+source['title']+'；适用人群与结论仍需核对。[资料:'+source['id']+']') if source else '本次未获得可核对的在线论文。'
            return ({'role':'assistant','content':reply},{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0})
        async def close(self):pass
    app=create_app(Settings(db_path=root/'synthetic.sqlite',synthetic=True,synthetic_date='2026-11-17',planning_enabled=True,
        planning_rolling_enabled=True,agent_product_enabled=True,planning_demo=False,rag_timeout=60,agent_timeout=90,context_budget=48000,context_tool_budget=24000),ChatTransportFixture())
    results={'paid_model_requests':0,'chat_provider':'transport fixture; no claim of model quality','public_api_failures':[]}
    with TestClient(app,raise_server_exceptions=False) as client:
        t=time.perf_counter();response=client.post('/api/chat',json={'message':'帮我找力量训练频率和肌肥大的系统综述'})
        results['chat']=dict(http_status=response.status_code,latency_ms=(time.perf_counter()-t)*1000,body=response.json())
        if response.status_code==200:
            body=response.json();history=client.get('/api/chat/history',params={'conversation_id':body['conversation_id']})
            results['history_source_metadata_preserved']=history.status_code==200 and history.json()['messages'][-1]['sources']==body['sources']
        # Exercise the real PubMed client through the existing product endpoint.
        t=time.perf_counter();response=client.post('/api/planning/product/research',json={'query':'resistance training frequency hypertrophy systematic review','source':'pubmed'})
        results['pubmed']=dict(http_status=response.status_code,latency_ms=(time.perf_counter()-t)*1000,body=response.json())
        if response.status_code!=200:results['public_api_failures'].append('pubmed')
        if results['chat']['http_status']!=200 or not results['chat']['body'].get('sources'):results['public_api_failures'].append('chat_online_retrieval')
        with app.state.store.connect() as db:
            results['pending_online_records']=db.execute("SELECT COUNT(*) FROM evidence_references WHERE id LIKE 'MED:%' AND json_extract(body,'$.review_status')='pending'").fetchone()[0]
            results['approvals']=db.execute('SELECT COUNT(*) FROM plan_approvals').fetchone()[0]
    # Persist bibliographic provenance and bounded public excerpts, not entire
    # unlicensed abstracts. Full business results stay in the synthetic store.
    def excerpts(value):
        if isinstance(value,dict):return {k:(v[:240] if k in ('text','excerpt') and isinstance(v,str) else excerpts(v)) for k,v in value.items()}
        if isinstance(value,list):return [excerpts(v) for v in value]
        return value
    results=excerpts(results);results['artifact_public_text_limit_chars']=240
    (root/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
    print(json.dumps({k:v for k,v in results.items() if k not in ('chat','pubmed')},ensure_ascii=False))
    print('chat_http',results['chat']['http_status'],'pubmed_http',results['pubmed']['http_status'])
if __name__=='__main__':main()
