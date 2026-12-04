"""Protect the entire existing app, documentation, metrics and built frontend."""
import asyncio,json,ipaddress
from urllib.parse import urlsplit
from starlette.requests import Request
from starlette.responses import JSONResponse,RedirectResponse,HTMLResponse,FileResponse,Response
from backend.release.auth import AccessError,AccessStore
from backend.release.config import VERSION

HEADERS={'Cache-Control':'no-store','Pragma':'no-cache','X-Content-Type-Options':'nosniff',
 'X-Frame-Options':'DENY','Referrer-Policy':'no-referrer',
 'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}
PUBLIC={'/access/login','/access/setup','/access/client.js','/access/style.css','/access/ready'}

class ProtectedApp:
    def __init__(self,core,cfg):
        self.core,self.cfg=core,cfg;self.access=AccessStore(cfg.access)
        self.auth_slots=asyncio.Semaphore(2)
        self.state=core.state;self.router=core.router
    async def __call__(self,scope,receive,send):
        if scope['type']=='lifespan':return await self.core(scope,receive,send)
        if scope['type']=='websocket':return await send({'type':'websocket.close','code':1008})
        if scope['type']!='http':return
        async def secured(message):
            if message['type']=='http.response.start':
                existing={k.lower() for k,v in message.get('headers',[])}
                message['headers']=[*message.get('headers',[]),*((k.encode(),v.encode()) for k,v in HEADERS.items() if k.lower().encode() not in existing)]
            await send(message)
        req=Request(scope,receive);path=req.url.path;method=req.method
        try:
            host=urlsplit('http://'+req.headers.get('host','')).hostname
            if host not in (('localhost','127.0.0.1','testserver') if self.cfg.synthetic else ('localhost','127.0.0.1')):raise AccessError('HOST_REJECTED','不支持此访问地址。',400)
            origin=req.headers.get('origin')
            if origin and origin not in self.cfg.origins:raise AccessError('ORIGIN_REJECTED','请从同一个 Lucky 地址操作。')
            if method not in ('GET','HEAD','OPTIONS') and origin not in self.cfg.origins:
                raise AccessError('ORIGIN_REQUIRED','写入操作需来自同源受保护页面。')
            if path not in PUBLIC:
                session=await asyncio.to_thread(self.access.session,req.cookies.get(self.cfg.cookie))
                if not session:
                    if path.startswith(('/api/','/access/')):raise AccessError('AUTH_REQUIRED','会话已结束，请重新登录。',401)
                    return await RedirectResponse('/access/login',status_code=303)(scope,receive,secured)
                scope['lucky.owner']='owner'
            body=b''
            if method not in ('GET','HEAD','OPTIONS'):
                # Bound before JSON parsing, including chunked requests.
                async for chunk in req.stream():
                    body+=chunk
                    if len(body)>2*1024*1024:raise AccessError('REQUEST_TOO_LARGE','请求过大，请缩小内容。',413)
                sent=False;original_receive=receive
                async def replay():
                    nonlocal sent
                    if not sent:sent=True;return {'type':'http.request','body':body,'more_body':False}
                    return await original_receive()
                receive=replay
            if path.startswith('/access/'):
                if method=='POST' and path in ('/access/login','/access/setup','/access/password'):
                    if self.auth_slots.locked():raise AccessError('LOGIN_BUSY','登录正在处理，请稍后重试。',429)
                    async with self.auth_slots:response=await self.access_route(req,path,method,body)
                else:response=await self.access_route(req,path,method,body)
                return await response(scope,receive,secured)
            if (self.cfg.root/'maintenance').exists():
                return await JSONResponse({'error':{'code':'MAINTENANCE','message':'正在维护或备份，请稍后沿用原任务重试。'}},status_code=503,headers={'Retry-After':'5'})(scope,receive,secured)
            return await self.core(scope,receive,secured)
        except AccessError as exc:
            return await JSONResponse({'error':{'code':exc.code,'message':exc.message}},status_code=exc.status,headers={'Retry-After':'300'} if exc.status==429 else {})(scope,receive,secured)
    async def access_route(self,req,path,method,body):
        from backend.release.pages import page
        if path=='/access/ready' and method=='GET':return JSONResponse({'status':'ready','protected':True,'version':VERSION,'instance_id':self.cfg.instance_id})
        if path in ('/access/client.js','/access/style.css') and method=='GET':
            from pathlib import Path
            return FileResponse(Path(__file__).parent/'assets'/path.split('/')[-1],media_type='text/javascript' if path.endswith('.js') else 'text/css')
        if method=='GET' and path in ('/access/login','/access/setup','/access/account','/access/review'):
            return HTMLResponse(page(path,self.cfg,self.access.configured()))
        if path=='/access/session' and method=='GET':
            return JSONResponse(dict(owner='owner',version=VERSION,identity_scope='one_owner_one_database',synthetic=self.cfg.synthetic,
                privacy_scope='当前记录可在原页面修改/撤回；历史计划、对话和备份可能保留副本。完整擦除需停机并使用受保护的运维命令。'))
        if method!='POST':raise AccessError('NOT_FOUND','地址或方法不可用。',404)
        try:
            data=json.loads(body)
            if not isinstance(data,dict):raise ValueError()
        except (ValueError,UnicodeError):raise AccessError('INVALID_INPUT','请输入有效信息。',422)
        if path=='/access/logout':
            await asyncio.to_thread(self.access.logout,req.cookies.get(self.cfg.cookie));r=JSONResponse({'ok':True});r.delete_cookie(self.cfg.cookie,path='/');return r
        if path=='/access/setup':token=await asyncio.to_thread(self.access.setup,data.get('token',''),data.get('password'))
        elif path=='/access/login':token=await asyncio.to_thread(self.access.login,data.get('password'))
        elif path=='/access/password':token=await asyncio.to_thread(self.access.change_password,data.get('old_password'),data.get('password'))
        else:raise AccessError('NOT_FOUND','地址或方法不可用。',404)
        r=JSONResponse({'ok':True});r.set_cookie(self.cfg.cookie,token,max_age=self.access.absolute_seconds,httponly=True,samesite='strict',secure=False,path='/')
        return r
