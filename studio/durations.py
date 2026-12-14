"""Refine guitar releases from the recording after assigning physical strings.

The audio end is continuous. The score end is quantized independently, since a
muted strum or a short gap between plucks need not imply a sixteenth rest.
"""
from bisect import bisect_right
from collections import Counter

import numpy as np
from scipy.fft import rfft

from .transcribe import RATE, _decode

HOP = round(.010*RATE)
SIZE = round(.08*RATE)
FFT = 2048
WINDOW = np.hanning(SIZE).astype('f')
STEP = HOP/RATE


def _spectrum(samples, start, stop):
    # A whole-song spectrogram is expensive. Analyse short overlapping blocks
    # and share the resulting FFTs between all simultaneous strings.
    begin = start*HOP-SIZE//2
    end = (stop-1)*HOP+SIZE//2
    clip = np.pad(samples[max(0, begin):end], (max(0, -begin), max(0, end-len(samples))))
    frames = np.lib.stride_tricks.sliding_window_view(clip, SIZE)[::HOP]
    return abs(rfft(frames*WINDOW, n=FFT))**2


def _energy(power, midi):
    """Track only resolved harmonics, independent of other strings' attacks."""
    f = 440 * 2**((midi-69)/12)
    bins = f*FFT/RATE*np.arange(1, 6)
    # Locate each local peak, interpolating between bins to distinguish
    # adjacent low frets. Allow normal tuning drift and finger vibrato.
    offsets = np.arange(-2, 3)
    indices = np.rint(bins).astype(int)[:, None] + offsets
    y = power[:, indices]
    maximum = y.argmax(axis=2)
    center = maximum.clip(1, 3)
    rows = np.arange(len(y))[:, None]
    col = np.arange(len(bins))
    a, b, c = (y[rows, col, center+shift] for shift in (-1, 0, 1))
    fraction = .5*(c-a) / np.maximum(2*b-a-c, 1e-15)
    near = abs(indices[col, center] + fraction - bins) < np.maximum(.30, bins*.032)
    peaks = np.where(near & (maximum == center), b, 0.)
    return peaks


def _release(power, total, n, start, held):
    peaks = _energy(power, n['midi'])
    # The attack establishes the partial balance of this particular note.
    # An unrelated higher string may later coincide with a single overtone.
    onset = slice(2, min(len(peaks), 12, max(6, round((n['end']-n['time'])/STEP))))
    reference = np.max(peaks[onset], axis=0)
    if reference.sum() < max(1e-10, .022*np.median(total[onset])):
        return None
    shared = np.minimum(peaks, reference)
    support = shared.sum(axis=1)
    if reference[0] > reference.sum()*.10:
        # Low strings can have a weak fundamental. A simultaneous odd and
        # even partial can still establish the pitch, unlike a lone octave.
        harmonics = np.minimum(shared[:, 1::2].sum(axis=1), shared[:, 2::2].sum(axis=1))
        fundamental = peaks[:, 0]*reference.sum()*5/reference[0]
        support = np.minimum(support, np.maximum(fundamental, 2*harmonics))
    # A lower string can keep exciting the fundamental after an upper note
    # stops. If their pitches coincide, require a surviving upper partial too.
    for other in held:
        if other['end'] <= n['time'] or other['midi'] >= n['midi']:
            continue
        ratio = 2**((n['midi']-other['midi'])/12)
        if abs(ratio-round(ratio)) < .02*ratio and reference[1:].sum() > .05*reference.sum():
            overtone = peaks[:, 1:].sum(axis=1)*reference.sum()/reference[1:].sum()
            support = np.minimum(support, 2*overtone)
    # Require energy above the recording floor and a minimum share of the
    # current mix. Brief dropouts are common during finger vibrato or crossing
    # attacks. Silence must persist before we declare the string released.
    elapsed = np.arange(len(peaks))*STEP
    extending = elapsed > n['end']-n['time']+.015
    floor = np.maximum(total*np.where(extending, .017, .004),
                       reference.sum()*np.where(extending, .050, .009))
    active = support > floor
    if active[onset].sum() < 3:
        return None
    gone = np.flatnonzero(np.convolve((~active).astype(int), np.ones(5, int), 'valid') >= 5)
    gone = gone[gone >= 5]
    if len(gone):
        i = gone[0]
        # A sudden stop leaves residual energy in the trailing half-window.
        # Place the release at the drop, before the room tail or FFT leakage.
        back = support[max(0, i-8):i]
        old = np.median(back[:4])
        weak = np.flatnonzero(back < .12*old)
        if len(weak) and weak[-1] == len(back)-1:
            i -= len(back)-weak[0]
        return (start+i+.25)*STEP
    return (start+len(power)-1)*STEP


def _tick(t, bpm, offset, beats):
    if beats is None or not len(beats):
        return (t-offset)*bpm*8
    i = bisect_right(beats, t)-1
    if i < 0:
        return (t-beats[0])*bpm*8
    if i+1 == len(beats):
        return i*480 + (t-beats[i])*bpm*8
    return 480*(i+(t-beats[i])/(beats[i+1]-beats[i]))


def refine(notes: list[dict], audio_path, bpm: float, offset: float, beats=None) -> None:
    """Update end and ticks, leaving onset, pitch and fingering intact."""
    if not notes:
        return
    samples = _decode(str(audio_path), allow_silence=True)
    duration = len(samples)/RATE
    upcoming, retriggers, fretted = {}, {}, {}
    limits = []
    ordered = sorted(notes, key=lambda n: n['time'])
    voices = Counter(n['tick'] for n in ordered)
    for n in reversed(ordered):
        stop, tick = duration, None
        candidates = [upcoming.get(n['string']), retriggers.get(n['midi'])]
        if n.get('fret'):
            candidates.extend(other for fret, other in fretted.items() if abs(n['fret']-fret) > 6)
            fretted[n['fret']] = n
        for other in candidates:
            if other and other['tick'] > n['tick'] and other['time'] < stop:
                stop, tick = other['time'], other['tick']
        limits.append((stop, tick))
        upcoming[n['string']] = n
        retriggers[n['midi']] = n
    first, last = 0, 0
    held = {}
    for n, (stop, tick) in zip(ordered, reversed(limits)):
        start = round(n['time']/STEP)
        limit = min(stop, max(n['end']+.8, n['time']+8.))
        finish = round(limit/STEP)+1
        if finish-start < 8:
            if stop > n['time']:
                n['end'] = min(n['end'], stop)
            if tick is not None:
                n['ticks'] = min(n['ticks'], tick-n['tick'])
            continue
        if finish > last:
            first, last = start, max(finish, min(start+1800, round(duration/STEP)+1))
            spectra = _spectrum(samples, first, last)
            total = spectra.sum(axis=1)
        section = slice(start-first, finish-first)
        end = _release(spectra[section], total[section], n, start, held.values())
        held[n['string']] = n
        if end is None:
            end = n['end']
        if stop-end < .023:
            end = stop
        old = n['end']
        n['end'] = round(float(min(stop, max(n['time']+.04, end))), 5)
        grid = _tick(n['end'], bpm, offset, beats)
        prev = _tick(old, bpm, offset, beats)
        # Muted chord attacks often end just short of a written beat. When
        # the original release estimate agrees to within a subdivision, use
        # it to resolve this ambiguity without extending the audio tail.
        if voices[n['tick']] > 1 and 0 < prev-grid < 90:
            grid = prev
        elif abs(grid % 120-60) < 10 and abs(prev-grid) < 60:
            # At a rounding boundary, a few milliseconds of FFT uncertainty
            # should not by themselves change a reasonably supported duration.
            grid = prev
        length = max(120, int(round(grid/120))*120-n['tick'])
        n['ticks'] = min(tick-n['tick'], length) if tick is not None else length
