"""Local six-source separation and two-voice stereo guitar decomposition."""
from functools import lru_cache
from importlib.util import find_spec
import hashlib
import io
from pathlib import Path
import subprocess

import numpy as np
from scipy import signal
from scipy.io import wavfile
from scipy.ndimage import gaussian_filter1d

from .spatial import _masks

RATE = 44100
MODEL = Path(__file__).resolve().parents[1] / 'models/demucs/5c90dfd2-34c22ccb.th'
DIGEST = '34c22ccb381c6f9fdbf324f04e1e2fe21aaaf293f5ded163a162697ff9a02ddd'
PARTS = ('guitar1', 'guitar2', 'bass', 'drums', 'keys')


def band_available():
    return MODEL.is_file() and all(find_spec(pkg) is not None for pkg in ('demucs', 'torch', 'torchaudio'))


@lru_cache(maxsize=1)
def _model():
    import torch
    from demucs.states import load_model
    if not MODEL.exists():
        raise ValueError('The band model is missing. Run deploy.py install to restore it.')
    blob = MODEL.read_bytes()
    # Demucs 4 checkpoints include Python classes. Only unpack the exact release file.
    if hashlib.sha256(blob).hexdigest() != DIGEST:
        raise ValueError('The band model failed its checksum. Run deploy.py install to restore it.')
    torch.set_num_threads(6)
    model = load_model(torch.load(io.BytesIO(blob), map_location='cpu', weights_only=False))
    return model.eval()


def _demix(mix, progress, *, include_vocals=False):
    """Overlap-add at native segment size. Return just the required sources."""
    import torch
    from demucs.apply import apply_model
    model = _model()
    names = ['guitar', 'piano', 'drums', 'bass', 'other']
    if include_vocals:
        names.append('vocals')
    ids = [model.sources.index(n) for n in names]
    mono = mix.mean(axis=0)
    level = mono.std()
    if level < 1e-5:
        raise ValueError('The mix is silent. Choose an audio track with audible instruments.')
    data = torch.from_numpy((mix - mono.mean()) / level)[None]
    length = mix.shape[-1]
    n = int(float(model.segment) * RATE)
    stride = n * 3 // 4
    fade = np.linspace(0, 1, n-stride+2, dtype=np.float32)[1:-1]
    out = np.zeros((len(names), 2, length), dtype='f')
    device = 'mps' if torch.backends.mps.is_available() else 'cpu'
    for start in range(0, length, stride):
        stop = min(start+n, length)
        clip = data[..., start:stop]
        def run(dev):
            with torch.no_grad():
                result = apply_model(model.to(dev), clip, split=False, shifts=0, device=dev)
                return result[0, ids].cpu().numpy()
        try:
            chunk = run(device)
        except (RuntimeError, NotImplementedError):
            if device == 'cpu':
                raise
            device = 'cpu'
            chunk = run(device)
        chunk *= level
        if start:
            chunk[..., :len(fade)] *= fade
        if stop < length:
            chunk[..., -len(fade):] *= fade[::-1]
        out[..., start:stop] += chunk
        progress(.02 + .85 * stop / length, 'Separating the instruments')
        if stop == length:
            break
    return dict(zip(names, out))


def _pan(spectrum):
    a, b = np.abs(spectrum)
    return (b-a) / (a+b+1.e-10), a+b


def _spectra(stereo):
    return signal.stft(stereo, fs=RATE, nperseg=4096, noverlap=3072)[2]


def _centers(stereo):
    """Infer two pan positions on the loud harmonic bins, even if one is centered."""
    hist = np.zeros(201)
    for start in range(0, stereo.shape[1], RATE*16):
        spec = _spectra(stereo[:,start:start+RATE*5]) if stereo.shape[1]-start>=4096 else None
        if spec is None:
            continue
        pan, energy = _pan(spec[:, 7:420])
        hist += np.bincount(np.rint((pan+1)*100).astype(int).ravel(),
                            weights=(energy**1.45).ravel(), minlength=201)
    if hist.sum() < 1.e-8:
        return None
    hist = gaussian_filter1d(hist, 2.)
    xx = np.linspace(-1,1,201)
    centers = xx[np.searchsorted(hist.cumsum(), hist.sum()*np.array([.19,.81]))]
    for _ in range(15):
        left = xx <= centers.mean()
        if min(hist[left].sum(),hist[~left].sum()) < .1*hist.sum():
            return None
        centers = np.array([np.average(xx[k], weights=hist[k]) for k in (left,~left)])
    # Two clusters always exist for an uneven pan distribution, even for
    # just one instrument. Require substantial width and a valley between
    # peaks before treating them as candidates for separate guitar parts.
    if centers[1]-centers[0] < .40:
        return None
    left, right = [int(round((c+1)*100)) for c in centers]
    valley = hist[(left+right)//2-3:(left+right)//2+4].mean()
    peaks = [max(0, i-10) + np.argmax(hist[max(0, i-10):i+11]) for i in (left, right)]
    if valley > hist[peaks].min()*.60:
        return None
    # Reflections pull averages toward the middle. Anchor the stereo
    # inversion to the nearest direct-sound peak of each accepted cluster.
    modes = xx[peaks]
    return modes if modes[1]-modes[0] >= .40 else centers


def _left_guitar(spectrum, centers):
    """Estimate the left part, including partials shared by both guitars."""
    mask = _masks(spectrum, centers, RATE, 4096)[0]
    mid = spectrum.mean(axis=0)
    first = mid * mask
    # A magnitude mask cannot resolve two guitars playing a shared harmonic.
    # With amplitude pans p and q, side = p*first + q*second. Correct the
    # masked estimate using that phase information when both parts sound.
    # The correction vanishes for a solo and stays bounded for narrow pans.
    a, b = gaussian_filter1d([(abs(part)**2).sum(axis=0)
                             for part in (first, mid-first)], 3.)
    overlap = np.sqrt(a*b) / (a+b+1.e-12)
    side = (spectrum[1] - spectrum[0]) * .5
    p, q = centers.astype('f')
    return first + overlap * (q*mid - side - (q-p)*first)


def _split_guitars(stereo, progress):
    centers = _centers(stereo)
    mono = stereo.mean(axis=0)
    if centers is None:
        return mono, None, None
    first = np.zeros_like(mono)
    # Align blocks to the STFT hop. Keep the smoothing context on each side.
    step = 1024*round(12*RATE/1024)
    margin = 1024*round(.6*RATE/1024)
    for i in range(0,len(mono),step):
        start, end = max(i-margin,0), min(i+step+margin,len(mono))
        s = _spectra(stereo[:,start:end])
        partial = signal.istft(_left_guitar(s, centers), fs=RATE, nperseg=4096, noverlap=3072)[1]
        count = min(step,len(mono)-i)
        first[i:i+count] = partial[i-start:i-start+count]
        progress(.88 + .1*(i+count)/len(mono), 'Locating the two guitars in stereo')
    return first, mono-first, centers.tolist()


def separate(path, folder, progress, *, lineup="band"):
    progress(0, 'Loading the local band model')
    audio = subprocess.check_output(['ffmpeg','-v','error','-nostdin','-i',str(path),'-vn',
                                     '-ac','2','-ar',str(RATE),'-f','f32le','pipe:1'])
    stems = _demix(np.frombuffer(audio, '<f4').reshape(-1,2).T, progress)
    folder.mkdir(exist_ok=True)
    if lineup in ('band','three'):
        # Keep the stereo guitar bus for marker-assisted attribution. Do not
        # try to recover the channel image from mono practice tracks.
        wavfile.write(folder/'bus.wav', RATE, (stems['guitar'].T.clip(-1.,1.)*32767).round().astype('<i2'))
        if lineup == 'three':
            from .spatial import estimate_centers, split_bus
            bus = folder/'bus.wav'
            centers = estimate_centers(bus)
            if len(centers) != 3:
                centers = [0.]
            paths = {}
            split = split_bus(bus, folder, lambda f,m: progress(.87+.11*f,m), centers=centers)
            for i,path in enumerate(split,1):
                paths[f'guitar{i}'] = path.replace(folder/f'guitar{i}.wav')
            for key in ('bass','drums'):
                paths[key] = folder/(key+'.wav')
                wavfile.write(paths[key], RATE, (stems[key].T.clip(-1.,1.)*32767).round().astype('<i2'))
            progress(1., 'Instrument tracks ready')
            return paths, centers if len(centers)==3 else None
        g1, g2, positions = _split_guitars(stems['guitar'], progress)
    else:
        # Keep one unmasked guitar stem for single-guitar recordings.
        g1, g2, positions = stems['guitar'].mean(axis=0), None, None
    # Electric keys may be assigned to Demucs' residual rather than acoustic piano.
    keys = None if lineup == 'trio' else stems['piano'] + .75*stems['other']
    paths = {}
    for name, sound in zip(PARTS, (g1,g2,stems['bass'],stems['drums'],keys)):
        if sound is None:
            continue
        dest = folder / (name+'.wav')
        wavfile.write(dest, RATE, (sound.T.clip(-1.,1.)*32767).round().astype('<i2'))
        paths[name] = dest
    progress(1, 'Instrument tracks ready')
    return paths, positions


def resolve_guitar_audio(song, stems, pan):
    """Keep playback files and written parts paired after voice assignment."""
    song['pan'] = pan
    if 'guitar2' not in stems:
        return
    first, second = song['tracks'][:2]
    # Put the guitar that enters first on the main practice tab.
    if second['notes'] and (not first['notes'] or second['notes'][0]['time']+.25 < first['notes'][0]['time']):
        first['notes'],second['notes'] = second['notes'],first['notes']
        song['notes'] = first['notes']
        song['pan'] = pan[::-1]
        a,b = stems['guitar1'],stems['guitar2']
        temp = a.with_suffix('.tmp')
        a.replace(temp)
        b.replace(a)
        temp.replace(b)
