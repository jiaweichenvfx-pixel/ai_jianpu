"""One optional LAN listener. The desktop server stays on loopback."""
import asyncio
from contextlib import nullcontext
import ipaddress
import re
import secrets
import socket
import subprocess
import time
from urllib.parse import parse_qs

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
import segno
import uvicorn

PORT = 18686
NETWORKS = tuple(map(ipaddress.ip_network, ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')))
READ = re.compile(
    r'/(?:|(?:app|imports|recorder|notation|landscape|studio)\.mjs|style\.css|(?:icons|logo)\.svg|'
    r'api/(?:health|search|progress/[a-f0-9]{32}|tracks(?:/(?:demo|[a-f0-9]{32})(?:/(?:playback/)?(?:audio|vocals))?)?))')
SUBMIT = re.compile(r'/api/(?:online|video|import|downie/[a-f0-9]{32}/stop)')

def local_addresses():
    """Enumerate only physical LAN interfaces on the Mac, without external requests."""
    try:
        data=subprocess.check_output(['/sbin/ifconfig'],text=True,timeout=3)
    except (OSError,subprocess.SubprocessError):
        return []
    result=[]
    for block in re.split(r'\n(?=\S)',data):
        if not re.match(r'en\d+:',block) or 'status: active' not in block:
            continue
        for addr in re.findall(r'\binet (\d+(?:\.\d+){3})\b',block):
            if any(ipaddress.ip_address(addr) in network for network in NETWORKS):
                result.append(addr)
    return list(dict.fromkeys(result))

def denied():
    return JSONResponse({'detail':'请在 Mac 的「手机连接」中重新配对。'},status_code=403)

class Session:
    def __init__(self, owner, host):
        self.owner=owner
        self.url=f'http://{host}:{PORT}'
        self.expires=time.monotonic()+300
        self.pin=f'{secrets.randbelow(1000000):06d}'
        self.attempts=0
        self.token=None
        self.address=None
        self.cookie='shipu_'+secrets.token_hex(6)
        self.qr=segno.make(self.url+'/',micro=False).svg_data_uri(scale=7)

    @property
    def active(self):
        return time.monotonic()<self.expires

    def revoke(self):
        self.expires=0
        self.pin=self.token=None

    async def pair(self, request):
        size=request.headers.get('content-length','')
        if (self.token or not size.isdigit() or len(size)>3 or int(size)>100 or
            request.headers.get('content-type','').split(';')[0]!='application/x-www-form-urlencoded'):
            return denied()
        data=await request.body()
        code=parse_qs(data.decode('ascii',errors='ignore')).get('pin',[''])[0]
        # Recheck after awaiting input: two clients must never reuse a PIN.
        if not self.active or self.token:
            return denied()
        if not code.isascii() or not secrets.compare_digest(self.pin,code):
            self.attempts+=1
            if self.attempts>=5:
                self.revoke()
                return denied()
            return JSONResponse({'detail':'配对码不正确，请查看电脑上的六位数字。'},status_code=401)
        self.address=request.client.host
        self.token=secrets.token_urlsafe(32)
        self.pin=None
        self.expires=time.monotonic()+8*3600
        response=JSONResponse({'paired':True})
        response.set_cookie(self.cookie,self.token,httponly=True,samesite='strict',max_age=8*3600)
        return response

    async def dispatch(self, request):
        if not self.active or 'http://'+request.headers.get('host','')!=self.url:
            return denied()
        origin=request.headers.get('origin')
        if (origin or request.method!='GET') and origin!=self.url:
            return denied()
        if request.method=='POST' and request.url.path=='/pair':
            return await self.pair(request)
        path=request.url.path
        apk=self.owner.base/'output/拾谱-Android.apk'
        if request.method=='GET' and path=='/shipu.apk':
            if not apk.is_file():
                return JSONResponse({'detail':'请先在 Mac 上构建安装包。'},status_code=404)
            return FileResponse(apk,media_type='application/vnd.android.package-archive',filename='Shipu.apk')
        valid=(self.token and self.address==request.client.host and
               secrets.compare_digest(request.cookies.get(self.cookie,'').encode(),self.token.encode()))
        if request.method=='GET' and path=='/':
            native='ShipuAndroid/' in request.headers.get('user-agent','')
            if not valid:
                link='<p><a href="/shipu.apk" download>下载拾谱安卓安装包</a></p>' if apk.is_file() and not native else ''
                return HTMLResponse((self.owner.base/'phone.html').read_text().replace('<!-- installer -->',link))
            flags='data-phone data-android' if native else 'data-phone'
            page=(self.owner.base/'static/index.html').read_text().replace('<html lang="zh-CN">',f'<html lang="zh-CN" {flags}>')
            return HTMLResponse(page)
        if valid and ((request.method=='GET' and READ.fullmatch(path)) or
                      (request.method=='POST' and SUBMIT.fullmatch(path))):
            return None
        return denied()

    async def __call__(self,scope,receive,send):
        # The listener has no second lifespan or WebSocket endpoint.
        if scope['type']=='lifespan':
            while True:
                message=await receive()
                await send({'type':message['type']+'.complete'})
                if message['type']=='lifespan.shutdown':
                    return
        if scope['type']!='http':
            await send({'type':'websocket.close'})
            return
        request=Request(scope,receive)
        response=await self.dispatch(request)
        if response is None:
            await self.owner.app(dict(scope,shipu_phone=self.owner),receive,send)
        else:
            response.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Frame-Options':'DENY'})
            await response(scope,receive,send)

class Listener(uvicorn.Server):
    # The parent uvicorn instance owns process signals.
    def capture_signals(self):
        return nullcontext()

class Companion:
    def __init__(self,app,base):
        self.app=app
        self.base=base
        self.session=None
        self.server=None
        self.task=None
        self.expiry=None
        self.lock=asyncio.Lock()

    def new_session(self,host):
        return Session(self,host)

    def status(self):
        s=self.session
        if not s or not s.active or self.task.done():
            return dict(active=False,hosts=local_addresses())
        return dict(active=True,url=s.url,paired=bool(s.token),pin=s.pin,qr=None if s.token else s.qr,
                    seconds=max(0,int(s.expires-time.monotonic())))

    async def _expire(self,session):
        while session.active:
            await asyncio.sleep(min(5,session.expires-time.monotonic()))
        if self.session is session:
            self.server.should_exit=True

    async def stop(self):
        if self.session:
            self.session.revoke()
            self.expiry.cancel()
            self.server.should_exit=True
            await self.task
            self.session=None

    async def configure(self,host):
        async with self.lock:
            if host and host not in local_addresses():
                raise HTTPException(400,'请在 Mac 上连接 Wi-Fi，再选择本机的局域网地址。')
            await self.stop()
            if host:
                sock=socket.socket()
                try:
                    sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                    sock.bind((host,PORT))
                    sock.listen(16)
                    sock.setblocking(False)
                except OSError as err:
                    sock.close()
                    raise HTTPException(409,'手机端口不可用，请检查网络或其他拾谱窗口。') from err
                self.session=self.new_session(host)
                config=uvicorn.Config(self.session,lifespan='off',proxy_headers=False,ws='none',access_log=False,
                                      log_config=None,timeout_graceful_shutdown=2,limit_concurrency=24)
                self.server=Listener(config)
                self.task=asyncio.create_task(self.server.serve(sockets=[sock]))
                self.expiry=asyncio.create_task(self._expire(self.session))
            return self.status()
