"""Local stem separation, sample-aligned practice mixes and MIDI projects.

Times in the editor are seconds on the original playback clock. MIDI tempo
events convert these times back to musical ticks at export.
"""
from collections import defaultdict, deque
from pathlib import Path
import io
import math
import subprocess
import sys
from contextlib import contextmanager

import mido
import numpy as np
from scipy import ndimage, signal
from scipy.io import wavfile
from pedalboard import time_stretch

import music
import singing

SR = music.SR
DEMUCS = singing.MODELS/'htdemucs_6s.onnx'
BASIC = singing.MODELS/'basic_pitch.onnx'
SOURCES = ('drums','bass','other','vocals','guitar','piano')  # model output order
PARTS = {
    'vocals': ('人声', 53, 0), 'drums': ('鼓组', 0, 9), 'bass': ('贝斯', 33, 1),
    'guitar': ('吉他', 25, 2), 'piano': ('钢琴', 0, 3), 'other': ('其他伴奏', 48, 4)
}
LIMIT = 50000


@contextmanager
def demucs_worker():
    # The Python host retains only the current block and overlap buffers.
    worker=Path(__file__).resolve().with_name('demucs_worker.py')
    with subprocess.Popen([sys.executable,'-I',str(worker)],stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as child:
        def predict(block):
            child.stdin.write(block.astype('<f4',copy=False).tobytes())
            child.stdin.flush()
            raw=child.stdout.read(6*343980*4)
            if len(raw)!=6*343980*4:raise ValueError('分轨进程已退出，请检查模型和可用内存。')
            return np.frombuffer(raw,dtype='<f4').reshape(6,343980)
        try:yield predict
        finally:
            try:
                child.stdin.close()
                child.wait(timeout=5)
            except (BrokenPipeError,subprocess.TimeoutExpired):
                child.kill()


def separate(stereo, progress):
    """HT-Demucs 6s with overlapping 7.8 s stereo inputs and mono practice stems."""
    if not DEMUCS.is_file() or not BASIC.is_file():
        raise ValueError('缺少分轨模型，请运行 setup.sh 安装。')
    size=343980
    overlap=size//4
    ramp=np.sin(np.linspace(0,np.pi/2,overlap,dtype='f'))**2
    n=stereo.shape[1]
    out=np.zeros((len(SOURCES),n),dtype='f')
    with demucs_worker() as predict:
        for start in range(0,n,size-overlap):
            end=min(start+size,n)
            block=np.zeros((1,2,size),dtype='f')
            block[0,:,:end-start]=stereo[:,start:end]
            # Reflect the tail so the model sees signal at the last note.
            if end-start<size:
                block[0]=np.pad(stereo[:,start:end],((0,0),(0,size-(end-start))),mode='reflect')
            part=predict(block)[:,:end-start].copy()
            if start:
                part[:,:overlap]*=ramp
                out[:,start:start+overlap]*=1-ramp
            out[:,start:end]+=part
            progress(end/n)
            if end==n:break
    if not np.isfinite(out).all():raise ValueError('分轨结果无效，请重新导入音频。')
    # Keep the sum time-aligned with the source, including residual ambience.
    out[SOURCES.index('other')]+=stereo.mean(axis=0)-out.sum(axis=0)
    return dict(zip(SOURCES,out))


def drum_notes(y):
    """Independent onset envelopes for kick, snare and hi-hat (GM percussion)."""
    hop=220
    frame=1024
    levels=[]
    window=signal.windows.hann(frame,sym=False).astype('f')
    frames=np.lib.stride_tricks.sliding_window_view(np.pad(y,frame//2),frame)[::hop]
    for start in range(0,len(frames),2048):
        power=abs(np.fft.rfft(frames[start:start+2048]*window))**2
        levels.append(np.sqrt(np.stack([power[:,1:4].sum(1),power[:,4:70].sum(1),
                                        power[:,100:370].sum(1)])))
    bands=np.concatenate(levels,axis=1)
    notes=[]
    for i,pitch in enumerate([36,38,42]):
        energy=bands[i]
        peak=float(np.max(energy))
        if peak<max(.15,bands.max()*.025):continue
        flux=np.maximum(0,energy-np.pad(energy,(3,0))[:-3])
        floor=ndimage.uniform_filter1d(flux,35)
        attacks=signal.find_peaks(np.r_[0,flux,0],height=np.r_[0,2*floor+.045*peak,0],
                                   prominence=.04*peak,distance=13 if i<2 else 9)[0]-1
        for pos in attacks:
            low,mid,high=bands[:,pos:min(len(energy),pos+4)].max(axis=1)
            if (i==0 and low<mid*.45) or (i==1 and mid<max(.35*low,.35*high)) or (i==2 and high<.3*mid):
                continue
            a=max(0,(pos-1)*hop/SR)
            b=min(len(y)/SR,a+(.07 if i==2 else .14))
            if b>a+.01:notes.append([round(a,4),round(b,4),pitch,min(127,int(35+90*flux[pos]/peak))])
    return sorted(notes)


def transcribe(y, name):
    """Run Basic Pitch on overlapping windows, then decode each piano key separately."""
    if not len(y) or np.max(abs(y))<.001:return []
    if name=='drums':return drum_notes(y)
    net=singing.session(BASIC)
    hop=256
    margin=15
    stride=(172-2*margin)*hop
    x=signal.resample_poly(y,1,2).astype('f')
    x*=.8/max(.03,np.max(abs(x)))
    x=np.pad(x,(margin*hop,43844))
    scores=[]
    for start in range(0,len(x)-43844-margin*hop,stride):
        block=x[None,start:start+43844,None]
        onsets,frames,_=net.run(None,{net.get_inputs()[0].name:block})
        scores.append(np.stack([onsets[0,margin:-margin],frames[0,margin:-margin]]))
    dt=hop/22050
    onset,frames=np.concatenate(scores,axis=1)[:,:math.ceil(len(y)/SR/dt)]
    # Ignore weak bleed and notes far outside each instrument's range.
    low,high={'vocals':(34,94),'bass':(23,65),'guitar':(38,91)}.get(name,(21,108))
    notes=[]
    for p in range(low,high+1):
        value=frames[:,p-21]
        activity=ndimage.maximum_filter1d(value,3)>.31
        boundaries=np.flatnonzero(np.diff(np.r_[False,activity,False])).reshape(-1,2)
        starts=signal.find_peaks(onset[:,p-21],height=.53,distance=7,prominence=.16)[0]
        for lo,hi in boundaries:
            if hi-lo<7:continue
            edges=[lo,*starts[(starts>lo+6)&(starts<hi-5)],hi]
            for a,b in zip(edges,edges[1:]):
                confidence=float(value[a:b].max())
                attack=float(onset[max(0,a-2):min(a+6,b),p-21].max())
                if confidence<.45 or (attack<.32 and confidence<.61):continue
                start=round(float(a)*dt,4)
                end=round(min(len(y)/SR,float(b)*dt),4)
                if end-start<.065:continue
                velocity=min(127,round(28+95*float(value[a:b].mean())))
                notes.append([start,end,p,velocity])
    return sorted(notes)[:LIMIT]


def audible(notes,y,reference):
    """Basic Pitch can produce notes in near-silent tails. Compare 20 ms
    windows with the full mix so genuinely quiet sections survive as well.
    """
    if not notes:return []
    hop=SR//50
    def rms(wave):
        frames=np.pad(wave,(0,-len(wave)%hop)).reshape(-1,hop)
        return np.sqrt(np.mean(frames**2,axis=1))
    audible_frames=rms(y)>=np.maximum(.00045,.032*rms(reference))
    counts=np.r_[0,np.cumsum(audible_frames)]
    kept=[]
    for note in notes:
        a,b=note[:2]
        start=int(a*50)
        stop=min(len(audible_frames),math.ceil(b*50))
        if start<stop and counts[stop]-counts[start]>=max(1,(stop-start)*.24):
            kept.append(note)
    return kept


def part(ident,name,program,channel,notes,y):
    peaks=music.waveform(y) if np.max(abs(y))>.001 else [0]*800
    return dict(id=ident,name=name,program=program,channel=channel,drums=channel==9,notes=notes,peaks=peaks)


def build(folder, dest, info, update):
    update(2,'读取原音')
    stereo=music.decode(folder/'audio.mp3',stereo=True)
    count=round(info['duration']*SR)
    stereo=np.pad(stereo[:,:count],((0,0),(0,max(0,count-stereo.shape[1]))))
    separated=separate(stereo,lambda pct:update(4+int(61*pct),'分离六条音轨'))
    reference=stereo.mean(axis=0)
    parts=[]
    for i,(name,(label,program,channel)) in enumerate(PARTS.items()):
        update(66+i*5,'识别'+label+' MIDI')
        y=separated[name]
        # Each lossless stem has exactly the original number of samples.
        wavfile.write(dest/(name+'.wav'),SR,np.rint(np.clip(y,-1,1)*32767).astype('<i2'))
        notes=audible(transcribe(y,name),y,reference)
        parts.append(part(name,label,program,channel,notes,y))
    return dict(kind='audio',tracks=parts,tempos=[],duration=info['duration'])


def midi_parts(path):
    """Retain track/channel distinctions, polyphony and the complete tempo map."""
    if path.stat().st_size>16*1024**2:raise ValueError('MIDI 文件最大 16 MB。')
    try:
        midi=mido.MidiFile(path,clip=False,charset='latin1')
    except Exception as exc:
        raise ValueError('无法读取 MIDI，请选择标准 .mid 或 .midi 文件。') from exc
    if midi.type==2 or midi.ticks_per_beat<=0:
        raise ValueError('仅支持同步的标准 MIDI 0 或 1 型文件。')
    events=[]
    for index,track in enumerate(midi.tracks):
        tick=0
        for msg in track:
            tick+=msg.time
            events.append((tick,index,msg))
    clock=0.
    tempo=500000
    previous=0
    tempos=[[0,tempo]]
    meter=4
    programs=defaultdict(int)
    active=defaultdict(deque)
    grouped=defaultdict(list)
    count=0
    for tick,index,msg in sorted(events,key=lambda event:event[0]):
        clock+=(tick-previous)*tempo/(midi.ticks_per_beat*1e6)
        previous=tick
        if clock>music.LIMIT+.001:raise ValueError('MIDI 时长上限为 10 分钟。')
        if msg.type=='set_tempo' and msg.tempo>0:
            tempo=msg.tempo
            if tempos[-1][0]==clock:tempos[-1][1]=tempo
            else:tempos.append([clock,tempo])
        if msg.type=='time_signature' and msg.denominator==4 and msg.numerator in (2,3,4) and not clock:
            meter=msg.numerator
        if not hasattr(msg,'channel'):continue
        ch=msg.channel
        if msg.type=='program_change':programs[ch]=msg.program
        if msg.type not in ('note_on','note_off'):continue
        key=index,ch,msg.note
        if msg.type=='note_on' and msg.velocity:
            count+=1
            if count>LIMIT:raise ValueError('单个 MIDI 最多支持 5 万个音符。')
            active[key].append((clock,msg.velocity,programs[ch]))
        elif active[key]:
            start,velocity,program=active[key].popleft()
            if clock>start:grouped[index,ch,program].append([round(start,6),round(clock,6),msg.note,velocity])
    if not grouped or clock<.01:raise ValueError('MIDI 中没有成对的演奏音符。')
    if len(grouped)>32:raise ValueError('一次最多处理 32 条 MIDI 音轨，请先合并部分音轨。')
    parts=[]
    for (track,ch,program),notes in sorted(grouped.items()):
        label=midi.tracks[track].name
        try:label=label.encode('latin1').decode('utf8')
        except UnicodeError:pass
        label=(label.strip() or ('鼓组' if ch==9 else '音轨 '+str(track+1)))+' · CH'+str(ch+1)
        parts.append(dict(id='m'+str(len(parts)),name=label[:90],program=program,
                          channel=ch,drums=ch==9,notes=sorted(notes)))
    return dict(kind='midi',tracks=parts,tempos=tempos,duration=round(clock,6),meter=meter)


def melody(track):
    """Pick the upper voice at simultaneous attacks for numbered notation only."""
    out=[]
    for a,b,p,_ in sorted(track['notes'],key=lambda n:(n[0],-n[2])):
        if out and a-out[-1][0]<.025:continue
        if out:out[-1][1]=min(out[-1][1],a)
        out.append([a,b,max(21,min(108,p)) if not track['drums'] else 60])
    return out


def synthesize(track,n,shift=0):
    """Small deterministic GM-family preview synth. Preserve rests and note velocities."""
    y=np.zeros(n,dtype='f')
    rng=np.random.default_rng(15)
    family=track['program']//8
    played=0
    for a,b,p,v in track['notes']:
        start=round(a*SR)
        size=min(n-start,max(1,round((b-a)*SR)))
        if size<=0:continue
        played+=size
        if played>SR*music.LIMIT*16:raise ValueError('MIDI 同时发声过多，请精简长音。')
        t=np.arange(size,dtype='f')/SR
        if track['drums']:
            if p in (35,36):
                wave=np.sin(2*np.pi*(52*t+1.5*(1-np.exp(-t*65))))*np.exp(-18*t)
            else:
                noise=rng.standard_normal(size,dtype='f')
                if p in (42,44,46,49,51,55,57):
                    wave=np.diff(noise,prepend=np.float32(0))*.26*np.exp(-t*(12 if p==46 else 55))
                else:wave=(.4*noise+.45*np.sin(2*np.pi*190*t))*np.exp(-22*t)
        else:
            phase=(440*2**((p+shift-69)/12)*2*np.pi)*t
            wave=np.sin(phase)+(.12 if family==4 else .28)*np.sin(phase*2)+.09*np.sin(phase*3)
            if family in (0,1,3,4):wave*=np.exp(-(2 if family==3 else .95)*t)
            wave*=np.minimum(1,t*(45 if family in (5,6) else 240))
        wave*=np.minimum(1,(size/SR-t)*125)
        y[start:start+size]+=(v/127)*.21*wave
    return y


def import_midi(path,dest,update):
    project=midi_parts(path)
    parts=project['tracks']
    y=np.zeros(round(project['duration']*SR),dtype='f')
    for i,track in enumerate(parts):
        update(10+int(i*80/len(parts)),'合成 MIDI 试听')
        wave=synthesize(track,len(y))
        track['peaks']=music.waveform(wave)
        y+=wave
    lead=next((track for track in parts if not track['drums']),parts[0])
    notes=melody(lead)
    bpm=round(60_000_000/project['tempos'][0][1],2)
    info=dict(notes=notes,duration=project['duration'],key=music.key_for(notes),
              mode='midi',bpm=max(30,min(240,bpm)),offset=notes[0][0],grid=4,
              meter=project['meter'],peaks=music.waveform(y))
    music.encode(y/max(1,np.max(abs(y))),dest/'audio.mp3')
    return info,project


def transpose(samples,shift):
    # Render the complete pitched bus together. Keep drums and the score clock fixed.
    result=time_stretch(samples,SR,stretch_factor=1.,pitch_shift_in_semitones=shift,
                        high_quality=True,preserve_formants=False).reshape(-1)
    if len(result)>=len(samples):return result[:len(samples)]
    return np.pad(result,(0,len(samples)-len(result)))


def mix(dest,project,levels,shift,engine):
    """Sum stems at original sample positions. Never transpose percussion."""
    n=round(SR*project['duration'])
    pitched=np.zeros(n,dtype='f')
    drums=np.zeros_like(pitched)
    for item,gain in zip(project['tracks'],levels,strict=True):
        if not gain:continue
        if engine=='audio':
            if project['kind']!='audio':raise ValueError('请选择 MIDI 试听。')
            rate,pcm=wavfile.read(dest/(item['id']+'.wav'),mmap=True)
            if rate!=SR or len(pcm)!=n:raise ValueError('音轨长度不匹配。')
            y=pcm.astype('f')/32768
        else:y=synthesize(item,n,shift)
        target=drums if item['drums'] else pitched
        target+=gain*y
    if shift and engine=='audio' and np.any(pitched):
        pitched=transpose(pitched,shift)
    result=pitched+drums
    maximum=float(np.max(abs(result)))
    if maximum>.99:result*=.99/maximum
    return result


def midi_bytes(project,info,shift=0,part_index=None):
    ppq=960
    midi=mido.MidiFile(type=1,ticks_per_beat=ppq,charset='utf8')
    conductor=midi.add_track('Shipu')
    conductor.append(mido.MetaMessage('time_signature',numerator=info['meter'],denominator=4))
    tempos=project['tempos'] or [[0,int(round(60e6/info['bpm']))]]
    anchors=np.asarray(tempos,dtype=float)
    rates=ppq*1e6/anchors[:,1]
    ticks=np.r_[0,np.cumsum(np.diff(anchors[:,0])*rates[:-1])]
    previous=0
    for pos,(_,tempo) in zip(ticks,tempos):
        tick=round(float(pos))
        conductor.append(mido.MetaMessage('set_tempo',tempo=tempo,time=tick-previous))
        previous=tick
    def tick(t):
        index=int(np.searchsorted(anchors[:,0],t,side='right'))-1
        return round(float(ticks[index]+(t-anchors[index,0])*rates[index]))
    conductor.append(mido.MetaMessage('end_of_track',time=max(0,tick(project['duration'])-previous)))
    for i,item in enumerate(project['tracks']):
        if part_index is not None and part_index!=i:continue
        track=midi.add_track(item['name'])
        ch=item['channel']
        if not item['drums']:
            track.append(mido.Message('program_change',channel=ch,program=item['program']))
        events=[]
        for start,end,p,v in item['notes']:
            pitch=p if item['drums'] else max(0,min(127,p+shift))
            a=tick(start)
            events.extend([(a,v,pitch),(max(a+1,tick(end)),0,pitch)])
        previous=0
        for t,v,p in sorted(events,key=lambda event:(event[0],bool(event[1]))):
            track.append(mido.Message('note_on' if v else 'note_off',note=p,velocity=v,
                                      time=t-previous,channel=ch))
            previous=t
    buf=io.BytesIO()
    midi.save(file=buf)
    return buf.getvalue()
