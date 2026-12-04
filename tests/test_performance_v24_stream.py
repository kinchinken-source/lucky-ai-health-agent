import time,json,asyncio
from types import SimpleNamespace as NS
from pathlib import Path
import pytest,httpx
from backend.agent.streaming import Accumulator
from performance.live_support import Ledger

def chunk(text=None,calls=None,finish=None,usage=None):
 return NS(model='deepseek-flash',usage=NS(model_dump=lambda:usage) if usage else None,choices=[NS(delta=NS(content=text,tool_calls=calls),finish_reason=finish)])

def test_stream_reassembles_tools_and_usage_without_reasoning_text():
 a=Accumulator(time.perf_counter());a.add(chunk(calls=[NS(index=0,id='tool1',function=NS(name='get_today_health',arguments='{'))]));a.add(chunk(calls=[NS(index=0,id=None,function=NS(name=None,arguments='}'))],finish='tool_calls',usage={'prompt_tokens':4,'completion_tokens':2}));m,u=a.result()
 assert m['tool_calls'][0]['function']['arguments']=='{}' and u['finish_reason']=='tool_calls' and u['prompt_tokens']==4

def test_live_stream_ledger_keeps_usage_and_blocks_unknown(tmp_path):
 # Override root only in this unit test; no network transport is opened.
 ledger=object.__new__(Ledger);ledger.root=tmp_path;ledger.secret='synthetic-secret'
 request=httpx.Request('POST','https://api.deepseek.com/chat/completions',json={'model':'deepseek-flash','max_tokens':1600,'messages':[],'stream':True})
 ctx=ledger.begin(request);obj={'id':'synthetic-id','model':'deepseek-flash','usage':{'prompt_tokens':100,'completion_tokens':10},'choices':[]};ledger.add(ctx,b'data: '+json.dumps(obj).encode()+b'\n\ndata: [DONE]\n\n');ledger.finish(ctx,httpx.Response(200))
 d=json.loads((tmp_path/'usage.json').read_text());assert d['stop'] is None and d['requests'][0]['cost_cny_estimate']>0
 ctx=ledger.begin(request);ledger.finish(ctx,error=TimeoutError());d=json.loads((tmp_path/'usage.json').read_text());assert d['stop']=='UNKNOWN_USAGE'
 with pytest.raises(RuntimeError):ledger.begin(request)

@pytest.mark.parametrize('encoding',['identity','gzip','zstd'])
def test_instrumented_real_sdk_stream_transport_offline(tmp_path,encoding):
 from performance.live_support import CaptureAsyncTransport
 from openai import AsyncOpenAI
 class Stream(httpx.AsyncByteStream):
  async def __aiter__(self):
   for obj in [dict(id='fake',object='chat.completion.chunk',created=0,model='deepseek-flash',choices=[dict(index=0,delta={'role':'assistant','content':'synthetic'},finish_reason=None)]),dict(id='fake',object='chat.completion.chunk',created=0,model='deepseek-flash',choices=[dict(index=0,delta={},finish_reason='stop')],usage={'prompt_tokens':20,'completion_tokens':5,'total_tokens':25})]:yield b'data: '+json.dumps(obj).encode()+b'\n\n'
   yield b'data: [DONE]\n\n'
 class Inner(httpx.AsyncBaseTransport):
  async def handle_async_request(self,request):
   raw=b''.join([b async for b in Stream()])
   if encoding=='gzip':raw=__import__('gzip').compress(raw)
   if encoding=='zstd':raw=__import__('zstandard').ZstdCompressor().compress(raw)
   class Encoded(httpx.AsyncByteStream):
    async def __aiter__(self):yield raw
   return httpx.Response(200,headers={'content-type':'text/event-stream','content-encoding':encoding},stream=Encoded())
 async def case():
  ledger=object.__new__(Ledger);ledger.root=tmp_path;ledger.secret='not-a-key'
  class SafeTransport(CaptureAsyncTransport,httpx.MockTransport):pass
  t=SafeTransport(ledger);t.inner=Inner()
  async with AsyncOpenAI(api_key='synthetic',base_url='https://api.deepseek.com',max_retries=0,http_client=httpx.AsyncClient(transport=t)) as sdk:
   stream=await sdk.chat.completions.create(model='deepseek-flash',messages=[{'role':'user','content':'synthetic'}],max_tokens=1600,stream=True,stream_options={'include_usage':True})
   from backend.agent.streaming import collect_async
   m,u=await collect_async(stream,time.perf_counter());assert m['content']=='synthetic' and u['completion_tokens']==5
  assert json.loads((tmp_path/'usage.json').read_text())['stop'] is None
 asyncio.run(case())

def test_heartbeat_stream_cannot_extend_total_deadline():
 from backend.agent.streaming import collect_async,collect_sync
 class AsyncHeartbeat:
  closed=False
  async def __aiter__(self):
   for _ in range(100):await asyncio.sleep(.005);yield chunk()
  async def close(self):self.closed=True
 class SyncHeartbeat:
  closed=False
  def __iter__(self):
   for _ in range(100):time.sleep(.005);yield chunk()
  def close(self):self.closed=True
 async def case():
  s=AsyncHeartbeat();start=time.perf_counter()
  with pytest.raises(TimeoutError):await collect_async(s,start,.02)
  assert s.closed and time.perf_counter()-start<.2
 asyncio.run(case());s=SyncHeartbeat();start=time.perf_counter()
 with pytest.raises(TimeoutError):collect_sync(s,start,.02)
 assert s.closed and time.perf_counter()-start<.2

def test_sync_sdk_comment_keepalive_is_bounded_before_sdk_filters_it():
 from openai import OpenAI
 from backend.agent.streaming import collect_sync
 class Comments(httpx.SyncByteStream):
  closed=False
  def __iter__(self):
   for _ in range(100):time.sleep(.005);yield b': keep-alive\n\n'
  def close(self):self.closed=True
 comments=Comments()
 def handler(request):return httpx.Response(200,headers={'content-type':'text/event-stream'},stream=comments)
 with OpenAI(api_key='synthetic',base_url='https://api.deepseek.com',max_retries=0,http_client=httpx.Client(transport=httpx.MockTransport(handler))) as client:
  started=time.perf_counter();stream=client.chat.completions.create(model='deepseek-flash',messages=[{'role':'user','content':'synthetic'}],max_tokens=20,stream=True)
  with pytest.raises(TimeoutError):collect_sync(stream,started,.025)
  assert comments.closed and time.perf_counter()-started<.2
