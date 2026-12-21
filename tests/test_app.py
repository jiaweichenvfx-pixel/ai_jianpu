import importlib.util
import io
from pathlib import Path
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from scipy.io.wavfile import write

from test_music import synth, SR


@pytest.fixture
def client(tmp_path, monkeypatch):
    assert importlib.util.find_spec("server"), "The local transcription API must exist"
    import server
    monkeypatch.setattr(server, 'DATA', tmp_path)
    with TestClient(server.app) as client:
        yield client


def finish(client, response):
    assert response.status_code == 200, response.text
    job = response.json()['id']
    for _ in range(200):
        status = client.get('/api/progress/'+job).json()
        if status['state'] != 'running':
            return status
        time.sleep(.04)
    pytest.fail("job did not finish")


def test_import_edit_reload_delete(client):
    buf = io.BytesIO()
    y = synth([(60,1),(64,1),(67,1),(72,1)]*2)
    write(buf,SR,(y*32000).astype(np.int16))
    result = finish(client, client.post('/api/import',files={'file':('乐曲.wav',buf.getvalue())}))
    assert result['state']=='done', result
    item = client.get('/api/tracks').json()[0]
    uid = item['id']
    assert item['title']=='乐曲'
    url = '/api/tracks/'+uid
    data = client.get(url).json()
    assert data['notes'][0][2]==60
    assert client.get(url+'/audio',headers={'Range':'bytes=0-59'}).status_code==206
    data['notes'][0][2]=62
    assert client.patch(url,json={'bpm':114,'pickup':2,'notes':data['notes']}).is_success
    assert client.get(url).json()['notes'][0][2]==62
    assert client.get(url).json()['bpm']==114
    assert client.get(url).json()['pickup']==2
    assert client.patch(url,json={'notes':[[2,1,60]]}).status_code==422
    assert client.delete(url).is_success
    assert client.get(url).status_code==404
    assert not client.get('/api/tracks').json()


def test_demo_and_bad_file(client):
    assert client.get('/api/tracks/demo').json()['title']=='茉莉花'
    assert len(client.get('/api/tracks/demo/audio').content)>10000
    playback=client.get('/api/tracks/demo/playback/audio')
    assert playback.headers['content-type']=='audio/wav'
    assert playback.content.startswith(b'RIFF')
    assert client.get('/api/tracks/demo/playback/vocals').status_code==404
    result = finish(client, client.post('/api/import',files={'file':('x.mp3',b'not audio')}))
    assert result['state']=='error' and '音频' in result['message']
    assert not client.get('/api/tracks').json()
    assert client.post('/api/online',json={'id':'unknown'}).status_code==404


def test_playback_cache_released_on_shutdown(tmp_path,monkeypatch):
    import server
    monkeypatch.setattr(server,'DATA',tmp_path)
    with TestClient(server.app) as session:
        assert session.get('/api/tracks/demo/playback/audio').status_code==200
        filename=server.playback_cache[tmp_path/'demo'/'audio.mp3'][1].name
        assert Path(filename).is_file()
    assert not Path(filename).exists()


def test_playback_falls_back_when_temp_file_unavailable(client,monkeypatch):
    import server
    def unavailable(**kwargs):
        raise OSError('no space')
    monkeypatch.setattr(server, 'NamedTemporaryFile', unavailable)
    response=client.get('/api/tracks/demo/playback/audio')
    assert response.headers['content-type']=='audio/mpeg'
    assert response.content==client.get('/api/tracks/demo/audio').content


def test_source_filter_and_ranking(client):
    import catalog
    valid = {'title':'茉莉花','creator':'作者','license':'cc0','id':'music1',
             'url':'https://upload.wikimedia.org/example.ogg','duration':20000}
    results = catalog.select([dict(valid,title='其他',id='music2'),valid,
                              dict(valid,id='music3',license='by-nd'),
                              dict(valid,id='music4',url='file:///unknown')], '茉莉花')
    assert [r['id'] for r in results]==['music1','music2']
    assert 'url' not in results[0]


def test_separated_audio_is_playable_and_retry_keeps_original(client,monkeypatch,tmp_path):
    import singing
    monkeypatch.setattr(singing,'ready',lambda: True)
    monkeypatch.setattr(singing,'separate',lambda x,progress: x[0]*.4)
    monkeypatch.setattr(singing,'transcribe',lambda y,progress:[[.2,.6,64],[.7,1.1,65]])
    buf=io.BytesIO()
    write(buf,SR,synth([(64,1),(65,1),(67,1),(69,1)]))
    assert client.get('/api/health').json()['singing']
    older=finish(client,client.post('/api/import',files={'file':('主歌.wav',buf.getvalue())},data={'mode':'melody'}))
    old='/api/tracks/'+older['id']
    saved=client.get(old).json()
    assert client.get(old+'/vocals').status_code==404
    job=finish(client,client.post(old+'/singing'))
    assert job['state']=='done',job
    new='/api/tracks/'+job['id']
    info=client.get(new).json()
    assert info['mode']=='singing' and info['hasVocals']
    assert len(info['notes'])==2
    assert client.get(new+'/vocals',headers={'Range':'bytes=0-59'}).status_code==206
    part=client.get(new+'/playback/vocals',headers={'Range':'bytes=0-59'})
    assert part.status_code==206 and part.content.startswith(b'RIFF')
    assert part.headers['content-type']=='audio/wav'
    assert client.get(new+'/vocals').headers['content-type']=='audio/mpeg'
    assert client.get(old).json()==saved and client.get(old+'/audio').content==client.get(new+'/audio').content
    assert client.delete(new).is_success and client.get(old+'/audio').is_success
    assert not (tmp_path/job['id']).exists()
    assert client.post('/api/tracks/demo/singing').status_code==422


def test_singing_auto_uses_original_tempo_and_falls_back_when_empty(client,monkeypatch):
    import singing,music
    monkeypatch.setattr(singing,'ready',lambda:True)
    monkeypatch.setattr(music,'detect_vocal',lambda y:True)
    monkeypatch.setattr(singing,'separate',lambda stereo,progress:stereo[0]*.35)
    monkeypatch.setattr(singing,'transcribe',lambda y,progress:[[.1,.4,72],[.5,1,69]])
    samples=synth([(64,1),(65,1),(69,1),(71,1)]*6)
    buf=io.BytesIO()
    write(buf,SR,samples)
    def submit(mode):
        return finish(client,client.post('/api/import',files={'file':('音乐.wav',buf.getvalue())},data={'mode':mode}))
    track=client.get('/api/tracks/'+submit('auto')['id']).json()
    assert track['mode']=='singing' and abs(track['bpm']-120)<2
    monkeypatch.setattr(singing,'separate',lambda stereo,progress:np.zeros(stereo.shape[1],dtype='f'))
    monkeypatch.setattr(music,'vocal_pitch',lambda y,update:np.zeros(len(y)//441))
    assert client.get('/api/tracks/'+submit('auto')['id']).json()['mode']=='melody'
    assert submit('singing')['state']=='error'
    monkeypatch.setattr(singing,'ready',lambda:False)
    assert client.get('/api/health').json()['singing'] is False
    assert client.post('/api/import',files={'file':('音乐.wav',buf.getvalue())},data={'mode':'singing'}).status_code==503
