"""Acceptance-only DeepSeek transport ledger, including SSE and cross-process budget.
Only synthetic prompts may use this helper. API credentials never enter the ledger.
"""
import os,json,time,fcntl,contextlib,contextvars
from pathlib import Path
from datetime import datetime,timezone
from unittest.mock import patch
import httpx
from openai import OpenAI,AsyncOpenAI
from backend.observability.pricing import estimate_cost,SOURCE
CASE=contextvars.ContextVar('live_case',default='preflight')

class Ledger:
 def __init__(self,root,secret):
  self.root=Path(root).resolve();self.secret=secret
  if self.root.parent!=Path('/tmp') or not self.root.name.startswith('lucky24-live-'):raise ValueError('Dedicated synthetic live root required')
  self.root.mkdir(exist_ok=True)
 def save(self,path,data):
  value=json.dumps(data,ensure_ascii=False,indent=2,default=str)
  if self.secret:value=value.replace(self.secret,'[REDACTED]')
  target=self.root/path;target.parent.mkdir(exist_ok=True,parents=True);target.write_text(value);target.chmod(0o600)
 @contextlib.contextmanager
 def locked(self):
  with (self.root/'budget.lock').open('a') as f:
   fcntl.flock(f,fcntl.LOCK_EX)
   p=self.root/'usage.json';d=json.loads(p.read_text()) if p.exists() else dict(budget_cny=15,request_limit=120,concurrency=3,price_source=SOURCE,price_checked='2026-11-13',stop=None,requests=[])
   try:yield d
   finally:self.save(Path('usage.json'),d)
 def begin(self,request):
  if request.method!='POST' or request.url.host!='api.deepseek.com' or request.url.path!='/chat/completions':raise RuntimeError('Unbudgeted request prohibited')
  body=json.loads(request.content)
  if body['model']!='deepseek-flash' or body['max_tokens']>4096:raise RuntimeError('Unbudgeted model or output bound')
  bound=(len(request.content)*2+body['max_tokens']*8)/1e6
  with self.locked() as d:
   active=sum(r['status']=='reserved' for r in d['requests']);spent=sum(r.get('cost_cny_upper',r.get('reserved_cost',0)) for r in d['requests'])
   if d['stop'] or len(d['requests'])>=d['request_limit'] or spent+bound>d['budget_cny']:raise RuntimeError('LIVE_BUDGET_STOP')
   if active>=d['concurrency']:raise RuntimeError('LIVE_CONCURRENCY_STOP')
   seq=len(d['requests'])+1;d['requests'].append(dict(sequence=seq,case=CASE.get(),status='reserved',started_at=datetime.now(timezone.utc).isoformat(),reserved_cost=bound,model=body['model'],max_tokens=body['max_tokens'],stream=body.get('stream',False),sdk_retries=0,http_attempts=1,active_at_start=active+1))
  self.save(Path(f'requests/{seq:03}-request.json'),body)
  return dict(sequence=seq,started=time.perf_counter(),total_timeout=(request.extensions.get('timeout') or {}).get('read') or 90,first=None,headers=None,buffer=bytearray(),done=False)
 def add(self,ctx,chunk):
  ctx['buffer'].extend(chunk)
  if len(ctx['buffer'])>2_000_000:raise RuntimeError('Live capture bound exceeded')
  if ctx['first'] is None:
   for line in bytes(ctx['buffer']).splitlines():
    if line.startswith(b'data: '):
     try:
      obj=json.loads(line[6:]);delta=(obj.get('choices') or [{}])[0].get('delta',{})
      if delta.get('content') or delta.get('tool_calls'):ctx['first']=time.perf_counter()-ctx['started'];break
     except (ValueError,TypeError):pass
 def finish(self,ctx,response=None,error=None):
  if ctx['done']:return
  ctx['done']=True;raw=bytes(ctx['buffer']);chunks=[];data={};usage=None
  try:
   if raw.lstrip().startswith(b'{'):data=json.loads(raw);usage=data.get('usage')
   else:
    for line in raw.splitlines():
     if not line.startswith(b'data: ') or line[6:]==b'[DONE]':continue
     item=json.loads(line[6:]);chunks.append(item)
     if item.get('usage'):usage=item['usage']
    if chunks:
     data={'model':chunks[-1].get('model'),'id':chunks[-1].get('id'),'usage':usage,'chunks':chunks}
  except (ValueError,TypeError):pass
  with self.locked() as d:
   row=d['requests'][ctx['sequence']-1];row.update(latency_ms=round((time.perf_counter()-ctx['started'])*1000,2),first_content_ms=round(ctx['first']*1000,2) if ctx['first'] is not None else None,headers_ms=ctx['headers'],usage=usage,response_model=data.get('model'),http_status=response.status_code if response is not None else None)
   row['request_id']=(response.headers.get('x-ds-request-id') or response.headers.get('x-request-id') or data.get('id')) if response is not None else data.get('id')
   good=error is None and response is not None and response.is_success and usage and all(type(usage.get(k)) is int for k in ('prompt_tokens','completion_tokens')) and data.get('model')=='deepseek-flash'
   row['status']='received' if good else 'error'
   if not good:
    row['error_type']=type(error).__name__ if error else 'INVALID_OR_UNKNOWN_USAGE';d['stop']='AUTHENTICATION' if response is not None and response.status_code in (401,403) else 'UNKNOWN_USAGE'
   else:
    row['cost_cny_estimate']=estimate_cost(usage,datetime.fromisoformat(row['started_at']));row['cost_cny_upper']=(usage['prompt_tokens']*2+usage['completion_tokens']*8)/1e6
   self.save(Path(f'requests/{ctx["sequence"]:03}-response.json'),data)
 def sync_transport(self):return CaptureTransport(self)
 def async_transport(self):return CaptureAsyncTransport(self)
 @contextlib.contextmanager
 def instrumentation(self):
  def sync(**kw):
   assert kw['max_retries']==0 and kw['base_url']=='https://api.deepseek.com'
   return OpenAI(**kw,http_client=httpx.Client(transport=self.sync_transport(),timeout=kw.get('timeout',90),follow_redirects=False))
  def asynchronous(**kw):
   assert kw['max_retries']==0 and kw['base_url']=='https://api.deepseek.com'
   return AsyncOpenAI(**kw,http_client=httpx.AsyncClient(transport=self.async_transport(),timeout=kw.get('timeout',90),follow_redirects=False))
  with patch('backend.planning.provider.OpenAI',sync),patch('backend.agent.runtime.AsyncOpenAI',asynchronous):yield

class CaptureStream(httpx.SyncByteStream):
 def __init__(self,stream,ledger,ctx,response):
  from backend.agent.streaming import DeadlineBody
  self.stream,self.ledger,self.ctx,self.response=stream,ledger,ctx,response
  self.decoded=httpx.Response(response.status_code,headers=dict(response.headers),stream=DeadlineBody(stream,ctx['started']+ctx['total_timeout']))
 def __iter__(self):
  try:
   for b in self.decoded.iter_bytes():self.ledger.add(self.ctx,b);yield b
   self.ledger.finish(self.ctx,self.response)
  except BaseException as e:self.ledger.finish(self.ctx,self.response,e);raise
 def close(self):
  self.decoded.close()
  if not self.ctx['done']:self.ledger.finish(self.ctx,self.response,None if b'[DONE]' in self.ctx['buffer'] else RuntimeError('Incomplete stream'))
class CaptureAsyncStream(httpx.AsyncByteStream):
 def __init__(self,stream,ledger,ctx,response):self.stream,self.ledger,self.ctx,self.response=stream,ledger,ctx,response;self.decoded=httpx.Response(response.status_code,headers=dict(response.headers),stream=stream)
 async def __aiter__(self):
  try:
   async for b in self.decoded.aiter_bytes():self.ledger.add(self.ctx,b);yield b
   self.ledger.finish(self.ctx,self.response)
  except BaseException as e:self.ledger.finish(self.ctx,self.response,e);raise
 async def aclose(self):
  await self.decoded.aclose()
  if not self.ctx['done']:self.ledger.finish(self.ctx,self.response,None if b'[DONE]' in self.ctx['buffer'] else RuntimeError('Incomplete stream'))
class CaptureTransport(httpx.BaseTransport):
 def __init__(self,ledger):self.inner=httpx.HTTPTransport(retries=0);self.ledger=ledger
 def handle_request(self,request):
  ctx=self.ledger.begin(request)
  try:
   r=self.inner.handle_request(request);ctx['headers']=round((time.perf_counter()-ctx['started'])*1000,2);r.stream=CaptureStream(r.stream,self.ledger,ctx,r);r.headers.pop('content-encoding',None);r.headers.pop('content-length',None);return r
  except BaseException as e:self.ledger.finish(ctx,error=e);raise
 def close(self):self.inner.close()
class CaptureAsyncTransport(httpx.AsyncBaseTransport):
 def __init__(self,ledger):self.inner=httpx.AsyncHTTPTransport(retries=0);self.ledger=ledger
 async def handle_async_request(self,request):
  ctx=self.ledger.begin(request)
  try:
   r=await self.inner.handle_async_request(request);ctx['headers']=round((time.perf_counter()-ctx['started'])*1000,2);r.stream=CaptureAsyncStream(r.stream,self.ledger,ctx,r);r.headers.pop('content-encoding',None);r.headers.pop('content-length',None);return r
  except BaseException as e:self.ledger.finish(ctx,error=e);raise
 async def aclose(self):await self.inner.aclose()
