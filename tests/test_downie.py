from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import importlib.util
import io
import os
import subprocess
import time
import wave

import imageio_ffmpeg
import pytest

from test_app import client
from test_music import synth, SR

LINK = 'https://www.bilibili.com/video/BV15q4y1m7wz/'


@pytest.fixture
def downie(tmp_path,monkeypatch):
    assert importlib.util.find_spec('downie'), 'Missing Downie integration'
    import downie
    monkeypatch.setattr(downie,'ROOT',tmp_path/'下载 测试')
    monkeypatch.setattr(downie,'POLL',.05)
    monkeypatch.setattr(downie,'SETTLE',.18)
    return downie


def wait_job(client, uid, states=('done','error','cancelled'), timeout=12):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        job=client.get('/api/progress/'+uid).json()
        if job['state'] in states:
            return job
        time.sleep(.1)
    pytest.fail(str(job))


def make_video(path):
    audio=synth([(60,1),(62,1),(64,1),(65,1),(67,1),(69,1),(71,1),(72,1)])
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-f','lavfi','-i',
                    'color=size=160x96:rate=10:duration=4','-f','f32le','-ar',str(SR),
                    '-ac','1','-i','pipe:0','-c:v','mpeg4','-c:a','aac',str(path)],
                   input=audio.tobytes(),check=True)


def test_automation_link_preserves_nested_url(downie,tmp_path):
    dest=tmp_path/'音乐 & 视频'
    link=LINK+'?p=2&t=40'
    parsed=urlsplit(downie.scheme(link,dest))
    assert parsed.scheme=='downie' and parsed.netloc=='XUOpenURL'
    assert parse_qs(parsed.query)=={'url':[link],'destination':[str(dest)],'postprocessing':['mp4']}


def test_requires_installed_downie(client,downie,monkeypatch):
    monkeypatch.setattr(downie,'application',lambda:None)
    assert client.get('/api/health').json()['downie'] is False
    assert client.post('/api/video',json={'url':LINK,'method':'downie'}).status_code==503
    assert client.post('/api/video',json={'url':LINK,'method':'other'}).status_code==422
    assert client.post('/api/video',json={'url':LINK,'audioOnly':True}).status_code==422


@pytest.mark.parametrize('audio_only',[False,True])
def test_download_ffmpeg_preserves_video(client,downie,monkeypatch,tmp_path,audio_only):
    def send(url,dest):
        assert url==LINK and dest.parent==downie.ROOT and dest.is_dir()
        (dest/'subtitle.srt').write_text('ignore')
        make_video(dest/'小调.mp4')
    monkeypatch.setattr(downie,'application',lambda:Path('/Applications/Downie 4.app'))
    monkeypatch.setattr(downie,'launch',send)
    import video
    monkeypatch.setattr(video,'download',lambda *_:pytest.fail('must use Downie'))
    data={'method':'downie','mode':'melody','start':1,'end':3,'url':LINK,'audioOnly':audio_only}
    uid=client.post('/api/video',json=data).json()['id']
    job=wait_job(client,uid)
    assert job['state']=='done',job
    folder=downie.ROOT/uid
    assert (folder/'小调.mp4').is_file()
    outputs=list(folder.glob('*.mp3'))
    assert len(outputs)==1
    import music
    assert len(music.decode(outputs[0]))/SR==pytest.approx(2,abs=.03)
    if audio_only:
        assert job['audioOnly'] and not client.get('/api/tracks').json()
    else:
        track=client.get('/api/tracks/'+uid).json()
        assert track['source']['method']=='downie' and track['title']=='小调'
        assert [n[2] for n in track['notes']]==[64,65,67,69]
        assert client.get('/api/tracks/'+uid+'/audio').content==outputs[0].read_bytes()
        playback='/api/tracks/'+uid+'/playback/audio'
        result=client.get(playback)
        assert result.status_code==200 and result.headers['content-type']=='audio/wav'
        with wave.open(io.BytesIO(result.content)) as wav:
            assert wav.getnframes()==len(music.decode(outputs[0]))
            assert (wav.getframerate(),wav.getnchannels(),wav.getsampwidth())==(SR,2,2)
        part=client.get(playback,headers={'Range':'bytes=176400-176999'})
        assert part.status_code==206 and part.content==result.content[176400:177000]
        assert part.headers['etag']==result.headers['etag']
        assert client.get('/api/tracks/'+uid+'/audio').content==outputs[0].read_bytes()
        assert client.delete('/api/tracks/'+uid).is_success
        assert client.get(playback).status_code==404
        assert outputs[0].exists() and (folder/'小调.mp4').exists()


def test_cancel_leaves_unfinished_download_alone(client,downie,monkeypatch):
    monkeypatch.setattr(downie,'application',lambda:Path('/Applications/Downie 4.app'))
    def launch(url,dest):
        (dest/'not-done.mp4.download').write_bytes(b'incomplete')
    monkeypatch.setattr(downie,'launch',launch)
    uid=client.post('/api/video',json={'url':LINK,'method':'downie'}).json()['id']
    wait_job(client,uid,('waiting',))
    assert client.post('/api/downie/'+uid+'/stop').is_success
    assert wait_job(client,uid)['state']=='cancelled'
    assert (downie.ROOT/uid/'not-done.mp4.download').read_bytes()==b'incomplete'
    assert not client.get('/api/tracks').json()


def test_ignore_fragments_inside_downie_working_directory(downie,tmp_path):
    partial=tmp_path/'电影主题曲.downiepart'
    partial.mkdir()
    (partial/'stream.m4a').write_bytes(b'finished audio stream')
    assert downie.candidate(tmp_path) is None
    final=tmp_path/'电影主题曲.mp4'
    final.write_bytes(b'finished mux')
    assert downie.candidate(tmp_path)==final


def test_reject_mixed_or_linked_files(downie,tmp_path):
    (tmp_path/'a.mp4').write_bytes(b'x')
    holder=tmp_path/'empty'
    holder.mkdir()
    (holder/'alias.mp4').symlink_to(tmp_path/'a.mp4')
    (holder/'raw.mp4.part').write_bytes(b'partial')
    assert downie.candidate(holder) is None
    (holder/'a.mp4').write_bytes(b'file1')
    (holder/'b.mp4').write_bytes(b'file2')
    with pytest.raises(ValueError,match='多个'):
        downie.candidate(holder)


@pytest.mark.skipif(not os.environ.get('DOWNIE_ONLINE'),reason='requires Downie 4 and network')
def test_real_downie(client,downie,monkeypatch):
    monkeypatch.setattr(downie,'POLL',.7)
    monkeypatch.setattr(downie,'SETTLE',3.)
    uid=client.post('/api/video',json={'url':LINK,'method':'downie','start':1,'end':11}).json()['id']
    print('Downie test folder',downie.ROOT/uid,flush=True)
    job=wait_job(client,uid,timeout=120)
    assert job['state']=='done',job
    track=client.get('/api/tracks/'+uid).json()
    print('Downie',track['title'],track['duration'],len(track['notes']),flush=True)
    assert track['duration']==pytest.approx(10,abs=.05)
    assert track['source']['method']=='downie'
    assert list((downie.ROOT/uid).glob('*.mp3'))
