"""Bounded, versioned public-data caches; never cache profiles, Memory or health."""
import asyncio,time,hashlib,json,re,threading,copy
from collections import OrderedDict
from backend.observability.performance import observe

def cacheable_query(query):
 return not re.search(r'\b\d{11,18}\b|[\w.+-]+@[\w.-]+\.|sk-[A-Za-z0-9]{10,}|我的|本人|姓名|身份证|病历|\bmy\b|\d+\s*(?:步|公斤|kg|kcal)',query,re.I)

class AsyncPublicCache:
 def __init__(self,ttl=60,capacity=128,inflight_limit=8):self.ttl,self.capacity,self.limit=ttl,capacity,inflight_limit;self.values=OrderedDict();self.inflight={}
 async def get(self,key,fetch,timeout):
  now=time.monotonic();value=self.values.get(key)
  if value and value[0]>now:self.values.move_to_end(key);observe('cache.hit',0,detail='hit');return copy.deepcopy(value[1])
  if value:self.values.pop(key,None)
  if key in self.inflight:
   started=time.perf_counter()
   try:result=await asyncio.wait_for(asyncio.shield(self.inflight[key]),timeout)
   except asyncio.TimeoutError:return dict(status='unavailable',evidence=[],error={'code':'TOOL_TIMEOUT','message':'公共检索等待超时，请重试。'})
   observe('cache.wait',time.perf_counter()-started,detail='coalesced');return copy.deepcopy(result)
  if len(self.inflight)>=self.limit:return dict(status='unavailable',evidence=[],error={'code':'KNOWLEDGE_BUSY','message':'检索并发预算已满，请稍后重试。'})
  observe('cache.miss',0,detail='miss');future=asyncio.get_running_loop().create_future();self.inflight[key]=future
  result=dict(status='unavailable',evidence=[],error={'code':'KNOWLEDGE_UNAVAILABLE','message':'公共检索已中断，请重试。'})
  try:
   result=await fetch()
   if result.get('status')=='ok':
    self.values[key]=(time.monotonic()+self.ttl,copy.deepcopy(result))
    while len(self.values)>self.capacity:self.values.popitem(last=False)
   return copy.deepcopy(result)
  finally:
   if not future.done():future.set_result(result)
   self.inflight.pop(key,None)

class PublicMetadataCache:
 def __init__(self,ttl=120,capacity=128):self.ttl,self.capacity=ttl,capacity;self.lock=threading.Condition();self.values=OrderedDict();self.busy=set()
 def get(self,key,fetch):
  with self.lock:
   deadline=time.monotonic()+30
   while key in self.busy:
    remaining=deadline-time.monotonic()
    if remaining<=0:break
    self.lock.wait(remaining)
   old=self.values.get(key)
   if old and old[0]>time.monotonic():self.values.move_to_end(key);observe('cache.hit',0,detail='hit');return copy.deepcopy(old[1])
   if key in self.busy or len(self.busy)>=8:
    from backend.errors import AppError
    raise AppError(503,'PUBLIC_RESEARCH_BUSY','公共文献检索繁忙，请稍后沿用任务编号重试。')
   self.busy.add(key)
  try:
   observe('cache.miss',0,detail='miss');value=fetch()
   with self.lock:
    self.values[key]=(time.monotonic()+self.ttl,copy.deepcopy(value))
    while len(self.values)>self.capacity:self.values.popitem(last=False)
   return copy.deepcopy(value)
  finally:
   with self.lock:self.busy.discard(key);self.lock.notify_all()
