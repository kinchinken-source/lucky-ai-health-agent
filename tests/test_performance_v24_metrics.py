import json,sqlite3,threading,time
from backend.config import Settings
from backend.api.app import create_app
from backend.observability.performance import Metrics
from fastapi.testclient import TestClient
from test_backend import FakeProvider

def test_metrics_use_route_templates_and_keep_private_values_out(tmp_path):
 cfg=Settings(db_path=tmp_path/'test.sqlite',synthetic=True,performance_enabled=True,performance_run_id='unit',performance_workload='A',performance_path=tmp_path/'metrics.jsonl')
 with TestClient(create_app(cfg,FakeProvider())) as c:
  c.post('/api/pets',json={'name':'private-secret-health-label','species':'cat'})
  c.get('/api/health/summary?secret=private-token')
  metrics=c.get('/api/performance/metrics').json()
  assert any(g['endpoint']=='/api/health/summary' and not g['p99_stable'] for g in metrics['groups'])
 text=(tmp_path/'metrics.jsonl').read_text();assert 'private' not in text and 'secret' not in text
 assert any(json.loads(l)['metric']=='sqlite.write' for l in text.splitlines())

def test_metrics_sink_failure_does_not_fail_business(tmp_path):
 m=Metrics('unit','A',tmp_path,True);m.observe('api',1,'/api/healthcheck');assert m.sink_errors==1

def test_snapshot_exposes_safe_gauges_usage_and_stage_timeouts(tmp_path):
 from backend.observability.performance import Metrics,CONTEXT
 from backend.observability.trace import span
 from backend.errors import AppError
 import pytest
 m=Metrics('test','fault',enabled=True);m.observe('resource',0,rss_bytes=1234,active_tasks=2,queue_length=3)
 m.observe('usage',0,endpoint='/api/tasks/chat',prompt_tokens=20,cost_cny_estimate=.001)
 token=CONTEXT.set((m,lambda:'/api/tasks/chat'))
 try:
  with pytest.raises(AppError):
   with span('llm'):raise AppError(504,'MODEL_TIMEOUT','synthetic timeout')
 finally:CONTEXT.reset(token)
 g=m.snapshot()['groups'];assert next(v for v in g if v['metric']=='resource')['last_values']['queue_length']==3
 assert next(v for v in g if v['metric']=='usage')['totals']['prompt_tokens']==20
 assert next(v for v in g if v['metric']=='llm')['status']=='timeout'
