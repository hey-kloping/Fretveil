"""Recover spatially distinct guitar parts from an isolated stereo guitar bus.

Positions are amplitude pan, (right-left)/(right+left). The outputs follow
the mix from left to right. They are spatial estimates, not player identities.
"""
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.io import wavfile
from scipy.ndimage import gaussian_filter, gaussian_filter1d, uniform_filter


def _image(spectrum):
    """Local stereo balance and in-phase energy around each time/frequency bin."""
    def local(x):
        return uniform_filter(x, size=(3, 3))

    left, right = spectrum
    a, b = [np.sqrt(np.maximum(0, local(abs(z)**2))) for z in (left, right)]
    cross = local((right*left.conj()).real)
    coherence = np.clip(cross/(a*b+1.e-14), -1., 1.)
    return (b-a)/(a+b+1.e-10), a+b, coherence


def _spectra(samples, size):
    return signal.stft(samples.T, nperseg=size, noverlap=3*size//4)[2]


def _normalized(samples):
    if samples.dtype.kind == 'i':
        return samples.astype('f')/float(-np.iinfo(samples.dtype).min)
    return samples.astype('f')


def _estimate(raw, rate, size):
    """Detect recurrent direct-sound modes, reducing the bias of loud solos."""
    windows = []
    freq = np.fft.rfftfreq(size, 1/rate)
    band = (freq >= 400) & (freq < 3000)
    for i in range(0, len(raw)-size+1, rate*4):
        clip = _normalized(raw[i:i+rate*4])
        pan, level, phase = _image(_spectra(clip, size)[:, band])
        # A hard-panned partial has no opposing signal to compare phases
        # against. A channel level difference over 36 dB suffices there.
        phase = np.where(abs(pan) > .97, 1., phase)
        direct = level**1.4 * np.clip((phase-.80)/.18, 0, 1)
        piece = np.bincount(np.rint(100+100*pan).astype(int).ravel(),
                            weights=direct.ravel(), minlength=201)[:201]
        if piece.sum() > 1.e-4:
            windows.append(gaussian_filter1d(piece, 3.))
    if not windows:
        return [0.]
    pooled = np.asarray(windows)
    # A player may only take the foreground for a few bars. Compare their
    # local peaks to each window's own maximum, without amplifying silence.
    strength = pooled / np.maximum(pooled.max(axis=1, keepdims=True), .05*pooled.max())
    hist = (strength**2).sum(axis=0)
    peaks, meta = signal.find_peaks(np.pad(hist, 1), distance=26,
                                    prominence=.035*hist.max(), height=.075*hist.max())
    strongest = np.argsort(-meta['peak_heights'])[:3]
    return sorted((int(peaks[i])-101)/100 for i in strongest) or [0.]


def estimate_centers(bus_path):
    """Return up to three supported directions. Mono or silence stays unsplit."""
    rate, raw = wavfile.read(bus_path, mmap=True)
    if raw.ndim != 2 or raw.shape[1] != 2:
        return [0.]
    return _estimate(raw, rate, 4096 if rate >= 32000 else 2048)


def _masks(spectrum, positions, rate, size):
    """Complementary masks with a locally estimated prior on which parts sound."""
    pan, energy, phase = _image(spectrum)
    freq = np.fft.rfftfreq(size, 1/rate)
    # High bands are often joint-stereo coded. Isolated, in-phase midrange
    # partials are more trustworthy for tracking the individual instruments.
    if max(abs(c) for c in positions) > .95:
        # Allow some leakage into the quiet side at overlapping partials.
        phase = np.maximum(phase, np.clip((abs(pan)-.55)/.30, 0, 1))
    evidence = (freq >= 170) & (freq < 3000)
    weight = energy[evidence]**1.45 * np.clip((phase[evidence]-.73)/.23, 0, 1)
    trust = np.clip((phase-.25)/.68, 0, 1)
    trust *= np.clip((5400-freq[:, None])/2500, .03, 1)
    positions = np.asarray(positions)
    spacing = np.diff(positions)
    widths = np.minimum(np.r_[spacing[0], spacing], np.r_[spacing, spacing[-1]])
    activity, scores = [], []
    for center, width in zip(positions, widths):
        sigma = np.float32(np.clip(.26*width, .068, .165))
        distance = ((pan-np.float32(center))/sigma)**2
        vote = (weight*np.exp(-.5*distance[evidence])).sum(axis=0)
        activity.append(gaussian_filter1d(vote, .105*rate/(size//4)))
        scores.append(-.5*distance*trust)
    activity = np.asarray(activity)
    prior = np.log((activity + 1.e-10)/(activity.max(axis=0)+1.e-10)+.002)
    scores = np.asarray(scores)
    scores += prior[:, None, :]*(1.65-.98*trust)
    masks = np.exp(scores-scores.max(axis=0))
    masks /= masks.sum(axis=0)
    # A neighboring harmonic peak has a more reliable pan than its sidelobes.
    norm = gaussian_filter(energy, (.67, .95)) + 1.e-10
    for k, mask in enumerate(masks):
        masks[k] = gaussian_filter(mask*energy, (.67, .95))/norm
    return masks


def split_bus(bus_path, folder, progress, *, centers=None):
    """Write synchronized mono practice stems and return their paths left to right."""
    rate, raw = wavfile.read(bus_path, mmap=True)
    size = 4096 if rate >= 32000 else 2048
    mono = raw.ndim == 1 or raw.shape[1] == 1
    if centers is None:
        centers = [0.] if mono else _estimate(raw, rate, size)
    centers = sorted(float(c) for c in centers)
    if (not 1 <= len(centers) <= 3 or not all(-1 <= c <= 1 for c in centers)
            or any(b-a < .10 for a, b in zip(centers, centers[1:]))):
        raise ValueError('Choose one to three distinct pan positions between -1 and 1.')
    if len(centers) > 1 and (mono or raw.shape[1] != 2):
        raise ValueError('Separating guitar positions requires a stereo guitar recording.')
    names = {1: ('center',), 2: ('left', 'right'), 3: ('left', 'center', 'right')}
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    files = [folder/(name+'.wav') for name in names[len(centers)]]
    if len(files) == 1:
        x = _normalized(raw)
        x = x if x.ndim == 1 else x.mean(axis=1)
        wavfile.write(files[0], rate, np.rint(x.clip(-1, 1)*32767).astype('<i2'))
        progress(1., 'One guitar position found')
        return files
    out = np.empty((len(files), len(raw)), dtype='<i2')
    hop = size//4
    step = hop*round(12*rate/hop)
    margin = hop*round(.6*rate/hop)
    for offset in range(0, len(raw), step):
        a, b = max(0, offset-margin), min(offset+step+margin, len(raw))
        clip = _normalized(raw[a:b])
        if len(clip) < size:
            clip = np.pad(clip, ((0, size-len(clip)), (0, 0)))
        spec = _spectra(clip, size)
        masks = _masks(spec, centers, rate, size)
        mid = spec.mean(axis=0)
        count = min(step, len(raw)-offset)
        sel = slice(offset-a, offset-a+count)
        target = slice(offset, offset+count)
        # Assign the last channel the residual so stems sum to the original
        # downmix, including room reflections and fractional sample values.
        residual = np.rint(clip[sel].mean(axis=1)*32768).astype('i4')
        for k, mask in enumerate(masks[:-1]):
            audio = signal.istft(mid*mask, nperseg=size, noverlap=3*hop)[1][sel]
            part = np.rint(audio*32768).clip(-32768, 32767).astype('i4')
            out[k, target] = part
            residual -= part
        out[-1, target] = residual.clip(-32768, 32767)
        progress((offset+count)/len(raw), 'Following guitar positions in stereo')
    for path, data in zip(files, out):
        wavfile.write(path, rate, data)
    return files
