"""The optional phone listener must not turn the desktop API into a LAN API."""
from fastapi.testclient import TestClient
import pytest
import server

def test_desktop_keeps_loopback_policy():
    with TestClient(server.app) as local:
        assert local.get('/api/health',headers={'Host':'192.168.2.1'}).status_code==403
        status=local.get('/api/phone')
        assert status.status_code==200
        assert status.json()['active'] is False
        assert local.post('/api/phone',json={'host':'0.0.0.0'}).status_code==403
        assert local.post('/api/phone',json={'host':'0.0.0.0'},headers={'X-Shipu':'desktop'}).status_code==400
        assert local.post('/api/phone',json={'host':'127.0.0.1'},headers={'Origin':'https://wrong','X-Shipu':'desktop'}).status_code==403

@pytest.fixture
def phone(tmp_path,monkeypatch):
    monkeypatch.setattr(server,'DATA',tmp_path)
    assert hasattr(server,'phone')
    session=server.phone.new_session('192.168.1.42')
    with TestClient(session,base_url=session.url,client=('192.168.1.11',9597)) as client:
        yield session,client

def test_pin_scope_and_revocation(phone):
    session,client=phone
    pin=session.pin
    origin={'origin':session.url}
    assert len(pin)==6 and pin.isdigit()
    assert '配对码' in client.get('/').text
    for path in ['/api/tracks','/api/tracks/demo/audio','/api/health','/api/phone','/local-results/qing-hua-ci.html']:
        assert client.get(path).status_code==403
    assert client.post('/pair',data={'pin':pin},headers={'Origin':'http://example.org'}).status_code==403
    assert client.post('/pair',data={'pin':'bad'},headers=origin).status_code==401
    r=client.post('/pair',data={'pin':pin},headers=origin)
    assert r.status_code==200
    assert 'data-phone' in client.get('/').text
    assert client.get('/app.mjs').status_code==200
    assert client.get('/api/tracks').status_code==200
    assert client.get('/api/tracks/demo/audio',headers={'Range':'bytes=1-50'}).status_code==206
    assert client.get('/api/phone').status_code==403
    assert client.get('/api/tracks',headers={'Host':'evil.example'}).status_code==403
    assert client.get('/api/tracks',headers={'Origin':'https://bad.example'}).status_code==403
    assert client.get('/local-results/qing-hua-ci.html').status_code==403
    assert client.delete('/api/tracks/demo',headers=origin).status_code==403
    assert client.patch('/api/tracks/demo',json={'title':'new'},headers=origin).status_code==403
    assert client.post('/api/downie/'+'f'*32+'/reveal',headers=origin).status_code==403
    assert client.post('/api/import').status_code==403
    assert client.post('/api/import',headers=origin).status_code==422
    assert client.post('/pair',data={'pin':pin},headers=origin).status_code==403
    session.revoke()
    assert client.get('/api/tracks').status_code==403

def test_lockout_and_expiry(phone):
    session,client=phone
    for _ in range(5):
        client.post('/pair',data={'pin':'1111111'},headers={'Origin':session.url})
    assert client.post('/pair',data={'pin':session.pin},headers={'Origin':session.url}).status_code==403
    assert not session.active
    expired=server.phone.new_session('192.168.1.42')
    expired.expires=0
    assert not expired.active


def test_optional_apk_exposes_only_built_package(phone,tmp_path,monkeypatch):
    session,client=phone
    monkeypatch.setattr(session.owner,'base',tmp_path)
    assert client.get('/shipu.apk').status_code==404
    dest=tmp_path/'output'
    dest.mkdir()
    (dest/'拾谱-Android.apk').write_bytes(b'PK-test-apk')
    res=client.get('/shipu.apk')
    assert res.content==b'PK-test-apk'
    assert res.headers['content-type']=='application/vnd.android.package-archive'
    assert client.get('/output/secret').status_code==403
