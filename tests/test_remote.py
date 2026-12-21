"""No public relay, user library, or production identity in the default tests."""
import asyncio
import json
import struct
import pytest
import iroh
from fastapi.testclient import TestClient
import server

@pytest.fixture
def service(tmp_path,monkeypatch):
    monkeypatch.setattr(server,'DATA',tmp_path/'library')
    assert hasattr(server,'remote')
    return type(server.remote)(server,tmp_path/'devices.json')

def test_local_control_only():
    with TestClient(server.app) as c:
        assert c.get('/api/remote').status_code==200
        for invalid in [[],{'action':'other'}]:
            assert c.post('/api/remote',headers={'X-Shipu':'desktop'},json=invalid).status_code==400
        assert c.post('/api/remote',json={'action':'start'}).status_code==403
        assert c.post('/api/remote',headers={'X-Shipu':'desktop','Origin':'http://other.example'},json={'action':'start'}).status_code==403

def test_pair_once_reopen_pause_revoke(service):
    async def check():
        a='a'*64
        b='b'*64
        await service.start(local=True)
        try:
            code=service.status()['invite']
            assert code.startswith('sp1.')
            assert not service.authorized(a,'')
            assert not service.authorized(a,'bad')
            assert service.authorized(a,code.split('.')[-1])
            assert not service.authorized(b,code.split('.')[-1])
            assert not service.status().get('invite')
            assert service.path.stat().st_mode&0o077==0
            reloaded=type(service)(server,service.path)
            assert reloaded.paired==a
            assert reloaded.enabled
            await service.stop()
            assert not service.authorized(a,'')
            await service.start(local=True)
            assert service.authorized(a,'')
            await service.stop(forget=True)
            assert not type(service)(server,service.path).paired
            await service.start(local=True)
            assert not service.authorized(a,code.split('.')[-1])
            service.deadline=0
            assert not service.authorized(b,service.invite)
        finally:
            await service.stop()
    asyncio.run(check())

def test_real_encrypted_connection_and_api_boundaries(service,monkeypatch):
    def inspect_upload(file,mode,start,end):
        return dict(size=len(file.file.read()),name=file.filename,mode=mode,start=start,end=end)
    monkeypatch.setattr(server,'upload',inspect_upload)
    async def run():
        await service.start(local=True)
        client=await iroh.Endpoint.bind(iroh.EndpointOptions(preset=iroh.preset_minimal(),relay_mode=iroh.RelayMode.disabled()))
        other=await iroh.Endpoint.bind(iroh.EndpointOptions(preset=iroh.preset_minimal(),relay_mode=iroh.RelayMode.disabled()))
        try:
            ep=service.endpoint
            addr=iroh.EndpointAddr(ep.id(),None,['127.0.0.1:'+ep.bound_sockets()[0].split(':')[-1]])
            async def call(device,path,invite='',body=None,upload=b''):
                conn=await device.connect(addr,b'shipu/1')
                stream=await conn.open_bi()
                send,recv=stream.send(),stream.recv()
                data=json.dumps(dict(path=path,invite=invite,body=body)).encode()
                await send.write_all(struct.pack('>I',len(data))+data)
                if upload:await send.write_all(upload)
                await send.finish()
                size=struct.unpack('>I',await recv.read_exact(4))[0]
                header=json.loads(await recv.read_exact(size))
                payload=await recv.read_to_end(8*1024*1024)
                conn.close(0,b'done')
                return header,payload
            invite=service.status()['invite'].split('.')[-1]
            assert (await call(client,'/api/tracks'))[0]['status']==403
            assert (await call(client,'/pair',invite))[0]['status']==200
            assert (await call(other,'/pair',invite))[0]['status']==403
            data=bytes(258223)
            meta=dict(name='../test.wav',mode='melody',size=len(data),start=2,end=9)
            result,_=await call(client,'/api/import',body=meta,upload=data)
            assert result['data']==dict(size=len(data),mode='melody',start=2,end=9,name='test.wav')
            for size in [0,-1,120*1024**2+1]:
                assert (await call(client,'/api/import',body=dict(meta,size=size)))[0]['status']==413
            for path in ['/api/phone','/api/remote','/api/tracks/demo/../../credentials','/api/downie/a/reveal','/api/tracks/demo/singing']:
                assert (await call(client,path))[0]['status']==403
            assert (await call(client,'/api/tracks/demo'))[0]['data']['title']=='茉莉花'
            header,mp3=await call(client,'/api/tracks/demo/audio')
            assert header['size']==len(mp3)>1000
            assert (await call(client,'/api/tracks/demo',body={'title':'x'}))[0]['status']==403
        finally:
            await client.close()
            await other.close()
            await service.stop()
    asyncio.run(asyncio.wait_for(run(),18))
