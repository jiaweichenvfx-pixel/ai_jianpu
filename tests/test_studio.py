"""Audio and MIDI contracts for the desktop multitrack editor."""
import io
import json
import time
from pathlib import Path
import mido
import numpy as np
import pytest
from scipy.io import wavfile
from fastapi.testclient import TestClient

import server
import music
import studio


def sequence():
    midi=mido.MidiFile(type=1,ticks_per_beat=480)
    lead=midi.add_track('Lead')
    lead.append(mido.MetaMessage('set_tempo',tempo=500000))
    lead.append(mido.Message('program_change',program=40))
    for pitch in (60,64):
        lead.append(mido.Message('note_on',note=pitch,velocity=92))
    for i,pitch in enumerate((60,64)):
        lead.append(mido.Message('note_off',note=pitch,time=480 if not i else 0))
    lead.append(mido.MetaMessage('set_tempo',tempo=750000))
    lead.append(mido.Message('note_on',note=67,velocity=88))
    lead.append(mido.Message('note_on',note=67,velocity=0,time=480))
    drums=midi.add_track('Kit')
    drums.append(mido.Message('note_on',channel=9,note=36,velocity=119,time=480))
    drums.append(mido.Message('note_off',channel=9,note=36,time=100))
    buf=io.BytesIO()
    midi.save(file=buf)
    return buf.getvalue()


def wait(client,response):
    assert response.is_success,response.text
    uid=response.json()['id']
    for i in range(300):
        task=client.get('/api/progress/'+uid).json()
        if task['state']!='running':return task
        time.sleep(.04)
    pytest.fail('timeout')


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(server,'DATA',tmp_path)
    with TestClient(server.app) as c:yield c


def test_midi_roundtrip_edit_and_practice(client):
    job=wait(client,client.post('/api/import',files={'file':('小乐队.mid',sequence())}))
    assert job['state']=='done',job
    url='/api/tracks/'+job['id']
    data=client.get(url).json()
    assert data['duration']==pytest.approx(1.25,abs=.005)
    assert data['notes']==[[0,.5,64],[.5,1.25,67]]
    base=url+'/studio'
    project=client.get(base).json()
    assert project['kind']=='midi'
    melody,kit=project['tracks']
    assert melody['program']==40 and len(melody['notes'])==3
    assert kit['drums'] and kit['notes'][0][:3]==[.5,pytest.approx(.65625,abs=.0001),36]
    edit=dict(index=0,version=project['version'],notes=melody['notes'])
    edit['notes'][0][2]=62
    assert client.patch(base,json=edit).is_success
    assert client.patch(base,json=edit).status_code==409
    project=client.get(base).json()
    assert project['tracks'][0]['notes'][0][2]==62
    edit.update(version=project['version'],notes=[[2,1,53,22]])
    assert client.patch(base,json=edit).status_code==422
    mid=client.get(base+'/midi?shift=2')
    parsed=mido.MidiFile(file=io.BytesIO(mid.content))
    assert parsed.type==1 and len(parsed.tracks)==3
    assert parsed.length==pytest.approx(1.25,abs=.002)
    assert [(m.channel,m.note) for m in parsed if m.type=='note_on' and m.velocity]==[(0,64),(0,66),(0,69),(9,36)]
    assert client.get(base+'/midi?part=43').status_code==422
    assert client.get(base+'/audio?levels=1,0&engine=midi').content[:4]==b'RIFF'
    assert client.get(base+'/audio?levels=1,1&engine=midi&format=mp3').content[:3]==b'ID3'
    for bad in ['-1,0','NaN,1','0,90','1','1,0,1']:
        assert client.get(base+'/audio?levels='+bad+'&engine=midi').status_code==422
    r=client.post(base+'/practice?levels=0,1&engine=midi&shift=2')
    assert r.is_success,r.text
    track=client.get('/api/tracks/'+r.json()['id']).json()
    assert track['notes'][0][2]==66 and track['key']==(data['key']+2)%12
    assert client.get(url).json()==data


def test_separate_job_and_mix(client,monkeypatch,tmp_path):
    sr=music.SR
    t=np.arange(sr*6)/sr
    tone=(.2*np.sin(t*440*2*np.pi)).astype('f')
    def parts(stereo,progress):
        return {k:(tone if k in ('vocals','bass') else tone*0) for k in studio.SOURCES}
    monkeypatch.setattr(studio,'separate',parts)
    monkeypatch.setattr(studio,'transcribe',lambda y,k:[[0.,1.,69,90]] if np.any(y) else [])
    uid='a'*32
    folder=tmp_path/uid
    server.save(folder,dict(id=uid,title='Test',key=9,notes=[[0,1,69]],bpm=120,offset=0,meter=4,
                            mode='melody',grid=4,duration=6,peaks=music.waveform(tone),created=10))
    music.encode(tone,folder/'audio.mp3')
    url='/api/tracks/'+uid+'/studio'
    assert client.get(url).json()['state']=='new'
    job=wait(client,client.post(url))
    assert job['state']=='done',job
    p=client.get(url).json()
    assert p['kind']=='audio' and len(p['tracks'])==6
    levels=','.join('1' if k['id']=='bass' else '0' for k in p['tracks'])
    res=client.get(url+'/audio?levels='+levels+'&shift=3')
    rate,y=wavfile.read(io.BytesIO(res.content))
    assert rate==sr and len(y)==len(tone)
    assert np.argmax(abs(np.fft.rfft(y[2*sr:4*sr])))/2==pytest.approx(523.25,abs=1)
    assert client.get(url+'/audio?levels=0,0,0,0,0,0').is_success
    assert client.get(url+'/audio?levels=1,1,1,1,1,1&shift=25').status_code==422
    mid=mido.MidiFile(file=io.BytesIO(client.get(url+'/midi').content))
    assert len(mid.tracks)==7
    assert client.get('/api/tracks/'+uid+'/audio').is_success


def test_actual_pitch_and_percussion():
    sr=music.SR
    t=np.arange(sr*4)/sr
    y=(.35*np.sin(2*np.pi*t*440)+.28*np.sin(2*np.pi*t*523.25))*((t>.3)&(t<3.1))
    notes=studio.transcribe(y.astype('f'),'piano')
    assert {69,72} <= {p for a,b,p,v in notes if b-a>1.6}
    assert all(0<=a<b<=4 and 1<=v<=127 for a,b,p,v in notes)
    y=np.zeros_like(t,dtype='f')
    for at in [.25,.75,1.25,1.75]:
        x=t[:sr//5]
        y[int(at*sr):int(at*sr)+len(x)]=np.sin(2*np.pi*65*x)*np.exp(-x*30)
    hits=studio.transcribe(y,'drums')
    assert len([n for n in hits if n[2]==36])==4
    assert not studio.transcribe(y*0,'guitar')


def test_original_retained_on_error(client,monkeypatch,tmp_path):
    url='/api/tracks/demo'
    original=client.get(url).json()
    def broken(*args):raise ValueError('分轨测试失败')
    monkeypatch.setattr(studio,'separate',broken)
    assert wait(client,client.post(url+'/studio'))['state']=='error'
    assert client.get(url).json()==original
    for bad in (b'MThd',b'not midi'):
        job=wait(client,client.post('/api/import',files={'file':('bad.mid',bad)}))
        assert job['state']=='error' and 'MIDI' in job['message']


def test_filter_silent_leakage_without_dropping_quiet_passage():
    t=np.arange(2*music.SR)/music.SR
    reference=np.sin(440*2*np.pi*t).astype('f')*.25
    stem=reference.copy()
    stem[t<1]*=.001
    reference[t>=1]*=.05
    stem[t>=1]*=.015
    notes=[[.1,.8,54,100],[1.1,1.8,56,100]]
    assert studio.audible(notes,stem,reference)==[notes[1]]


def test_import_retains_stereo_for_later_separation(client,tmp_path):
    t=np.arange(3*music.SR)/music.SR
    y=np.stack([.3*np.sin(2*np.pi*330*t),.2*np.sin(2*np.pi*440*t)],axis=1).astype('f')
    data=io.BytesIO()
    wavfile.write(data,music.SR,y)
    job=wait(client,client.post('/api/import',files={'file':('two channels.wav',data.getvalue())},data={'mode':'melody'}))
    assert job['state']=='done'
    stereo=music.decode(tmp_path/job['id']/'audio.mp3',stereo=True)
    assert np.corrcoef(stereo)[0,1]<.1


def test_reference_concert_a_to_c():
    t=np.arange(44100*6)/44100
    x=(np.sin(2*np.pi*440*t)*(t>1)*(t<5)).astype('f')
    y=studio.transpose(x,3)
    assert y.shape==x.shape
    assert np.argmax(abs(np.fft.rfft(y[88200:176400])))/2==pytest.approx(523.25,abs=.75)


def test_model_worker_exits_and_preserves_window_timing(monkeypatch):
    from contextlib import contextmanager
    lifecycle=[]
    @contextmanager
    def fake_model():
        lifecycle.append('start')
        def predict(block):
            lifecycle.append('predict')
            result=np.zeros((6,343980),dtype='f')
            result[0]=block[0].mean(axis=0)
            return result
        try:yield predict
        finally:lifecycle.append('stop')
    monkeypatch.setattr(studio,'demucs_worker',fake_model)
    y=np.random.default_rng(0).normal(0,.05,(2,44100*10)).astype('f')
    tracks=studio.separate(y,lambda _:None)
    assert lifecycle==['start','predict','predict','stop']
    assert np.allclose(tracks['drums'],y.mean(axis=0),atol=1.e-6)


def test_worker_closed_on_cancellation():
    with pytest.raises(RuntimeError,match='cancel'):
        with studio.demucs_worker() as run:
            assert run(np.zeros((1,2,343980),dtype='f')).shape==(6,343980)
            raise RuntimeError('cancel')
