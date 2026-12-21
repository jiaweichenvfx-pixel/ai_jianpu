"""Paired, encrypted device-to-device RPC. No HTTP proxy to the Mac application."""
import asyncio
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import struct
import tempfile
import time
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException, UploadFile
import iroh
import segno

ALPN = b'shipu/1'
# iroh's public evaluation relay. Devices share the same home relay, not a DNS
# record containing the Mac's addresses. No third-party account is required.
RELAY = 'aps1-1.relay.n0.iroh.link'
MAX_UPLOAD = 120 * 1024**2
HEADER = struct.Struct('>I')
TRACK = re.compile(r'/api/tracks/(demo|[a-f0-9]{32})(?:/(audio|vocals))?')


class SystemRelay:
    """Use macOS DNS and TLS for the two fixed relay endpoints.

    The iroh resolver may be unavailable on split DNS networks. This adapter
    only changes the outer WebSocket transport. Peer TLS terminates in iroh.
    """
    def __init__(self):
        self.connections=set()
        self.context=ssl.create_default_context()
        self.server=None
        self.online=False

    async def start(self):
        self.server=await asyncio.start_server(self.handle,'127.0.0.1',0,limit=8192)
        return 'http://127.0.0.1:%d/' % self.server.sockets[0].getsockname()[1]

    async def stop(self):
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        for task in list(self.connections):
            task.cancel()
        await asyncio.gather(*list(self.connections),return_exceptions=True)

    async def handle(self,reader,writer):
        async def pump(src,dst):
            try:
                while chunk:=await src.read(65536):
                    dst.write(chunk)
                    await dst.drain()
            finally:
                dst.close()
        task=asyncio.current_task()
        self.connections.add(task)
        target=None
        connected=False
        try:
            async with asyncio.timeout(15):
                head=await reader.readuntil(b'\r\n\r\n')
                route=head.split(b'\r\n')[0]
                if route not in (b'GET /ping HTTP/1.1',b'GET /relay HTTP/1.1'):
                    return
                if route==b'GET /relay HTTP/1.1' and b'upgrade: websocket' not in head.lower():
                    return
                peer,target=await asyncio.open_connection(RELAY,443,ssl=self.context,server_hostname=RELAY)
                target.write(re.sub(br'(?im)^host: [^\r]+',b'Host: '+RELAY.encode(),head))
                await target.drain()
                reply=await peer.readuntil(b'\r\n\r\n')
                writer.write(reply)
                if reply.startswith(b'HTTP/1.1 101 '):
                    self.online=connected=True
            if connected:
                await asyncio.gather(pump(peer,writer),pump(reader,target),return_exceptions=True)
            else:
                # A probe needs just one response, never a reusable proxy.
                length=re.search(br'(?im)^content-length: (\d+)',reply)
                if length:
                    writer.write(await asyncio.wait_for(peer.readexactly(min(4096,int(length[1]))),5))
                await writer.drain()
        except (OSError,asyncio.IncompleteReadError,asyncio.LimitOverrunError):
            pass
        finally:
            if connected:
                self.online=False
            if target:target.close()
            writer.close()
            self.connections.discard(task)


class Remote:
    def __init__(self,studio,path):
        self.studio=studio
        self.path=Path(path)
        self.key=secrets.token_bytes(32)
        self.enabled=False
        self.paired=None
        self.deadline=0
        self.invite=None
        self.endpoint=self.adapter=None
        self.tasks=set()
        self.lock=asyncio.Lock()
        self.posts=asyncio.Semaphore(2)
        self.last_seen=0
        try:
            state=json.loads(self.path.read_text())
            key=bytes.fromhex(state['identity'])
            if len(key)==32 and re.fullmatch('[0-9a-f]{64}',state['phone']):
                self.key=key
                self.paired=state['phone']
                self.enabled=state.get('enabled') is True
        except (OSError,TypeError,ValueError,KeyError):
            pass

    def save(self):
        if not self.paired:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile('w',dir=self.path.parent,delete=False) as tmp:
            json.dump(dict(identity=self.key.hex(),phone=self.paired,enabled=self.enabled),tmp)
        os.replace(tmp.name,self.path)

    def status(self):
        active=bool(self.enabled and self.endpoint)
        result=dict(active=active,paired=bool(self.paired),ready=active and (not self.adapter or self.adapter.online),
                    recent=active and bool(self.last_seen) and time.monotonic()-self.last_seen<60)
        if active and self.invite and self.deadline>time.monotonic():
            invite='sp1.'+self.endpoint.id().to_bytes().hex()+'.'+self.invite
            result.update(invite=invite,qr=segno.make(invite,micro=False).svg_data_uri(scale=6),
                          seconds=int(self.deadline-time.monotonic()))
        return result

    def authorized(self,peer,token):
        if not self.enabled or not self.endpoint:return False
        if self.paired:
            return secrets.compare_digest(self.paired,peer)
        if (self.invite and self.deadline>time.monotonic() and isinstance(token,str)
            and token.isascii() and secrets.compare_digest(token,self.invite)):
            self.paired=peer
            self.invite=None
            try:self.save()
            except OSError:
                self.paired=None
                raise
            return True
        return False

    def spawn(self,coro):
        task=asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def start(self,local=False):
        async with self.lock:
            if not self.endpoint:
                self.adapter=None if local else SystemRelay()
                try:
                    mode=(iroh.RelayMode.disabled() if local else
                          iroh.RelayMode.custom_from_urls([await self.adapter.start()]))
                    opts=iroh.EndpointOptions(preset=iroh.preset_minimal(),secret_key=self.key,
                                               relay_mode=mode,alpns=[ALPN],bind_addr='127.0.0.1:0' if local else None)
                    self.endpoint=await iroh.Endpoint.bind(opts)
                except Exception:
                    if self.adapter:await self.adapter.stop()
                    self.adapter=None
                    raise
                self.enabled=True
                self.spawn(self.accept())
                if self.paired:self.save()
            if not self.paired:
                self.invite=secrets.token_urlsafe(24)
                self.deadline=time.monotonic()+300
                self.spawn(self.expire(self.invite))
            return self.status()

    async def expire(self,invite):
        await asyncio.sleep(300)
        if invite==self.invite and not self.paired:
            self.tasks.discard(asyncio.current_task())
            await self.stop()

    async def stop(self,forget=False,shutdown=False):
        async with self.lock:
            self.enabled=False
            self.invite=None
            self.last_seen=0
            if forget:
                self.paired=None
                self.key=secrets.token_bytes(32)
            persist=not shutdown and (self.paired or forget)
            for t in list(self.tasks):t.cancel()
            await asyncio.gather(*list(self.tasks),return_exceptions=True)
            if self.endpoint:
                await self.endpoint.close()
                self.endpoint=None
            if self.adapter:
                await self.adapter.stop()
                self.adapter=None
            if persist:self.save()
            return self.status()

    async def accept(self):
        while self.enabled:
            incoming=await self.endpoint.accept_next()
            if not incoming:return
            if len(self.tasks)>20:
                await incoming.refuse()
            else:self.spawn(self.handle(incoming))

    async def handle(self,incoming):
        connection=None
        try:
            async with asyncio.timeout(20):
                connection=await (await incoming.accept()).connect()
            peer=connection.remote_id().to_bytes().hex()
            running=set()
            while self.enabled:
                try:
                    async with asyncio.timeout(120 if peer==self.paired else 20):
                        stream=await connection.accept_bi()
                except TimeoutError:
                    if running:continue
                    return
                if len(self.tasks)>32:return
                task=self.spawn(self.request(peer,stream))
                running.add(task)
                task.add_done_callback(running.discard)
        except Exception:
            # A phone switching networks or closing the app ends its QUIC stream.
            pass
        finally:
            if connection:connection.close(0,b'closed')

    async def request(self,peer,stream):
        send,recv=stream.send(),stream.recv()
        try:
            async with asyncio.timeout(12):
                length=HEADER.unpack(await recv.read_exact(4))[0]
                if length>16384:raise ValueError()
                msg=json.loads(await recv.read_exact(length))
                path=msg['path']
                if not isinstance(path,str):raise ValueError()
            if not self.authorized(peer,msg.get('invite') if path=='/pair' else None):
                raise HTTPException(403,'配对已失效，请重新扫码。')
            self.last_seen=time.monotonic()
            body=msg.get('body')
            if body is not None and not isinstance(body,dict):raise ValueError()
            async with asyncio.timeout(900 if path=='/api/import' else 300):
                if body is None:
                    result=await asyncio.to_thread(self.read,path)
                else:
                    async with self.posts:
                        if path=='/api/import':
                            result=await self.upload(recv,body)
                        else:
                            result=await asyncio.to_thread(self.submit,path,body)
            if isinstance(result,Path):
                await self.respond(send,200,None,result)
                return
            status=200
        except HTTPException as e:
            status,result=e.status_code,dict(detail=e.detail)
        except (KeyError,ValueError,TypeError):
            status,result=422,dict(detail='请检查请求参数和文件。')
        except Exception:
            status,result=503,dict(detail='Mac 暂时无法完成操作，请稍后重试。')
        try:await self.respond(send,status,result)
        except Exception:pass

    async def respond(self,send,status,data,path=None):
        size=path.stat().st_size if path else 0
        payload=json.dumps(dict(status=status,data=data,size=size),ensure_ascii=False,separators=(',',':')).encode()
        async with asyncio.timeout(600 if path else 30):
            await send.write_all(HEADER.pack(len(payload))+payload)
            if path:
                with path.open('rb') as file:
                    while self.enabled and (chunk:=file.read(128*1024)):
                        await send.write_all(chunk)
            await send.finish()

    def read(self,path):
        app=self.studio
        if path=='/pair':return {'paired':True}
        if path=='/api/health':return app.health()
        if path=='/api/tracks':return app.listing()
        match=TRACK.fullmatch(path)
        if match:
            uid,channel=match.groups()
            if not channel:return app.get_track(uid)
            file=app.track(uid)/(channel+'.mp3')
            if not file.is_file():raise HTTPException(404,'未找到音轨。')
            return file
        if re.fullmatch('/api/progress/[0-9a-f]{32}',path):return app.progress(path.split('/')[-1])
        if path.startswith('/api/search?'):
            query=parse_qs(urlsplit(path).query)
            q=query['q'][0]
            source=query['source'][0]
            if 0<len(q)<=100 and source in ('bili','youtube','openverse'):
                return app.search(q,source)
        raise HTTPException(403,'仅支持读取曲谱和制谱。')

    def submit(self,path,body):
        app=self.studio
        if path=='/api/video' and not body.get('audioOnly'):
            return app.import_video(app.VideoRequest(**body))
        if path=='/api/online':return app.online(app.Online(**body))
        if re.fullmatch('/api/downie/[a-f0-9]{32}/stop',path):return app.stop_waiting(path.split('/')[3])
        raise HTTPException(403,'手机无权执行此操作。')

    async def upload(self,recv,body):
        size=int(body['size'])
        if not 0<size<=MAX_UPLOAD:raise HTTPException(413,'远程导入支持 120 MB 以内的媒体。')
        mode=body.get('mode','auto')
        if mode not in ('auto','melody','vocal','singing'):raise ValueError()
        start=float(body.get('start',0))
        end=float(body['end']) if 'end' in body else None
        with tempfile.TemporaryFile() as f:
            left=size
            while left:
                async with asyncio.timeout(90):
                    chunk=await recv.read_exact(min(left,128*1024))
                f.write(chunk)
                left-=len(chunk)
            f.seek(0)
            file=UploadFile(file=f,size=size,filename=Path(str(body['name'])).name[:160])
            return await asyncio.to_thread(self.studio.upload,file,mode,start,end)
