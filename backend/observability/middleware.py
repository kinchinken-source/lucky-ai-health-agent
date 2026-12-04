"""Pure ASGI wrapper covers validation errors, execution, save, send and cancellation."""
import asyncio
from starlette.responses import JSONResponse
from backend.observability.trace import CURRENT, RunTrace

class ChatTraceMiddleware:
    def __init__(self,app,sink,synthetic=False):
        self.app,self.sink,self.synthetic=app,sink,synthetic

    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or scope['path']!='/api/chat' or scope['method']!='POST':
            return await self.app(scope,receive,send)
        trace=RunTrace(self.sink,self.synthetic);token=CURRENT.set(trace)
        scope.setdefault('state',{})['run_id']=trace.run_id
        status=500;failure=None;response_started=False;body_read=asyncio.Event()
        async def recv():
            message=await receive()
            if message['type']=='http.request' and not message.get('more_body',False):body_read.set()
            return message
        async def wrapped_send(message):
            nonlocal status,response_started
            if message['type']=='http.response.start':
                status=message['status'];response_started=True
                message={**message,'headers':list(message.get('headers',[]))+[
                    (b'x-lucky-run-id',trace.run_id.encode()),
                    (b'x-lucky-trace-status',b'ok' if trace.sink_ok else b'unavailable')]}
            await send(message)
        async def disconnected():
            await body_read.wait()
            while True:
                if (await receive())['type']=='http.disconnect':return
        task=asyncio.create_task(self.app(scope,recv,wrapped_send))
        watcher=asyncio.create_task(disconnected())
        try:
            done,_=await asyncio.wait((task,watcher),return_when=asyncio.FIRST_COMPLETED)
            if task in done:await task
            else:
                task.cancel()
                await task
        except asyncio.CancelledError as exc:
            failure=exc
            raise
        except Exception as exc:
            failure=exc
            if response_started:raise
            trace.fail('INTERNAL_ERROR')
            response=JSONResponse(status_code=500,content={'error':{'code':'INTERNAL_ERROR','message':'服务遇到异常，请稍后重试。'}})
            await response(scope,recv,wrapped_send)
        except BaseException as exc:
            failure=exc
            raise
        finally:
            watcher.cancel()
            if not task.done():task.cancel()
            await asyncio.gather(task,watcher,return_exceptions=True)
            trace.finish(status,failure)
            CURRENT.reset(token)
