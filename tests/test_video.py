"""Video inputs go through the same melody pipeline as uploaded audio."""
import importlib.util
import os
import subprocess

import imageio_ffmpeg
import pytest

from test_app import client, finish
from test_music import SR, synth


@pytest.fixture
def video():
    assert importlib.util.find_spec('video'), 'Missing video source integration'
    import video
    return video


def test_normalize_supported_video_links(video):
    assert video.canonical('BV15q4y1m7wz') == 'https://www.bilibili.com/video/BV15q4y1m7wz/'
    assert video.canonical('https://m.bilibili.com/video/BV15q4y1m7wz?p=2&foo=bar') == 'https://www.bilibili.com/video/BV15q4y1m7wz/?p=2'
    assert video.canonical('https://b23.tv/ab3QT?share=1') == 'https://b23.tv/ab3QT'
    for link in ('https://youtu.be/a29yBHkWdFs?t=9',
                 'https://m.youtube.com/shorts/a29yBHkWdFs',
                 'https://www.youtube.com/watch?v=a29yBHkWdFs&list=test'):
        assert video.canonical(link) == 'https://www.youtube.com/watch?v=a29yBHkWdFs'


def test_invalid_sources_rejected_before_job(client):
    for url in ('https://example.com/video/BV15q4y1m7wz','https://youtu.be/','not a link',
                'https://www.bilibili.com.evil.example/video/BV15q4y1m7wz','file:///tmp/example'):
        assert client.post('/api/video',json={'url':url}).status_code==422
    assert client.get('/api/search',params={'q':'a','source':'not-a-service'}).status_code==422
    assert not client.get('/api/tracks').json()


def test_public_result_cards(video):
    card = """<div class="bili-video-card">
    <span class="bili-video-card__stats__duration">02:34</span>
    <a href="//www.bilibili.com/video/BV15q4y1m7wz/"><h3 title="钢琴《茉莉花》">钢琴<em>茉莉花</em></h3></a>
    <span class="bili-video-card__info--author">演奏者</span></div>"""
    results=video.cards(card*2+'<div class="bili-video-card"></div>')
    assert len(results)==1
    assert results[0]['length']==154
    assert results[0]['creator']=='演奏者'
    assert results[0]['title']=='钢琴《茉莉花》'
    assert results[0]['link']=='https://www.bilibili.com/video/BV15q4y1m7wz/'


def test_video_upload_with_clip(client,tmp_path):
    fn=tmp_path/'clip.mp4'
    y=synth([(60,1),(62,1),(64,1),(65,1),(67,1),(69,1),(71,1),(72,1)])
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-f','lavfi',
                    '-i','color=size=144x96:rate=10:duration=4','-f','f32le','-ar',str(SR),
                    '-ac','1','-i','pipe:0','-c:v','mpeg4','-c:a','aac',str(fn)],
                   input=y.tobytes(),check=True)
    result=finish(client,client.post('/api/import',files={'file':('琴声.mp4',fn.read_bytes())},
                                     data={'start':1,'end':3,'mode':'melody'}))
    assert result['state']=='done',result
    track=client.get('/api/tracks/'+result['id']).json()
    assert track['duration']==pytest.approx(2,abs=.04)
    assert track['title']=='琴声'
    assert [n[2] for n in track['notes']]==[64,65,67,69]
    assert not (tmp_path/result['id']/'input').exists()
    assert (tmp_path/result['id']/'audio.mp3').exists()


def test_bad_clip_rejected(client):
    for clip in ({'start':-1},{'start':4,'end':3},{'start':0,'end':610},{'end':'nan'}):
        assert client.post('/api/import',files={'file':('x.mp4',b'x')},data=clip).status_code==422
    assert not client.get('/api/tracks').json()


@pytest.mark.skipif(not os.environ.get('VIDEO_ONLINE'),reason='requires external video providers')
@pytest.mark.parametrize('provider',['bili','youtube'])
def test_platform_search_and_transcribe(client,provider):
    rows=client.get('/api/search',params={'source':provider,'q':'茉莉花 钢琴'})
    assert rows.status_code==200,rows.text
    data=rows.json()
    assert data and data[0]['link'] and data[0]['creator']
    url=os.getenv('TEST_'+provider.upper()+'_URL',data[0]['link'])
    print(provider, url, flush=True)
    job=client.post('/api/video',json={'url':url,'mode':'melody','start':1,'end':11})
    assert job.status_code==200, job.text
    import time
    for _ in range(160):
        status=client.get('/api/progress/'+job.json()['id']).json()
        if status['state']!='running':
            break
        time.sleep(.5)
    assert status['state']=='done',status
    track=client.get('/api/tracks/'+status['id']).json()
    assert track['source']['link']==url
    assert track['duration']==pytest.approx(10,abs=.1)
    assert len(track['notes'])>0
    print(track['title'],track['duration'],len(track['notes']),flush=True)
