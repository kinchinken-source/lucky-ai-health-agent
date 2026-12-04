"""Collect bounded SDK streams to the existing message contract; measure actual TTFT."""
import time,asyncio,httpx
from backend.errors import AppError
from backend.observability.performance import observe

class Accumulator:
 def __init__(self,started):self.started=started;self.first=False;self.text=[];self.calls={};self.usage=None;self.model=None;self.finish=None;self.size=0
 def add(self,chunk):
  self.model=chunk.model or self.model
  if chunk.usage:self.usage=chunk.usage.model_dump()
  for choice in chunk.choices:
   delta=choice.delta
   if delta.content or delta.tool_calls:
    if not self.first:observe('llm.first_content',time.perf_counter()-self.started,detail='deepseek');self.first=True
   if delta.content:self.text.append(delta.content);self.size+=len(delta.content.encode())
   for part in delta.tool_calls or []:
    call=self.calls.setdefault(part.index,{'id':'','type':'function','function':{'name':'','arguments':''}})
    if part.id:call['id']+=part.id
    if part.function:
     if part.function.name:call['function']['name']+=part.function.name
     if part.function.arguments:call['function']['arguments']+=part.function.arguments;self.size+=len(part.function.arguments.encode())
   if choice.finish_reason:self.finish=choice.finish_reason
  if self.size>131072:raise AppError(502,'MODEL_OUTPUT_INCOMPLETE','流式模型输出超过边界，已停止。')
 def result(self):
  observe('llm.complete',time.perf_counter()-self.started,detail='deepseek')
  usage=self.usage or {};usage.update(response_model=self.model,finish_reason=self.finish)
  message={'role':'assistant','content':''.join(self.text) or None}
  if self.calls:message['tool_calls']=[self.calls[i] for i in sorted(self.calls)]
  return message,usage

async def collect_async(stream,started,total_timeout=None):
 a=Accumulator(started)
 try:
  async with asyncio.timeout(max(.001,started+total_timeout-time.perf_counter()) if total_timeout else None):
   async for chunk in stream:a.add(chunk)
 finally:await stream.close()
 return a.result()

class DeadlineBody(httpx.SyncByteStream):
 def __init__(self,inner,deadline):self.inner,self.deadline=inner,deadline
 def __iter__(self):
  if time.perf_counter()>=self.deadline:raise TimeoutError()
  for data in self.inner:
   # Raw body includes SSE comments that the SDK otherwise filters out.
   if time.perf_counter()>=self.deadline:raise TimeoutError()
   yield data
 def close(self):self.inner.close()

def collect_sync(stream,started,total_timeout=None):
 a=Accumulator(started);deadline=started+total_timeout if total_timeout else None
 response=getattr(stream,'response',None)
 if deadline and isinstance(response,httpx.Response):response.stream=DeadlineBody(response.stream,deadline)
 try:
  if deadline and time.perf_counter()>=deadline:raise TimeoutError()
  for chunk in stream:
   if deadline and time.perf_counter()>=deadline:raise TimeoutError()
   a.add(chunk)
 finally:stream.close()
 return a.result()
