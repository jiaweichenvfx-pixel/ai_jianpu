from pathlib import Path
import importlib.util
import numpy as np
import pytest

SR = 44100

def synth(notes, bpm=120, sr=SR):
    chunks = []
    for midi, beats in notes:
        t = np.arange(round(sr * 60 / bpm * beats)) / sr
        f = 440 * 2 ** ((midi - 69) / 12)
        gate = np.clip(np.minimum(t, t[-1] - t - .038) * 90, 0, 1)
        samples = np.sin(2*np.pi*f*t) + .23*np.sin(4*np.pi*f*t)
        chunks.append(.6 * gate * samples if midi else t * 0)
    return np.concatenate(chunks).astype('float32')

@pytest.fixture
def music():
    assert importlib.util.find_spec("music"), "The local transcription engine must be installed"
    import music
    return music

def test_melody_timing_rests_and_repeat(music):
    pattern = [(60,1),(60,1),(67,1),(67,1),(69,1),(69,1),(67,2),
               (0,1),(65,1),(64,.5),(62,.5),(60,1)]
    song = music.analyze(synth(pattern))
    assert [n[2] for n in song['notes']] == [n for n,_ in pattern if n]
    assert abs(song['bpm']-120) <= 1
    assert song['key'] == 0
    assert song['offset'] == pytest.approx(0, abs=.04)
    assert song['notes'][6][1] == pytest.approx(4, abs=.09)
    assert song['notes'][7][0] == pytest.approx(4.5, abs=.05)
    assert len(song['peaks']) >= 400

def test_triad_in_other_key_and_leading_silence(music):
    song = music.analyze(synth([(0,.5),(62,1),(66,1),(69,1),(74,1),(71,1),(69,1),(66,1),(62,1)],96),'melody')
    assert [n[2] for n in song['notes']] == [62,66,69,74,71,69,66,62]
    assert song['key']==2
    assert song['bpm']==pytest.approx(96,abs=1.0)
    assert song['notes'][0][0]==pytest.approx(.3125,abs=.04)

def test_invalid_input(music, tmp_path):
    with pytest.raises(ValueError, match="音"):
        music.analyze(np.zeros(2*SR, dtype='float32'))
    bad=tmp_path/'input.bin'
    bad.write_bytes(b'not an audio file')
    with pytest.raises(ValueError, match="音"):
        music.decode(bad)

def test_vocal_model(music):
    # A glissando-free harmonic tone should produce a finite pitch per 10 ms.
    y = synth([(69,4)])
    midi = music.vocal_pitch(y, lambda *args: None)
    assert len(midi) == pytest.approx(200, abs=2)
    assert np.isfinite(midi).all()

def test_sample(music):
    sample, audio = music.demo()
    assert 0 < len(sample['notes']) and sample['title'] == '茉莉花'
    assert sample['notes'][-1][1] <= len(audio)/SR
    assert len(audio)>SR*20

def test_arranged_eighth_notes(music):
    ref, y=music.demo()
    result=music.analyze(y)
    assert result['bpm']==pytest.approx(ref['bpm'],abs=.4)
    assert result['mode']=='melody'
    assert [n[2] for n in result['notes'][:12]]==[n[2] for n in ref['notes'][:12]]

def test_stable_beat_after_sparse_intro(music, monkeypatch):
    # The tracker misses every third pulse in a sparse introduction.
    beats=np.delete(np.arange(140)*60/128,np.arange(1,32,3))
    monkeypatch.setattr(music.es,'RhythmExtractor2013',lambda **kw:lambda y:(118,beats))
    # Include syncopated syllables that do not all fall on the pulse.
    notes=[(a,a+.17,60) for a in np.arange(32,139)*60/128+np.sin(np.arange(107))*.12]
    bpm,_=music.rhythm(np.zeros(5*SR,dtype='f'),notes)
    assert bpm==pytest.approx(128,abs=.1)

def test_repeated_vocal_note_over_sustained_bass(music,monkeypatch):
    t=np.arange(SR*2)/SR
    voice=np.sin(2*np.pi*440*t)*.32
    voice[np.abs(t-1)<.046]=0
    mix=(voice+.55*np.sin(2*np.pi*130.8*t)).astype('f')
    monkeypatch.setattr(music,'vocal_pitch',lambda y,update:np.full(200,69.))
    notes=music.analyze(mix,'vocal')['notes']
    assert [n[2] for n in notes]==[69,69]
    assert notes[1][0]==pytest.approx(1,abs=.04)

def test_backing_pulses_do_not_split_sustained_vocal(music,monkeypatch):
    t=np.arange(SR*2)/SR
    bass=.75*np.sin(2*np.pi*130.8*t)*(t%.5<.41)
    mix=(.25*np.sin(2*np.pi*440*t)+bass).astype('f')
    monkeypatch.setattr(music,'vocal_pitch',lambda y,update:np.full(200,69.))
    notes=music.analyze(mix,'vocal')['notes']
    assert [n[2] for n in notes]==[69]

def test_sustained_vibrato_is_not_a_run_of_repeated_notes(music,monkeypatch):
    t=np.arange(SR*2)/SR
    pitches=72+.72*np.sin(2*np.pi*6*t)
    phase=np.cumsum(2*np.pi*440*2**((pitches-69)/12)/SR)
    voice=(np.sin(phase)+np.sin(3*phase)+np.sin(4*phase)).astype('f')
    monkeypatch.setattr(music,'vocal_pitch',lambda y,update:pitches[::441])
    assert [n[2] for n in music.analyze(voice,'vocal')['notes']]==[72]

def test_tonal_context_for_uncertain_singing_keeps_clear_accidentals(music,monkeypatch):
    melody=[60,62,64,65,67,69,71]*3+[60.55,64,61,65]
    # The first uncertain C is sharp by 55 cents. The later C sharp is deliberate.
    pitch=np.repeat(melody,50)
    y=synth([(note,1) for note in melody])
    monkeypatch.setattr(music,'vocal_pitch',lambda y,update:pitch)
    assert [n[2] for n in music.analyze(y,'vocal')['notes']][-4:]==[60,64,61,65]

def test_decoder_only_reads_selected_file(music, tmp_path):
    payload = tmp_path/'legit.wav'
    wave = synth([(60,2)])
    music.encode(wave, payload)
    assert len(music.decode(payload)) == len(wave)
    playlist = tmp_path/'nested'
    playlist.write_text("ffconcat version 1.0\nfile legit.wav\n")
    with pytest.raises(ValueError, match='音频'):
        music.decode(playlist)
