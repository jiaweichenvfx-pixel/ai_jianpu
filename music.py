"""Local predominant-melody analysis. All note intervals are seconds, end exclusive."""
from functools import lru_cache
from pathlib import Path
import subprocess

import essentia.standard as es
import imageio_ffmpeg
import numpy as np
from scipy import ndimage, signal
import singing

SR = 44100
LIMIT = 600
MODEL = Path(__file__).parent / 'models' / 'rmvpe.onnx'


def decode(path, start=0, end=None, *, stereo=False):
    command = [imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-nostdin',
               '-protocol_whitelist', 'fd,pipe', '-ss', str(start), '-i', 'fd:',
               '-map', '0:a:0', '-vn', '-t', str(end-start if end is not None else LIMIT + 1), '-ar', str(SR), '-ac', '2' if stereo else '1',
               '-f', 'f32le', '-']
    try:
        with Path(path).open('rb') as stream:
            raw = subprocess.run(command, stdin=stream, capture_output=True, check=True, timeout=90)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise ValueError('无法读取音频，请确认文件有可播放的音轨。') from exc
    y = np.frombuffer(raw.stdout, dtype='<f4')
    if stereo:
        y = y.reshape(-1,2).T
    if not y.size:
        raise ValueError('没有读到音频，请检查音轨和片段起止时间。')
    if y.shape[-1] > LIMIT * SR:
        raise ValueError('音频超过 10 分钟，请先裁剪需要制谱的部分。')
    return y


def extract_mp3(path, start=0, end=None):
    """Keep the listening copy separate from mono analysis and never replace a video."""
    output=path.with_name(path.stem[:64]+' - 音频.mp3')
    command=[imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-nostdin','-n',
             '-protocol_whitelist','fd,pipe','-ss',str(start),'-i','fd:',
             '-map','0:a:0','-vn']
    if end is not None:
        command+=['-t',str(end-start)]
    command+=['-ar','44100','-ac','2','-c:a','libmp3lame','-q:a','2',str(output)]
    if output.exists():
        raise ValueError('目标 MP3 已存在，已保留原文件。')
    try:
        with Path(path).open('rb') as stream:
            subprocess.run(command,stdin=stream,capture_output=True,check=True,timeout=600)
        if output.stat().st_size<1024:
            raise ValueError('所选片段没有音频，请检查起止时间。')
    except (subprocess.SubprocessError, ValueError) as exc:
        output.unlink(missing_ok=True)
        raise ValueError('FFmpeg 未能提取音频，请检查下载文件的音轨和起止时间。') from exc
    return output


def encode(y, path):
    channels=2 if y.ndim==2 else 1
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-y',
                    '-f', 'f32le', '-ar', str(SR), '-ac', str(channels), '-i', 'pipe:0',
                    '-b:a', '192k' if channels==2 else '160k', str(path)], input=y.T.astype('<f4', copy=False).tobytes(),
                   timeout=90, check=True)


def playback_wav(source, target):
    """Decode once from the beginning, preserving the MP3's channels and sample rate."""
    command = [imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-nostdin', '-y',
               '-protocol_whitelist', 'fd,pipe', '-i', 'fd:', '-map', '0:a:0',
               '-map_metadata', '-1', '-c:a', 'pcm_s16le', '-f', 'wav', str(target)]
    with source.open('rb') as stream:
        subprocess.run(command, stdin=stream, capture_output=True, check=True, timeout=90)


@lru_cache(maxsize=1)
def _vocal_model():
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = 6
    return ort.InferenceSession(str(MODEL), options, providers=['CPUExecutionProvider'])


def vocal_pitch(y, update):
    """RMVPE takes HTK mel frequencies with Slaney area normalization."""
    x = signal.resample_poly(y, 160, 441)
    hz = np.geomspace(730., 8700., 130) - 700.
    bins = np.linspace(0, 8000, 513)
    ramps = bins[None, :] - hz[:, None]
    widths = np.diff(hz)[:, None]
    filters = np.maximum(0, np.minimum(ramps[:-2]/widths[:-1], -ramps[2:]/widths[1:]))
    filters = (filters*2/(hz[2:]-hz[:-2])[:, None]).astype('f')
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(x,512,mode='reflect'), 1024)[::160]
    window = signal.windows.hann(1024, sym=False).astype('f')
    f0 = np.zeros(len(frames))
    net = _vocal_model()
    for i in range(0, len(frames), 1536):
        update(22 + int(49*i/len(frames)), '提取人声音高')
        lo = max(0, i-64)
        part = frames[lo:i+1600]
        spectrum = np.abs(np.fft.rfft(part*window)).astype('f')
        mel = np.log(np.maximum(filters @ spectrum.T, 1e-5))
        mel = np.pad(mel, ((0,0),(0,-len(part)%32)), mode='reflect')
        salience = net.run(None, {'input': mel[None]})[0][0, i-lo:i-lo+min(1536,len(frames)-i)]
        center = salience.argmax(1)
        inds = center[:,None] + np.arange(-4,5)
        weights = np.take_along_axis(np.pad(salience, ((0,0),(4,4))), inds+4, axis=1)
        cents = 1997.3794084 + 20 * (weights*inds).sum(1)/np.maximum(weights.sum(1),1e-9)
        midi = 69 + 12*np.log2(10/440) + cents/100
        f0[i:i+len(midi)] = np.where(salience.max(1) > .055, midi, 0)
    return f0


def instrument_pitch(y):
    freq, _ = es.PredominantPitchMelodia(
        hopSize=441, minFrequency=74, maxFrequency=1550, minDuration=60,
        guessUnvoiced=True, timeContinuity=55)(y)
    return np.where(freq>0, 69 + 12*np.log2(np.maximum(freq,1)/440), 0)


def harmonic_level(y, path, pitches):
    """Track energy near the sung note instead of the whole accompaniment."""
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(y,1024),2048)[::441]
    window = signal.windows.hann(2048, sym=False).astype('f')
    level = np.zeros(len(path))
    # Bound FFT working memory independently of song length.
    for i in range(0,len(path),512):
        notes = path[i:i+512]
        # Follow vibrato. Fixed bins would turn pitch modulation into false attacks.
        sung = np.clip(pitches[i:i+len(notes)], notes-1, notes+1)
        freq = 440 * 2 ** ((sung-69)/12)
        bins = np.rint(freq[:,None] * np.arange(1,7) * 2048/SR).astype(int)
        spectrum = np.abs(np.fft.rfft(frames[i:i+len(notes)]*window))
        partials = np.maximum.reduce([np.take_along_axis(spectrum,bins+k,axis=1)
                                      for k in (-1,0,1)])
        level[i:i+len(notes)] = np.linalg.norm(partials,axis=1)
    return level


def vocal_prior(pitch, states):
    """Resolve ambiguous semitones only when one diatonic scale is well supported."""
    stable = pitch[np.abs(pitch-np.rint(pitch))<.3]
    if len(stable)<800:
        return 0.
    counts = np.bincount(np.rint(stable).astype(int)%12,minlength=12)
    scale = np.array([1,0,1,0,1,1,0,1,0,1,0,1])
    support = sorted((counts @ np.roll(scale,k), k) for k in range(12))
    (runner_up,_), (best,key) = support[-2:]
    if best<.85*len(stable) or best-runner_up<.02*len(stable):
        return 0.
    # A centered accidental still costs less than moving it a whole semitone.
    return .5*(1-scale[(states-key)%12])


def segment(pitches, y, vocal=False):
    # Minimize intonation error and an onset penalty over all semitone paths.
    size = min(len(y)//441, len(pitches))
    volume = np.sqrt(np.mean(y[:size*441].reshape(-1,441)**2, axis=1))
    pitch = ndimage.median_filter(pitches[:size], 7)
    valid = (volume > np.percentile(volume,90)*.018) & (pitch>=35) & (pitch<=91)
    if not valid.any():
        return []
    tuning = np.angle(np.mean(np.exp(2j*np.pi*pitch[valid])))/(2*np.pi)
    pitch = pitch - np.clip(tuning,-.32,.32)
    states = np.r_[0, 35:92]
    cost = np.minimum(2., (states[None,:]-pitch[:,None])**2)
    if vocal:
        cost[:,1:] += vocal_prior(pitch[valid],states[1:])
    cost[~valid] = 2
    cost[:,0] = np.where(valid,1.35,0.)
    history = np.empty(cost.shape, dtype=np.int16)
    prev = cost[0]
    indexes = np.arange(len(states))
    for idx in range(1,size):
        best = prev.argmin()
        jump = prev[best]+7.5
        history[idx] = np.where(prev <= jump,indexes,best)
        prev = cost[idx]+np.minimum(prev,jump)
    path = np.empty(size,dtype=int)
    pos = prev.argmin()
    for idx in range(size-1,-1,-1):
        path[idx] = states[pos]
        pos = history[idx,pos]
    # Two attacks of the same pitch may have a very short (or no) F0 gap.
    smooth = ndimage.gaussian_filter1d(harmonic_level(y,path,pitches) if vocal else volume, 1.1)
    before = ndimage.maximum_filter1d(smooth, 10, origin=4)
    after = ndimage.maximum_filter1d(smooth, 10, origin=-4)
    dips = signal.find_peaks(-smooth,distance=11)[0]
    attack_floor = np.percentile(smooth,85)*.65
    if vocal:
        # A drum accent alone is insufficient evidence of a repeated syllable.
        attacks = smooth < .5*np.minimum(before,after)
    else:
        attacks = ((smooth < .43*np.minimum(before,after)) |
                   ((smooth < .67*after) & (after > attack_floor)))
    cuts = [int(j+1) for j in dips if 9<j<size-9 and path[j] and
            attacks[j] and np.all(path[j-7:j+8]==path[j])]
    boundaries = np.unique(np.r_[0,np.flatnonzero(np.diff(path))+1,cuts,size].astype(int))
    return [[int(a)/100,int(b)/100,int(path[a])] for a,b in zip(boundaries,boundaries[1:])
            if path[a] and b-a>=7]


def rhythm(y, notes):
    starts = np.array([n[0] for n in notes])
    intervals = np.diff(starts)
    approx = 100.
    if len(y) >= SR*4:
        bpm, beats, *_ = es.RhythmExtractor2013(method='degara', minTempo=60, maxTempo=185)(y)
        if len(beats)>=4 and 55<=bpm<=190:
            approx = (len(beats)-1)*60/float(beats[-1]-beats[0])
            if len(beats)>=32:
                # An intro with missed beats biases a whole-track mean for minutes.
                # Use the prevailing eight-beat tempo when a majority agrees.
                windows = 480. / (beats[8:]-beats[:-8])
                typical = float(np.median(windows))
                if np.mean(np.abs(windows-typical)<typical*.02) > .55:
                    approx = typical
    # A handful of syllables are not enough to override a measured backing beat.
    if len(intervals)>=4 or (len(intervals) and len(y)<4*SR):
        # Refine the beat estimate against note onsets, allowing half/quarter beats.
        candidates = np.arange(55.,191.,.1)
        values = np.minimum(intervals,4)[:,None]*candidates/60
        # Eighth notes should fit the current pulse without doubling its tempo.
        error = .36*abs(values-np.rint(values))+.64*abs(2*values-np.rint(2*values))
        score = np.mean(error,axis=0) + .37*np.abs(np.log2(candidates/approx))
        approx = float(candidates[score.argmin()])
        if len(starts)>4:
            candidates = np.arange(approx-1.5,approx+1.51,.01)
            coherence = abs(np.exp(2j*np.pi*starts[:,None]*candidates/30).mean(0))
            if max(coherence) > .55:
                approx = float(candidates[np.argmax(coherence)])
    bpm = round(approx) if abs(round(approx)-approx)<.21 else round(approx,1)
    return bpm, float(starts[0])


def key_for(notes):
    # Minor tunes use relative-major notation, with 6 as the minor tonic.
    weights = np.zeros(12)
    for start, end, pitch in notes:
        weights[pitch % 12] += np.sqrt(end-start)
    weights[notes[-1][2] % 12] += min(2,weights.sum()*.25)
    profile = [1.,-1.,.46,-1.,.68,.38,-1.,.8,-1.,.52,-1.,.26]
    return int(np.argmax([weights @ np.roll(profile,k) for k in range(12)]))


def waveform(y):
    pieces = np.pad(y,(0,-len(y)%800)).reshape(800,-1)
    peaks = np.sqrt(np.mean(pieces**2,axis=1))
    return np.round(np.minimum(peaks/max(np.percentile(peaks,99),.0001),1)**.7,3).tolist()


def detect_vocal(y):
    if not MODEL.is_file() or len(y)<=2*SR:
        return False
    start = max(0,min(int(len(y)*.36),len(y)-8*SR))
    sample = vocal_pitch(y[start:start+8*SR],lambda *_:None)
    voiced = sample[sample>0]
    return len(voiced) > .34*len(sample) and abs(np.exp(2j*np.pi*voiced).mean()) < .65


def _score(y, notes, mode, update):
    update(86,'估算速度与调号')
    bpm, offset = rhythm(y, notes)
    return dict(bpm=bpm,offset=offset,key=key_for(notes),notes=notes,duration=len(y)/SR,
                peaks=waveform(y),mode=mode,meter=4,grid=4)


def refine_singing(notes):
    """Round ambiguous pitches using duration-weighted evidence for a scale."""
    if not notes:
        return []
    states = np.arange(33,94)
    pitches = np.array([p for _,_,p in notes])
    frames = np.repeat(pitches,[round(100*(b-a)) for a,b,_ in notes])
    costs = (pitches[:,None]-states)**2 + vocal_prior(frames,states)
    midi = states[np.argmin(costs,axis=1)]
    out = []
    for i,(a,b,_) in enumerate(notes):
        p = int(midi[i])
        # Attach a tiny glitch to its left neighbour, keeping the next attack.
        if b-a<.1 and out and a-out[-1][1]<.015:
            prev = out[-1][2]
            returns = i+1<len(notes) and midi[i+1]==prev and notes[i+1][0]-b<.015
            if p==prev or (returns and abs(p-prev)>=2):
                out[-1][1] = b
                continue
        out.append([a,b,p])
    return out


def _singing(stereo, y, update, vocal_file):
    update(21,'分离人声与伴奏')
    voice = singing.separate(stereo,lambda p:update(21+int(31*p),'分离人声与伴奏'))
    if not np.isfinite(voice).all() or np.linalg.norm(voice)<.025*max(map(np.linalg.norm,stereo)):
        return None
    notes = singing.transcribe(voice,lambda p:update(52+int(30*p),'识别人声起音、音高和时值'))
    if not notes:
        return None
    result = _score(y,refine_singing(notes),'singing',update)
    if vocal_file is not None:
        update(91,'保存人声试听')
        encode(voice/max(1.,float(np.max(np.abs(voice)))),vocal_file)
        result['hasVocals'] = True
    return result


def analyze(y, mode='auto', update=lambda *_:None, *, stereo=None, vocal_file=None):
    if len(y)<.5*SR or not np.all(np.isfinite(y)) or np.max(np.abs(y))<1.e-5:
        raise ValueError('音频太短或没有声音，请换一段清晰的旋律。')
    y = np.ascontiguousarray(y/np.max(np.abs(y)),dtype='f')
    update(20,'识别主旋律')
    use_voice = mode=='vocal' or (mode=='auto' and detect_vocal(y))
    if mode=='singing' or (mode=='auto' and use_voice and stereo is not None and singing.ready()):
        if not singing.ready():
            raise ValueError('未安装人声分离模型，请使用人声优先模式。')
        result = _singing(stereo if stereo is not None else np.stack([y,y]),y,update,vocal_file)
        if result:
            return result
        if mode=='singing':
            raise ValueError('未分离出清晰的歌声，请试用人声优先或器乐旋律。')
        report = update
        update = lambda pct,msg: report(82+int(.1*pct),'切换快速识别 · '+msg)
    if use_voice:
        if not MODEL.is_file():
            raise ValueError('未安装人声模型，请使用器乐模式。')
        pitch = vocal_pitch(y, update)
    else:
        pitch = instrument_pitch(y)
    update(73,'划分音符与休止')
    notes = segment(pitch, y, vocal=use_voice)
    if mode=='auto' and use_voice and sum(b-a for a,b,_ in notes) < len(y)/SR*.15:
        use_voice = False
        notes = segment(instrument_pitch(y), y)
    if not notes:
        raise ValueError('未能识别稳定音高，试试切换识别模式或换一段旋律更清晰的音频。')
    return _score(y,notes,'vocal' if use_voice else 'melody',update)


def demo():
    """An in-app arrangement of the traditional Jiangsu folk tune 茉莉花."""
    bars = [
        '3 3 5 6 1+ 1+ 6 5','5:2 6 5 3:4',
        '3 3 5 6 1+ 1+ 6 5','5:2 6 5 3:4',
        '3:2 3:2 3 5 6 6','5:2 5:2 3:4',
        '2:2 3 5 3 2 1 1','1:2 2 1 6-:4',
        '5-:2 5- 6- 1:2 2 3','1:2 2:2 3:4',
        '5 6 1+ 5 6:2 3 5','2:2 3 2 1:4',
        '5 6 1+ 5 6:2 3 5','2:2 3 2 1:4',
        '2 3 1 2 6-:2 5- 6-', '1:8']
    bpm = 96
    step = 30/bpm
    notes = []
    tick = 0
    y = np.zeros(round((len(bars)*8*step+.45)*SR))
    def tone(start, length, pitch, amp):
        i = round(start*SR)
        part = y[i:i+round((length+.45)*SR)]
        t = np.arange(len(part))/SR
        phase = 2*np.pi*440*2**((pitch-69)/12)*t
        env = (1-np.exp(-t*130))*np.exp(-1.8*t-11*np.maximum(t-length,0))
        part += amp*env*(np.sin(phase)+.32*np.sin(2.001*phase)*np.exp(-3*t)+.11*np.sin(3*phase))
    for idx, bar in enumerate(bars):
        for item in bar.split():
            number, _, count = item.partition(':')
            semitones = [0,2,4,5,7,9,11][int(number[0])-1]
            midi = 60+semitones+12*(number.count('+')-number.count('-'))
            length = int(count or 1)
            notes.append([tick*step,(tick+length)*step,midi])
            tone(tick*step,length*step*.94,midi,.54)
            tick += length
        assert tick == 8*(idx+1)
        bass = [48,45,48,45,48,52,41,45,43,48,41,48,41,48,43,48][idx]
        for j, p in enumerate([bass-12,bass+7,bass,bass+7]):
            tone((idx*8+2*j)*step,step*2,p,.125)
    info = dict(title='茉莉花',mode='demo',bpm=bpm,key=0,meter=4,grid=4,
                duration=len(y)/SR,peaks=waveform(y),notes=notes,offset=0)
    return info, y
