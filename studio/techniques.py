"""Conservative guitar articulations from a fretted score and its audio.

A technique belongs to the source of a same-string transition. A let-ring
mark instead describes sustain across a different string's attack. Both are
estimates, since a microphone cannot identify which hand excited a string.
"""
from bisect import bisect_right

import numpy as np

from .transcribe import RATE, _decode


def valid_link(source: dict, target: dict, technique: str) -> bool:
    """Check a link to the next note on this string, including its tick boundary."""
    if (source['string'] != target['string'] or source['ticks'] <= 0
            or source['tick'] + source['ticks'] != target['tick']):
        return False
    a, b = source['fret'], target['fret']
    if a == b or min(a, b) < 0 or max(a, b) > 24 or b-a != target['midi']-source['midi']:
        return False
    if technique == 'slide':
        return min(a, b) > 0
    if technique == 'hammer':
        return 0 < b - a <= 5 or a == 0
    if technique == 'pull':
        return 0 < a - b <= 5 or b == 0
    return False


def _frequency(midi):
    return 440 * 2**((midi - 69) / 12)


def _paired(notes):
    """Find repeated short, accented pairs on the same pulse.

    A strong-to-weak pair repeated at least twice is a possible ornament.
    Treat the return to its first pitch as a fresh attack. Audio checks still
    decide whether the second note is played legato.
    """
    beats = {}
    for n in notes:
        if n['tick'] not in beats or n['midi'] < beats[n['tick']]['midi']:
            beats[n['tick']] = n
    result = {}
    for tick, a in beats.items():
        for step in (120, 240):
            if tick % (2*step):
                continue
            b, c, d = (beats.get(tick+i*step) for i in (1, 2, 3))
            if not (b and c and d and a['midi'] == c['midi'] and b['midi'] == d['midi']
                    and 0 < abs(a['midi']-b['midi']) <= 4):
                continue
            gaps = [b['time']-a['time'], c['time']-b['time'], d['time']-c['time']]
            if min(gaps) <= 0 or max(gaps) > min(.34, 1.4*min(gaps)):
                continue
            for first, second in ((a, b), (c, d)):
                if first['string'] == second['string']:
                    result[first['tick'], first['string']] = step
                    result[second['tick'], second['string']] = -step
    return result


def _windows(audio, centers, length):
    """Sub-second analysis only, to bound memory even on long recordings."""
    index = np.rint(np.asarray(centers) * RATE).astype(int)[:, None]
    return audio[(index + np.arange(length) - length//2).clip(0, len(audio)-1)]


def _pitch_path(audio, time, a, b):
    """Follow the strongest harmonic series across the expected pitch change.

    A moving pitch must spend time *between* frets. Looking only at note
    intervals would put slides on ordinary position shifts and picked scales.
    """
    offsets = np.arange(-30, 16) * .006
    low, high = sorted((a, b))
    length = int(RATE * np.clip(6 / _frequency(low), .033, .055))
    wave = _windows(audio, time + offsets, length) * np.hanning(length)
    spectrum = abs(np.fft.rfft(wave, n=2048))**2
    pitches = np.arange(low-1., high+1.01, .125)
    # Leave a bin either side for interpolation even at the 24th fret.
    harmonics = min(8, int((RATE/2-RATE/2048) / _frequency(pitches[-1])))
    bins = _frequency(pitches[:, None]) * np.arange(1, harmonics+1) * (2048 / RATE)
    # Quadratic peak interpolation resolves pitches between FFT bins, notably
    # on the low strings where a semitone can be only five Hz.
    idx = np.rint(bins).astype(int)
    frac = bins - idx
    mid = spectrum[:, idx]
    left, right = spectrum[:, idx-1], spectrum[:, idx+1]
    energy = (mid + .5*frac*(right-left + frac*(right+left-2*mid))).sum(axis=2)
    contour = pitches[energy.argmax(axis=1)]
    # Fraction of frame energy explained by the harmonic series (Hann ENBW).
    quality = energy.max(axis=1) * (1.5*2048/length) / (spectrum.sum(axis=1)+1e-12)
    return offsets, contour, quality


def _motion(audio, source, target):
    a, b = source['midi'], target['midi']
    t, pitch, quality = _pitch_path(audio, target['time'], a, b)
    reliable = quality > .36
    delta = target['time'] - source['time']
    before = reliable & (t > -delta+.019) & (t <= -.018) & (abs(pitch-a) <= .52)
    tail = (t >= .018) & (t <= min(.084, target['end']-target['time']))
    after = reliable & tail & (abs(pitch-b) <= .45)
    if before.sum() < 3 or after.sum() < 3:
        return None
    # Exclude a momentary interpolation through a third pitch caused by
    # the analysis window straddling two stationary notes.
    direction = np.sign(b-a)
    progress = direction*(pitch-a)
    start = np.flatnonzero(before)[-1]
    end = np.flatnonzero(after)[0]
    center = progress[start+1:end]
    inside = (center > .55) & (center < abs(b-a)-.55) & reliable[start+1:end]
    if (abs(b-a) >= 2 and inside.sum() >= (7 if min(a, b) < 52 else 5) and inside.mean() > .57
            and np.median(quality[start+1:end]) > .57
            and np.sum(np.maximum(0., -np.diff(center))) <= .7
            and np.max(np.diff(progress[start:end+1])) <= max(1.25, abs(b-a)*.55)):
        return 'slide'
    if t[start] < -.048 or t[end] > .054:
        return None
    if after.sum() < .73*tail.sum() or after[tail][-3:].sum() < 2:
        return None  # A passing fret or vibrato, not an established new pitch.
    return 'hammer' if b > a else 'pull'


def _attack(audio, time):
    """Return short-time level, high-frequency pick noise and attack envelope."""
    length = round(.014*RATE)
    wave = _windows(audio, time + np.arange(-16, 17)*.004, length)
    power = abs(np.fft.rfft(wave*np.hanning(length)))**2
    level = 10*np.log10(1e-12 + power.sum(axis=1))
    treble = round(4650*length/RATE)
    noise = 10*np.log10(1e-12 + power[:, treble:].sum(axis=1))
    body = np.median(level[-8:])
    zone = slice(6, -6)
    return (body, np.median(level[:8]), level[zone].min(),
            np.diff(level[zone]).max(), noise[zone].max()-body,
            noise[zone].max()-max(np.median(noise[:7]), np.median(noise[-7:])))


def _legato(audio, source, target, paired):
    body, pre, floor, rise, noise, burst = _attack(audio, target['time'])
    initial, _, _, _, pick, _ = _attack(audio, source['time'])
    # A hammer or pull retains vibration up to the change. A mute, sudden
    # restart or a burst of treble from another pick stroke argues against it.
    dip = min(pre, body)-floor
    if paired:
        # A separated stem may suppress pick noise overall. Require an
        # especially quiet target and no sharp mute between repeated notes.
        return (noise < -38 and burst < 8.5 and rise < 4.3 and dip < 4
                and abs(body-pre) < 9 and (noise < pick-2 or noise < -42 or rise < 2.3))
    if (dip > 3 or rise > 2.65 or not -13 < body-pre < 9
            or body-initial > 6 or (burst > 6 and noise > -45)):
        return False
    # Clean, nearly unbroken envelopes are particularly strong evidence of
    # legato. Allow a loud pull-off only with a smooth, low-noise transition.
    if rise < .75 and dip < 1 and noise < -24:
        return True
    if noise > -26:
        return False
    if body > initial+1:
        return dip < 1.5 and rise < 1.9 and noise < pick-3
    return (noise < pick-2.5 or (noise < -39 and rise < 2.3 and dip < 2
            and (body < initial-1 or burst < 1.5)))


def _ringing(audio, note, attack):
    """Confirm the original pitch both before and well after a later pluck."""
    start, end = note['time'], note['end']
    centers = [min(start+.08, attack-.025), attack+.085, min(end-.045, attack+.19)]
    length = round(.10*RATE)
    wave = _windows(audio, np.array(centers), length) * np.hanning(length)
    spectrum = abs(np.fft.rfft(wave, n=4096))**2
    fundamental = _frequency(note['midi']) * (4096/RATE)
    bins = np.rint(fundamental*np.array([1, 2, 3])).astype(int)
    partials = spectrum[:, bins-1] + spectrum[:, bins] + spectrum[:, bins+1]
    power = partials.sum(axis=1)
    # Exclude adjacent semitones exciting the same broad FFT bin.
    f = bins[0]
    local = spectrum[:, f-3:f+4]
    peak = local.argmax(axis=1) + f-3
    return (np.all(abs(peak-fundamental) < max(1.05, fundamental*.023))
            and power.min() > power[0]*.018
            and np.all(power > .022*spectrum.sum(axis=1))
            and np.all(partials[:, 0] > .003*spectrum.sum(axis=1)))


def annotate(notes: list[dict], audio_path, bpm: float, *, continuous=False) -> None:
    """Add confident articulations in place without changing recorded seconds."""
    if not notes or (len(notes)<2 and not continuous):
        return
    audio = _decode(str(audio_path), allow_silence=True)
    if continuous:
        from .expressions import detect
        detect(notes, audio)
    ordered = sorted(notes, key=lambda n: n['time'])
    times = [n['time'] for n in ordered]
    pairs = _paired(ordered)
    prior = {}
    for i, n in enumerate(ordered):
        t = n['time']
        j = bisect_right(times, t+.085)
        if (j < len(ordered) and n.get('confidence', 1) >= .48
                and n['end']-t >= max(.44, 39/bpm)
                and n['end']-times[j] >= .18 and ordered[j]['string'] != n['string']
                and n['tick'] < ordered[j]['tick'] < n['tick']+n['ticks']
                and _ringing(audio, n, times[j])):
            n['letRing'] = True

        prev = prior.get(n['string'])
        prior[n['string']] = n
        if not prev or prev.get('technique') in ('bend','vibrato') or n['fret'] == prev['fret']:
            continue
        length = n['tick'] - prev['tick']
        pair = pairs.get((prev['tick'], prev['string']), 0)
        if pair < 0 or pairs.get((n['tick'], n['string']), 0) > 0:
            continue
        pair = pair == length
        if (length <= 0 or not 0 <= length-prev['ticks'] <= 120
                or not .065 <= t-prev['time'] <= .85 or t-prev['end'] > .105
                or min(n.get('confidence', 1), prev.get('confidence', 1)) < .39
                or abs(n['fret']-prev['fret']) > 12 or n['end']-t < .05
                or (not pair and (t-times[i-1] < .055 or (i+1 < len(times) and times[i+1]-t < .045)))):
            continue
        kind = _motion(audio, prev, n)
        if not kind or not valid_link(dict(prev, ticks=length), n, kind):
            continue
        if kind == 'slide':
            body, pre, floor, rise, _, _ = _attack(audio, t)
            if (min(n.get('confidence', 1), prev.get('confidence', 1)) < .48
                    or min(body, pre)-floor > 5 or rise > 4):
                continue
        elif (t-prev['end'] > .042 or t-prev['time'] > .51
              or abs(n['fret']-prev['fret']) > 5 or not _legato(audio, prev, n, pair)):
            continue
        prev['technique'] = kind
        prev['ticks'] = length
