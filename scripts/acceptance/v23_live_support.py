"""Isolated acceptance transport accounting; no alternate model or runtime."""
import os,json,time,fcntl,contextlib
from pathlib import Path
from datetime import datetime,timezone
from unittest.mock import patch
import httpx
from openai import OpenAI as SyncOpenAI,AsyncOpenAI as AsyncOpenAI
from backend.observability.pricing import estimate_cost,SOURCE,VERSION
ROOT=Path(os.environ['LUCKY23_LIVE_ROOT']).resolve()
if ROOT.parent!=Path('/tmp') or not ROOT.name.startswith('lucky23-live-'):raise ValueError('Use a dedicated /tmp/lucky23-live-* directory')
ROOT.mkdir(exist_ok=True,parents=True)
from backend.config import Settings
# Resolve dotenv using the existing loader, with a process-local synthetic path.
os.environ['LUCKY_DB_PATH']=str(ROOT/'configuration-only.sqlite')
SECRET=Settings.from_env().api_key
CASE='preflight'

def save(path,data):
 text=json.dumps(data,ensure_ascii=False,indent=2,default=str)
 if SECRET and SECRET in text:text=text.replace(SECRET,'[REDACTED]')
 path=Path(path);path.parent.mkdir(exist_ok=True,parents=True);path.write_text(text);path.chmod(0o600)

@contextlib.contextmanager
def locked():
 with (ROOT/'budget.lock').open('a') as f:
  fcntl.flock(f,fcntl.LOCK_EX)
  path=ROOT/'usage.json';d=json.loads(path.read_text()) if path.exists() else dict(budget_cny=30,request_limit=200,price_source=SOURCE,price_version=VERSION,stop=None,requests=[])
  try:yield d
  finally:save(path,d)

def begin(request):
 assert request.method=='POST' and request.url.host=='api.deepseek.com' and request.url.path=='/chat/completions'
 body=json.loads(request.content)
 assert body['model']=='deepseek-flash' and body['max_tokens']<=4096
 # Reserve a conservative upper cost from the actual UTF8 prompt size and max output.
 bound=(len(request.content)*2+body['max_tokens']*8)/1e6
 with locked() as d:
  spent=sum(r.get('cost_cny_upper',r.get('reserved_cost',0)) for r in d['requests'])
  if d['stop'] or len(d['requests'])>=200 or spent+bound>30:raise RuntimeError('LIVE_BUDGET_STOP')
  if any(r['status']=='reserved' for r in d['requests']):
   d['stop']='UNRESOLVED_BILLABLE_REQUEST';raise RuntimeError('UNRESOLVED_BILLABLE_REQUEST')
  seq=len(d['requests'])+1
  row=dict(sequence=seq,case=CASE,status='reserved',started_at=datetime.now(timezone.utc).isoformat(),reserved_cost=bound,model=body['model'],max_tokens=body['max_tokens'],sdk_retries=0,http_attempts=1)
  d['requests'].append(row)
 save(ROOT/f'requests/{seq:03}-request.json',body)
 return seq,time.perf_counter()

def finish(seq,started,response=None,error=None):
 with locked() as d:
  row=d['requests'][seq-1];row['latency_ms']=round(1000*(time.perf_counter()-started),2)
  if error:
   row.update(status='transport_error',error_type=type(error).__name__);d['stop']='UNKNOWN_USAGE';return
  row['http_status']=response.status_code
  try:data=response.json()
  except Exception:data={}
  row['request_id']=response.headers.get('x-ds-request-id') or response.headers.get('x-request-id') or data.get('id')
  usage=data.get('usage');row.update(status='received' if response.is_success else 'api_error',response_model=data.get('model'),usage=usage)
  if not response.is_success or not usage or any(type(usage.get(k))is not int for k in ('prompt_tokens','completion_tokens')):
   d['stop']='AUTHENTICATION' if response.status_code in (401,403) else 'UNKNOWN_USAGE'
  elif data.get('model')!='deepseek-flash':d['stop']='UNVERIFIED_MODEL_PRICE'
  else:
   row['cost_cny_estimate']=estimate_cost(usage,datetime.fromisoformat(row['started_at']))
   row['cost_cny_upper']=(usage['prompt_tokens']*2+usage['completion_tokens']*8)/1e6
   row['finish_reason']=(data.get('choices') or [{}])[0].get('finish_reason')
  save(ROOT/f'requests/{seq:03}-response.json',data)

class Transport(httpx.BaseTransport):
 def __init__(self):self.inner=httpx.HTTPTransport(retries=0)
 def handle_request(self,request):
  seq,started=begin(request)
  try:r=self.inner.handle_request(request);r.read();finish(seq,started,r);return r
  except BaseException as e:finish(seq,started,error=e);raise
 def close(self):self.inner.close()
class AsyncTransport(httpx.AsyncBaseTransport):
 def __init__(self):self.inner=httpx.AsyncHTTPTransport(retries=0)
 async def handle_async_request(self,request):
  seq,started=begin(request)
  try:r=await self.inner.handle_async_request(request);await r.aread();finish(seq,started,r);return r
  except BaseException as e:finish(seq,started,error=e);raise
 async def aclose(self):await self.inner.aclose()

def sync_factory(**kwargs):
 assert kwargs['max_retries']==0 and kwargs['base_url']=='https://api.deepseek.com'
 return SyncOpenAI(**kwargs,http_client=httpx.Client(transport=Transport(),timeout=kwargs.get('timeout',90),follow_redirects=False))
def async_factory(**kwargs):
 assert kwargs['max_retries']==0 and kwargs['base_url']=='https://api.deepseek.com'
 return AsyncOpenAI(**kwargs,http_client=httpx.AsyncClient(transport=AsyncTransport(),timeout=kwargs.get('timeout',90),follow_redirects=False))
@contextlib.contextmanager
def instrumentation():
 with patch('backend.planning.provider.OpenAI',sync_factory),patch('backend.agent.runtime.AsyncOpenAI',async_factory):yield

def settings(name):
 if not name or len(name)>64 or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-' for c in name):raise ValueError('Use a bounded scenario name')
 from backend.config import Settings
 return Settings(db_path=ROOT/name/'synthetic.sqlite',api_key=SECRET,model='deepseek-flash',synthetic=True,synthetic_date='2026-11-10',planning_enabled=True,planning_rolling_enabled=True,agent_product_enabled=True,planning_demo=False,llm_timeout=90,agent_timeout=180,tool_timeout=15,rag_timeout=45,context_budget=32000,context_tool_budget=12000)
