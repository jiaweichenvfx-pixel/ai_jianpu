import numpy as np
import pytest
from test_music import SR, synth


def test_decode_stereo_preserves_channels_and_cut(tmp_path):
    from scipy.io.wavfile import write
    import music
    samples = np.stack([synth([(60,4)]),synth([(67,4)])],axis=1)
    path = tmp_path/'立体声.wav'
    write(path, SR, samples)
    stereo = music.decode(path,.5,1.5,stereo=True)
    assert stereo.shape == (2, SR)
    assert np.allclose(stereo, samples[SR//2:3*SR//2].T)
    # FFmpeg's two-to-one downmix uses constant-power pan coefficients.
    assert np.allclose(stereo.sum(axis=0)/np.sqrt(2),music.decode(path,.5,1.5),atol=1e-5)


def test_separation_keeps_stereo_order_and_timing_across_windows():
    import singing
    # An identity network tests the transform, trimming, and overlap on its own.
    def identity(features):
        assert features.shape==(1,4,3072,256)
        assert features.dtype==np.float32
        return features
    t=np.arange(SR*13+117)/SR
    x=np.array([np.sin(2*np.pi*f*t) for f in (220,740)],dtype='f')
    progress=[]
    voice=singing.separate(x,progress.append,infer=identity)
    assert voice.shape==(len(t),)
    # DC removal affects the abrupt ends for up to one STFT window.
    diff=abs(voice-x.mean(axis=0))
    assert diff.mean()<.0001
    assert diff[singing.FFT:-singing.FFT].max()<.001
    assert len(progress)>=3 and progress[-1]==1 and progress==sorted(progress)
    assert not np.any(singing.separate(np.zeros((2,SR),dtype='f'),lambda _:None,infer=identity))


def test_singing_model_finds_notes_and_preserves_rests():
    import singing
    if not (singing.GAME/'encoder.onnx').exists():
        pytest.skip('requires local GAME weights')
    y=synth([(0,1),(60,1),(62,1),(64,1),(0,1),(67,1),(0,1)])
    notes=singing.transcribe(y,lambda _:None)
    assert [round(p) for a,b,p in notes]==[60,62,64,67]
    assert notes==singing.transcribe(y,lambda _:None)
    assert notes[0][0]==pytest.approx(.5,abs=.11)
    assert notes[-1][0]==pytest.approx(2.5,abs=.11)
    assert all(a<b<=len(y)/SR for a,b,_ in notes)
    assert all(b<=c for (_,b,_),(c,_,_) in zip(notes,notes[1:]))


def test_phrase_slicing_is_contiguous_and_uses_silences():
    import singing
    y=np.full(4100*441,.3,dtype='f')
    y[1360*441:1390*441]=0
    y[2660*441:2690*441]=0
    edges=singing.phrase_edges(y)
    assert edges[0]==0 and edges[-1]==len(y)
    assert all(0<sz<=SR*20 for sz in np.diff(edges))
    assert all(y[e]==0 for e in edges[1:-1])


def test_model_prefers_coreml_for_separation_and_supports_cpu(monkeypatch):
    import singing
    monkeypatch.setattr(singing.ort,'get_available_providers',lambda:['CPUExecutionProvider','CoreMLExecutionProvider'])
    assert singing.providers(singing.MDX)[0][0]=='CoreMLExecutionProvider'
    assert singing.providers(singing.GAME/'encoder.onnx')==['CPUExecutionProvider']
    monkeypatch.setattr(singing.ort,'get_available_providers',lambda:['CPUExecutionProvider'])
    assert singing.providers(singing.MDX)==['CPUExecutionProvider']


def test_transcription_restarts_stochastic_decoder_for_each_song():
    import singing
    if not (singing.GAME/'segmenter.onnx').exists():
        pytest.skip('requires local GAME weights')
    a=singing.decoder()
    b=singing.decoder()
    assert a is not b


def test_uncertain_notes_use_scale_and_short_octave_blips_do_not_add_attacks():
    import music
    melody=[60,62,64,65,67,69,71]*3+[60.6,64,61,65]
    notes=[[a/2,(a+1)/2,p] for a,p in enumerate(melody)]
    assert [p for _,_,p in music.refine_singing(notes)][-4:]==[60,64,61,65]
    # Keep two distinct syllables even when a pitch glitch occurs between them.
    parts=[[0,.22,64],[.22,.3,76],[.3,.52,64],[.52,.58,64],[.58,.81,67]]
    assert music.refine_singing(parts)==[[0,.3,64],[.3,.58,64],[.58,.81,67]]
