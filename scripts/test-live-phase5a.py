"""Eight bounded synthetic end-to-end probes, zero retries; never uses product records."""
import json
import shutil
import os
import sys
import time
from pathlib import Path
from dataclasses import replace
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.config import ROOT, Settings
from backend.api.app import create_app

out=ROOT/'artifacts/phase5a/live-results.json'
if out.exists():raise SystemExit('Existing live results preserved; refusing automatic repeat.')
out.parent.mkdir(parents=True,exist_ok=True)
index=ROOT/'artifacts/phase5a/knowledge-copy'
if not index.exists():shutil.copytree(ROOT/'data/knowledge/health-v1-20261015',index)
settings=replace(Settings.from_env(),db_path=ROOT/'artifacts/phase5a/live-synthetic.db',synthetic=True)
report=dict(synthetic=True,budget=8,attempted=0,model=settings.model,results=[],reported_cost=None)
def save():out.write_text(json.dumps(report,ensure_ascii=False,indent=2));out.chmod(0o600)
if settings.db_path.exists():raise SystemExit('Existing live synthetic DB preserved.')
if not settings.api_key:
    report['blocked']='MODEL_NOT_CONFIGURED';save();raise SystemExit('No Key configured; no calls sent.')
os.environ.update(LUCKY_SYNTHETIC='1',LUCKY_RAG_INDEX_DIR=str(ROOT/'artifacts/phase5a/knowledge-copy'))
with TestClient(create_app(settings)) as c:
    c.post('/api/pets',json={'name':'Synthetic Lucky','species':'cat'})
    c.post('/api/health/daily',json={'date':str(c.app.state.store.today()),'steps':8000,'active_kcal':400,'sleep_hours':7})
    m=c.post('/api/memories',json={'slot':'activity','content':'散步'}).json()
    cid=str(uuid4())
    for i in range(500):c.app.state.store.save_turn(cid,f'合成闲聊第{i+1}轮：今天向伙伴问好。','收到，这是模拟闲聊。',synthetic=True)
    probes=[
        ('after_500','你记得我的运动偏好吗？只依据已确认记忆回答。',cid),
        ('cross_session','我的运动偏好是什么？',None),
        ('update','现在我的运动偏好是什么？',None),
        ('historical','以前的运动偏好是什么？不要当作当前偏好。',None),
        ('irrelevant','用一句话解释二进制搜索。',None),
        ('deleted','你记得我以前和现在的运动偏好吗？没有记录请说不知道。',cid),
        ('business','今天记录了多少步？',None),
        ('rag','一般成人睡眠有什么习惯建议？请给出资料来源。',None),
    ]
    for name,q,conversation in probes:
        if name=='update':
            m=c.patch('/api/memories/'+m['id'],json={'content':'游泳','version':m['version']}).json()
        if name=='deleted':
            assert c.delete('/api/memories/'+m['id'],params={'version':m['version']}).status_code==204
        report['attempted']+=1;save();start=time.perf_counter()
        result=c.post('/api/chat',json={'message':q,'conversation_id':conversation})
        report['results'].append(dict(case=name,question=q,http_status=result.status_code,elapsed_ms=round((time.perf_counter()-start)*1000),response=result.json()))
        save()
        if result.status_code!=200:
            report['blocked']='Stopped on first failed model/API question; no retries';save();break
print(json.dumps({'attempted':report['attempted'],'http_statuses':[r['http_status'] for r in report['results']]},ensure_ascii=False))
