"""Local, two-channel vocal separation and singing transcription."""
from functools import lru_cache
from pathlib import Path

import numpy as np
import onnxruntime as ort
from scipy import signal

SR = 44100
MODELS = Path(__file__).resolve().parent/'models'
MDX = MODELS/'UVR-MDX-NET-Voc_FT.onnx'
GAME = MODELS/'game'
FFT = 7680
HOP = 1024
BINS = 3072
BLOCK = HOP*255
OVERLAP = HOP*32


def ready():
    return MDX.is_file() and all((GAME/(part+'.onnx')).is_file()
                                 for part in ('encoder','segmenter','bd2dur','estimator'))


def providers(path):
    cpu = ['CPUExecutionProvider']
    if path == MDX and 'CoreMLExecutionProvider' in ort.get_available_providers():
        return [('CoreMLExecutionProvider',{'ModelFormat':'MLProgram','MLComputeUnits':'CPUAndGPU'})]+cpu
    return cpu


def _session(path):
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 6
    opts.add_session_config_entry('session.intra_op.allow_spinning','0')
    backends = providers(path)
    try:
        return ort.InferenceSession(str(path), opts, providers=backends)
    except RuntimeError:
        if len(backends)==1:
            raise
        return ort.InferenceSession(str(path), opts, providers=backends[1:])


session = lru_cache(maxsize=4)(_session)


def decoder():
    # GAME's segmenter draws random numbers. Restart its stream once per song.
    ort.set_seed(0)
    return _session(GAME/'segmenter.onnx')


def _predict(features):
    model = session(MDX)
    return model.run(None,{model.get_inputs()[0].name:features})[0]


def _vocal_block(stereo, infer):
    # MDX expects STFT planes L-real, L-imaginary, R-real, R-imaginary.
    _,_,spec = signal.stft(stereo, nperseg=FFT, noverlap=FFT-HOP, padded=False,
                           boundary='even',window='hann')
    spec = spec[:,:BINS] * (FFT/2)
    features = np.stack((spec.real,spec.imag),axis=1).reshape(1,4,BINS,256)
    features[:,:,0:3] = 0
    voice = infer(np.ascontiguousarray(features,dtype='f'))[0]
    mono = ((voice[0]+voice[2]) + 1j*(voice[1]+voice[3]))/FFT
    spectrum = np.pad(mono,((0,FFT//2+1-BINS),(0,0)))
    return signal.istft(spectrum,nperseg=FFT,noverlap=FFT-HOP,window='hann')[1]


def separate(stereo, progress, *, infer=_predict):
    """Blend overlapping predictions in the original sample clock."""
    length = stereo.shape[1]
    out = np.zeros(length,dtype='f')
    weight = np.zeros(length,dtype='f')
    ramp = np.sin(np.linspace(0,np.pi/2,OVERLAP,dtype='f'))**2
    window = np.ones(BLOCK,dtype='f')
    window[:OVERLAP], window[-OVERLAP:] = ramp,ramp[::-1]
    for start in range(-OVERLAP//2,length-OVERLAP//2,BLOCK-OVERLAP):
        lo,hi = max(start,0),min(length,start+BLOCK)
        chunk = np.pad(stereo[:,lo:hi],((0,0),(lo-start,start+BLOCK-hi)))
        voice = _vocal_block(chunk, infer)
        active = slice(lo-start,hi-start)
        out[lo:hi] += voice[active]*window[active]
        weight[lo:hi] += window[active]
        progress(min(1,(start+BLOCK-OVERLAP//2)/length))
    return out/weight


def phrase_edges(wave):
    """Split long recordings near breath gaps, without skipping or stretching time."""
    levels = (wave[:len(wave)//441*441].reshape(-1,441)**2).mean(axis=1)
    power = np.convolve(levels,np.ones(21)/21,mode='same')
    edges = [0]
    while len(wave)-edges[-1] > 20*SR:
        begin = edges[-1]//441+900
        stop = edges[-1]//441+1800
        cut = begin+int(np.argmin(power[begin:stop]))
        edges.append(cut*441)
    return edges+[len(wave)]


def _phrase(wave, segmenter):
    """GAME 1.0.3 universal language. Refine attack boundaries, then estimate MIDI."""
    duration = np.array([len(wave)/SR],dtype='f')
    x_seg,x_est,mask = session(GAME/'encoder.onnx').run(None,dict(waveform=wave[None],duration=duration))
    threshold = np.array(.35,dtype='f')
    known = np.zeros_like(mask)
    boundaries = known
    steps = 4
    for step in range(steps):
        boundaries, = segmenter.run(None,dict(x_seg=x_seg,maskT=mask,language=np.array([0],dtype='int64'),
                known_boundaries=known,prev_boundaries=boundaries,t=np.array([step/steps],dtype='f'),
                threshold=threshold,radius=np.array(2,dtype='int64')))
    spans = dict(boundaries=boundaries,maskT=mask)
    durations,mask_n = session(GAME/'bd2dur.onnx').run(None,spans)
    present,scores = session(GAME/'estimator.onnx').run(None,dict(**spans,x_est=x_est,
                                                     maskN=mask_n,threshold=np.array(.2,dtype='f')))
    ends = np.rint(np.cumsum(durations[0],dtype=float)*100).astype(int)
    return [(int(a),int(b),float(p)) for a,b,p,v in zip(np.r_[0,ends[:-1]],ends,scores[0],present[0])
            if v and 33<=p<=93 and b-a>=5]


def transcribe(voice, progress):
    edges = phrase_edges(voice)
    segmenter = decoder()
    notes = []
    for lo,hi in zip(edges,edges[1:]):
        wave = voice[lo:hi]
        if np.max(np.abs(wave))>.001:
            for a,b,midi in _phrase(wave, segmenter):
                start = (lo+a*441)/SR
                end = min(hi,lo+b*441)/SR
                if start<end:
                    notes.append([start,end,midi])
        progress(hi/len(voice))
    return notes
