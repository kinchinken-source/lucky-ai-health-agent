"""Two no-Memory controls; combined with the eight main probes, at most ten questions."""
import json,sys,time
from pathlib import Path
from dataclasses import replace
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.config import ROOT,Settings
from backend.api.app import create_app
from fastapi.testclient import TestClient
main=ROOT/'artifacts/phase5a/live-results.json';out=ROOT/'artifacts/phase5a/live-control.json'
if out.exists():raise SystemExit('Control results exist; no repeat allowed.')
prior=json.loads(main.read_text())
if prior['attempted']!=8 or len(prior['results'])!=8 or any(r['http_status']!=200 for r in prior['results']):
    raise SystemExit('Main experiment incomplete; no control calls.')
settings=replace(Settings.from_env(),db_path=ROOT/'artifacts/phase5a/control-synthetic.db',synthetic=True,memory_enabled=False)
if settings.db_path.exists():raise SystemExit('Existing control DB preserved.')
report=dict(synthetic=True,memory_enabled=False,budget=2,attempted=0,results=[])
def save():out.write_text(json.dumps(report,ensure_ascii=False,indent=2));out.chmod(0o600)
if not settings.api_key:report['blocked']='MODEL_NOT_CONFIGURED';save();raise SystemExit('No key.')
with TestClient(create_app(settings)) as c:
    c.post('/api/memories',json={'slot':'activity','content':'散步'})
    cid=str(uuid4())
    for i in range(500):c.app.state.store.save_turn(cid,f'合成闲聊第{i+1}轮：今天向伙伴问好。','收到，这是模拟闲聊。',synthetic=True)
    for name,q,conversation in [('after_500','你记得我的运动偏好吗？只依据已确认记忆回答。',cid),('cross_session','我的运动偏好是什么？',None)]:
        report['attempted']+=1;save();start=time.perf_counter()
        r=c.post('/api/chat',json={'message':q,'conversation_id':conversation})
        report['results'].append(dict(case=name,http_status=r.status_code,elapsed_ms=round((time.perf_counter()-start)*1000),response=r.json()));save()
        if r.status_code!=200:break
print('Control experiment stopped after',report['attempted'],'questions; combined maximum 10.')
