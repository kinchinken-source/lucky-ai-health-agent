import json,os,hashlib,time
from pathlib import Path
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from backend.release.config import ReleaseConfig
from backend.release.runtime import create_protected
from backend.release.auth import AccessStore

PASSWORD='fictional-test-password-v27'
@pytest.fixture
def protected(tmp_path,monkeypatch):
 root=tmp_path/'private';root.mkdir(mode=0o700);front=root/'frontend';front.mkdir();(front/'index.html').write_text('<html><head></head><body>Lucky protected</body></html>')
 rag=root/'public/rag';rag.mkdir(parents=True)
 data=dict(schema=1,product='lucky-private-instance',instance_id=str(uuid4()),port=18227,source=str(Path.cwd()),python=str(Path.cwd()/'.venv-2/bin/python'),frontend=str(front),rag=str(rag),synthetic=True,fake=True)
 (root/'instance.json').write_text(json.dumps(data));cfg=ReleaseConfig.read(root)
 for k in ('LUCKY_DB_PATH','LUCKY_RAG_INDEX_DIR','LUCKY_SYNTHETIC','LUCKY_SYNTHETIC_DATE','LUCKY_PROTECTED_ROOT','HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE','TOKENIZERS_PARALLELISM','PYTHONDONTWRITEBYTECODE'):
  monkeypatch.setenv(k,os.getenv(k,''))
 app=create_protected(cfg)
 with TestClient(app,base_url='http://127.0.0.1:18227',follow_redirects=False) as c:yield c,app,cfg

def setup(c,app):
 token=app.access.setup_link('http://127.0.0.1:18227').split('#')[1]
 response=c.post('/access/setup',json=dict(token=token,password=PASSWORD),headers={'Origin':'http://127.0.0.1:18227'})
 assert response.status_code==200,response.text
 return token

def test_entire_app_api_docs_metrics_and_static_require_owner(protected):
 c,app,cfg=protected
 for path in ('/api/healthcheck','/api/memories','/api/planning/rolling/cycles','/api/performance/metrics','/access/account','/access/session'):
  assert c.get(path).status_code==401,path
 for path in ('/','/docs','/openapi.json','/assets/private.js'):
  r=c.get(path);assert r.status_code==303 and r.headers['location']=='/access/login'
 assert c.get('/access/ready').json()['protected']
 assert c.get('/access/ready',headers={'Host':'attacker.example'}).status_code==400
 assert c.post('/access/login',json={'password':PASSWORD},headers={'Origin':'https://attacker.example'}).status_code==403
 assert c.post('/access/login',json={'password':PASSWORD}).status_code==403

def test_setup_replay_sessions_revocation_and_cookie_protection(protected):
 c,app,cfg=protected;token=setup(c,app)
 assert c.get('/api/healthcheck').status_code==200
 assert c.get('/').headers['cache-control']=='no-store'
 cookie=c.cookies.get(cfg.cookie);assert cookie and cookie not in cfg.access.read_bytes().decode(errors='ignore')
 r=c.post('/access/setup',json=dict(token=token,password=PASSWORD),headers={'Origin':'http://127.0.0.1:18227'});assert r.status_code==403
 with app.access.connect() as db:assert not db.execute('SELECT setup_hash FROM owner').fetchone()[0]
 assert c.post('/access/logout',json={},headers={'Origin':'http://127.0.0.1:18227'}).status_code==200
 c.cookies.set(cfg.cookie,cookie);assert c.get('/api/healthcheck').status_code==401
 response=c.post('/access/login',json={'password':PASSWORD},headers={'Origin':'http://127.0.0.1:18227'})
 assert 'httponly' in response.headers['set-cookie'].lower() and 'samesite=strict' in response.headers['set-cookie'].lower()
 assert 'frame-ancestors' in response.headers['content-security-policy']

def test_origin_enforced_for_mutation_and_login_limit_survives_reopen(protected):
 c,app,cfg=protected;setup(c,app)
 assert c.post('/api/pets',json={'name':'Synthetic','species':'cat'}).status_code==403
 assert c.post('/api/pets',json={'name':'Synthetic','species':'cat'},headers={'Origin':'null'}).status_code==403
 assert c.post('/api/pets',json={'name':'Synthetic','species':'cat'},headers={'Origin':'http://127.0.0.1:18227'}).status_code==201
 for i in range(5):assert c.post('/access/login',json={'password':'incorrect'},headers={'Origin':'http://127.0.0.1:18227'}).status_code==401
 assert AccessStore(cfg.access).session(c.cookies.get(cfg.cookie))
 assert c.post('/access/login',json={'password':PASSWORD},headers={'Origin':'http://127.0.0.1:18227'}).status_code==429

def test_reviews_are_versioned_idempotent_and_never_plan_approval(protected):
 c,app,cfg=protected;setup(c,app);headers={'Origin':'http://127.0.0.1:18227'}
 bank=c.get('/api/release/review-samples').json();assert len(bank['samples'])>=30
 assert all(s['professional_review']=='pending' and s['owner_review'] is None for s in bank['samples'])
 sid=bank['samples'][0]['id'];body=dict(decision='unclear',population='unknown',note='合成核对：尚不能确认个体适用性。',expected_revision=0)
 first=c.post('/api/release/review-samples/'+sid,json=body,headers=headers);assert first.status_code==200
 assert c.post('/api/release/review-samples/'+sid,json=body,headers=headers).json()['revision']==1
 assert c.post('/api/release/review-samples/'+sid,json=body|{'note':'另一个并发修改'},headers=headers).status_code==409
 with app.state.store.connect() as db:assert db.execute('SELECT COUNT(*) FROM plan_approvals').fetchone()[0]==0
 sample=c.get('/api/release/review-samples').json()['samples'][0];assert sample['professional_review']=='pending' and sample['owner_review']['revision']==1

def test_delete_source_means_missing_and_export_excludes_credentials(protected):
 c,app,cfg=protected;setup(c,app);headers={'Origin':'http://127.0.0.1:18227'}
 c.post('/api/pets',json={'name':'Synthetic','species':'cat'},headers=headers)
 c.post('/api/health/daily',json={'date':'2026-11-14','steps':1234},headers=headers)
 assert c.post('/api/release/delete-health',json={'date':'2026-11-14'},headers=headers).status_code==422
 r=c.post('/api/release/delete-health',json={'date':'2026-11-14','confirm_source_only':True},headers=headers)
 assert r.status_code==200 and not r.json()['historical_copies_removed']
 assert c.get('/api/health/summary').json()['days'][-1]['steps'] is None
 result=c.post('/api/release/export',json={},headers=headers).json();assert 'owner' not in result['tables'] and 'sessions' not in result['tables']
 assert PASSWORD not in json.dumps(result)


def test_other_instance_cookie_and_ids_cannot_access_this_users_data(protected,tmp_path):
 c,app,cfg=protected;setup(c,app);headers={'Origin':'http://127.0.0.1:18227'}
 memory=c.post('/api/memories',json={'slot':'activity','content':'合成用户A偏好舒适步行'},headers=headers).json()
 cookie=c.cookies.get(cfg.cookie);root=tmp_path/'other-owner';root.mkdir(mode=0o700)
 data=json.loads((cfg.root/'instance.json').read_text());data.update(instance_id=str(uuid4()),port=18228)
 (root/'instance.json').write_text(json.dumps(data));other=ReleaseConfig.read(root);second=create_protected(other)
 with TestClient(second,base_url='http://127.0.0.1:18228') as client:
  client.cookies.set(other.cookie,cookie)
  assert client.get('/api/memories').status_code==401
  token=second.access.setup_link('http://127.0.0.1:18228').split('#')[1]
  assert client.post('/access/setup',json=dict(token=token,password=PASSWORD),headers={'Origin':'http://127.0.0.1:18228'}).status_code==200
  assert client.get('/api/memories').json()==[]
  assert client.delete('/api/memories/'+memory['id']+'?version=1',headers={'Origin':'http://127.0.0.1:18228'}).status_code==404
 assert c.get('/api/memories').json()[0]['content']=='合成用户A偏好舒适步行'
