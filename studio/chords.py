"""Estimate a beat-aligned concert-pitch chord progression for a local recording."""
from pathlib import Path
import subprocess

import numpy as np
from scipy.fft import rfft
from scipy.ndimage import gaussian_filter1d, maximum_filter1d

# Slider and Guitar Pro values are sounding MIDI pitches, including tuning and capo.
_SHARPS = "C C# D D# E F F# G G# A A# B".split()
_FLATS = "C Db D Eb E F Gb G Ab A Bb B".split()
_QUALITIES = {
    "": (4, 7), "m": (3, 7), "dim": (3, 6), "aug": (4, 8),
    "sus2": (2, 7), "sus4": (5, 7),
    "7": (4, 7, 10), "maj7": (4, 7, 11), "m7": (3, 7, 10),
    "dim7": (3, 6, 9), "m7b5": (3, 6, 10), "mMaj7": (3, 7, 11),
    "6": (4, 7, 9), "m6": (3, 7, 9), "7sus4": (5, 7, 10),
    "add9": (4, 7, 2), "madd9": (3, 7, 2),
    "9": (4, 7, 10, 2), "maj9": (4, 7, 11, 2), "m9": (3, 7, 10, 2),
    "7b9": (4, 7, 10, 1), "7#9": (4, 7, 10, 3), "9sus4": (5, 7, 10, 2),
    "m11": (3, 7, 10, 2, 5), "13": (4, 7, 10, 9), "maj7#11": (4, 7, 11, 6),
    "6/9": (4, 7, 9, 2), "maj13": (4, 7, 11, 9), "m6/9": (3, 7, 9, 2),
}
_LABELS = [(root, name) for root in range(12) for name in _QUALITIES]
_ROOTS = np.array([root for root, _ in _LABELS])
_MINOR_11 = [index for index, (_, quality) in enumerate(_LABELS) if quality == "m11"]
_MASK = np.zeros((len(_LABELS), 12), dtype=np.float32)
for _i, (_root, _name) in enumerate(_LABELS):
    _MASK[_i, (_root + np.array((0, *_QUALITIES[_name]))) % 12] = 1

_RATE = 8_000
_FFT = 4096
_WINDOW = 2400   # 300 ms for low notes
_MIN = 26
_MAX = 95


def _audio(paths, duration):
    """Decode normalized files locally. Sum only harmonic parts when separated."""
    command = ["ffmpeg", "-nostdin", "-v", "error"]
    for path in paths:
        command += ["-protocol_whitelist", "file", "-i", str(path)]
    if len(paths) > 1:
        command += ["-filter_complex", f"amix=inputs={len(paths)}:duration=longest"]
    result = subprocess.run(
        [*command, "-t", str(duration), "-vn", "-ar", str(_RATE), "-ac", "1",
         "-f", "f32le", "pipe:1"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    if result.returncode:
        return np.empty(0, dtype=np.float32)
    return np.frombuffer(result.stdout, dtype="<f4")


def _pitch_peaks(frames):
    """Interpolate spectral peaks, suppress broadband noise and upper partials."""
    spectrum = abs(rfft(frames * np.hanning(_WINDOW).astype(np.float32), n=_FFT))
    power = np.log(spectrum[:, :860] + 1e-8)
    lo, mid, hi = power[:, :-2], power[:, 1:-1], power[:, 2:]
    threshold = np.maximum(np.median(mid, axis=1) + 1.7, mid.max(axis=1) - 3)
    row, col = np.nonzero((mid > lo) & (mid >= hi) & (mid > threshold[:, None]))
    a, b, c = lo[row, col], mid[row, col], hi[row, col]
    curvature = np.minimum(-1e-6, (a-b)+(c-b))
    freq = (col + 1 + .5*(a-c)/curvature) * _RATE/_FFT
    pitch = 69 + 12*np.log2(freq/440)
    key = np.rint(pitch).astype(int)
    valid = (key >= _MIN) & (key <= _MAX)
    salience = np.exp(b) * (1 - 1.8*(key-pitch)**2)
    notes = np.zeros((len(frames), _MAX-_MIN+1), dtype=np.float32)
    np.maximum.at(notes, (row[valid], key[valid]-_MIN), salience[valid])
    # A string's third and fifth harmonics resemble separate chord tones.
    # Keep notes with independent energy at those frequencies.
    for distance, fraction in [(19, .65), (28, .38), (31, .23), (34, .15)]:
        notes[:, distance:] = np.maximum(0, notes[:, distance:] - fraction*notes[:, :-distance])
    return notes


def _spectral(paths, edges):
    """Collect chroma and the lowest supported pitch for each time interval."""
    n = len(edges)-1
    chroma = np.zeros((n, 12), dtype=np.float32)
    low = np.zeros_like(chroma)
    samples = _audio(paths, edges[-1]) if paths else np.empty(0)
    if not len(samples):
        return chroma, low
    # Several frames per cell keep attacks from dominating the harmony.
    per_cell = max(3, int((edges[1]-edges[0])/.075))
    centers = edges[:-1, None] + np.diff(edges)[:, None]*(np.arange(per_cell)+.5)/per_cell
    indices = np.rint(centers.ravel()*_RATE).astype(int)
    padded = np.pad(samples, _WINDOW//2)
    windows = np.lib.stride_tricks.sliding_window_view(padded, _WINDOW)
    indices = np.minimum(indices, len(windows)-1)
    pitches = np.arange(_MIN, _MAX+1)
    # Bound FFT scratch space even for long performances.
    for start in range(0, n, 64):
        stop = min(start+64, n)
        frames = windows[indices[start*per_cell:stop*per_cell]]
        notes = _pitch_peaks(frames)
        # Collapse octaves without counting a note's harmonics twice.
        classes = np.stack([np.max(notes[:, pitches % 12 == k], axis=1) for k in range(12)], axis=1)
        chroma[start:stop] = classes.reshape(-1, per_cell, 12).mean(axis=1)
        strong = (notes >= .24 * notes.max(axis=1, keepdims=True)) & (notes > 1e-4)
        bottom = strong.argmax(axis=1)
        vote = np.zeros_like(classes)
        vote[np.arange(len(notes)), pitches[bottom] % 12] = strong.any(axis=1) & (pitches[bottom] <= 55)
        low[start:stop] = vote.reshape(-1, per_cell, 12).mean(axis=1)
    level = chroma.max(axis=1, keepdims=True)
    floor = max(1e-4, .02*np.percentile(level, 95))
    chroma = (chroma / np.maximum(level, floor)) ** .65
    low[level[:, 0] < floor] = 0
    return chroma, low


def _symbolic(song, edges):
    """Weight transcribed pitches by note overlap and confidence. Ignore drums."""
    n = len(edges)-1
    size = np.diff(edges)
    chroma = np.zeros((n, 12), dtype=np.float32)
    bass = np.zeros_like(chroma)
    lowest = np.full(n, 128)
    for track in song.get("tracks") or [song]:
        kind = track.get("id", "guitar1")
        if kind == "drums":
            continue
        for note in track.get("notes", []):
            pitch = int(note["midi"])
            start, stop = note["time"], note["end"]
            left = max(0, edges.searchsorted(start, "right")-1)
            right = min(n, edges.searchsorted(stop))
            if right <= left:
                continue
            cells = slice(left, right)
            overlap = np.minimum(edges[1:][cells], stop) - np.maximum(edges[:-1][cells], start)
            weight = np.sqrt(overlap/size[cells])*min(1., note.get("confidence", .7)/.68)
            chroma[cells, pitch % 12] += weight
            if kind == "bass":
                bass[cells, pitch % 12] += weight
            elif pitch <= 55:
                lowest[cells] = np.where(weight > .45, np.minimum(lowest[cells], pitch), lowest[cells])
    valid = (lowest < 128) & (bass.max(axis=1) == 0)
    bass[np.flatnonzero(valid), lowest[valid] % 12] = .8
    return np.minimum(1, chroma), np.minimum(1, bass)


def _evidence(song, mix, stems, edges):
    harmonic = [stems[k] for k in ("guitar1", "guitar2", "guitar3", "keys") if stems.get(k)]
    if not harmonic and mix is not None and Path(mix).is_file():
        harmonic = [mix]
    spectral, low = _spectral(harmonic, edges)
    notes, bottom = _symbolic(song, edges)
    if stems.get("bass"):
        separate, _ = _spectral([stems["bass"]], edges)
        strongest = separate.max(axis=1, keepdims=True)
        bass = separate*(separate >= strongest*.85)
        low = np.where(strongest > .25, bass, low)
    # A transcribed arpeggio and a sustained chord in the mix complement each other.
    pitches = .55*notes + .45*spectral
    pitches = np.maximum(pitches, .72*np.maximum(notes, spectral))
    bass = .60*low + .40*bottom
    bass = np.maximum(bass, .8*np.maximum(low, bottom))
    pitches = np.maximum(pitches, .75*bass)
    return pitches, bass


def _repetitions(chroma, bass, bar, pickup):
    """Use other performances of a repeated bar to reduce masking by solos.

    Match both bass and harmony, including the preceding and following bars.
    The current performance retains at least half of each vote. A silent
    cell can never acquire pitches by borrowing from another bar.
    """
    if len(chroma) < 6*bar:
        return chroma, bass
    shift = pickup % bar
    pad = -(len(chroma)+shift) % bar
    features = np.column_stack([chroma, 1.2*bass])
    bars = np.pad(features, ((shift, pad), (0, 0))).reshape(-1, bar*24)
    padded = np.pad(bars, ((1, 1), (0, 0)))
    context = np.column_stack([padded[:-2], 1.5*bars, padded[2:]])
    context /= np.maximum(np.linalg.norm(context, axis=1, keepdims=True), .001)
    support = np.empty_like(bars)
    for first in range(0, len(bars), 128):
        similarities = context[first:first+128] @ context.T
        np.fill_diagonal(similarities[:, first:], 0)
        weights = np.maximum(0, (similarities-.55)/.2)**2
        weights /= np.maximum(1, weights.sum(axis=1, keepdims=True))
        support[first:first+128] = weights @ bars
    template = support.reshape(-1, 24)[shift:shift+len(chroma)]
    active = (template.max(axis=1) > .1) & (chroma.max(axis=1) > .1)
    features[active] = .5*(features[active]+template[active])
    return features[:, :12], features[:, 12:]/1.2


def _emission(chroma, bass):
    # Include recently plucked strings and the next pick in an arpeggio.
    context = .55*gaussian_filter1d(chroma, 1.05, axis=0, mode="nearest")
    context += .45*maximum_filter1d(chroma, 3, axis=0, mode="nearest")
    # A single picked note can last a whole beat. Extend the window for
    # sparse parts only, otherwise a fast change would blend two chords.
    sparse = maximum_filter1d((chroma > .35).sum(axis=1), 3) <= 1
    context[sparse] = (.4*context + .6*maximum_filter1d(chroma, 5, axis=0))[sparse]
    # A full voicing can change in a single beat. Keep its own evidence
    # stronger than adjacent chord tones, especially for jazz turnarounds.
    resolved = (chroma >= .47).sum(axis=1) >= 3
    context[resolved] = .65*chroma[resolved] + .35*context[resolved]
    scale = np.maximum(.42, context.max(axis=1, keepdims=True))
    strength = np.clip((context/scale - .17)/.68, 0, 1)
    low = .45*bass + .55*gaussian_filter1d(bass, .85, axis=0, mode="nearest")
    # Each additional extension must explain a distinct, audible pitch.
    # Fifth omissions are possible in shell voicings; missing roots cost more.
    count = _MASK.sum(axis=1)
    extra = .54
    cost = 1.42 + extra*(count-3)
    scores = strength @ _MASK.T - cost
    # A guitarist commonly voices a minor eleventh without its ninth.
    scores[:, _MINOR_11] += np.maximum(0, extra-strength[:, (_ROOTS[_MINOR_11]+2) % 12])
    scores += .28*strength[:, _ROOTS] + .60*low[:, _ROOTS] + .10*(low @ _MASK.T)
    scores -= .25*(1-strength[:, _ROOTS])
    # Keep an explicit no-chord state for silence and unsupported single notes.
    # Broadband distortion can fill almost every pitch class. Prefer
    # no symbol over an apparent extended chord in such a passage.
    none = 1.12 + .55*np.maximum(0, strength.sum(axis=1)-5.3)
    none[chroma.max(axis=1) < .1] = 3
    return np.column_stack([scores, none]), strength


def _decode(scores, bass):
    """Viterbi decoding with a change cost, linear in time and vocabulary size."""
    current = scores[0]
    back = np.zeros(scores.shape, dtype=np.int16)
    ids = np.arange(len(current))
    for i in range(1, len(scores)):
        best = int(current.argmax())
        # Reward clean bass changes without forcing every passing bass
        # note to introduce a chord.
        low = bass[i-1:i+1]
        movement = low.max(axis=1).min() if low[0].argmax() != low[1].argmax() else 0
        change = current[best] - 1.08 + .5*movement
        back[i] = np.where(current >= change, ids, best)
        current = np.maximum(current, change) + scores[i]
    states = np.empty(len(scores), dtype=int)
    states[-1] = int(current.argmax())
    for i in range(len(scores)-1, 0, -1):
        states[i-1] = back[i, states[i]]
    return states


def _grid(song, bpm, duration, tick_step):
    """Interpolate a live beat map, retaining score tick numbers through a pickup."""
    beats = np.asarray(song.get("beats") or [], dtype=float)
    if not len(beats):
        beats = np.array([max(0., float(song.get("offset", 0)))])
    if beats[-1] < duration:
        beats = np.r_[beats, np.arange(beats[-1]+60/bpm, duration+60/bpm, 60/bpm)]
    steps = 480//tick_step
    times = np.interp(np.arange((len(beats)-1)*steps+1), np.arange(len(beats))*steps, beats)
    start = max(0, times.searchsorted(0, "right")-1)
    edges = np.maximum(0., times[start:times.searchsorted(duration)])
    if len(edges) > 1 and duration-edges[-1] < .06:
        edges = edges[:-1]
    return np.append(edges, duration), int(start*tick_step)


def _spelling(chroma):
    # A tonal centre only informs enharmonic spelling. Chromatic harmonies
    # (including secondary dominants) still compete on the same terms.
    scales = (np.arange(12)[:, None]+[0, 2, 4, 5, 7, 9, 11]) % 12
    profile = chroma.mean(axis=0)
    key = np.argmax(profile[scales].sum(axis=1)+.06*profile)
    return _SHARPS if key in (2, 4, 6, 7, 9, 11) else _FLATS


def _extensions(song, edges):
    """Strike evidence from chord-playing parts only, excluding solo passing tones."""
    data = np.zeros((len(edges)-1, 12), dtype=np.float32)
    for track in song.get('tracks', []):
        if track.get('kind') not in ('keys', 'guitar'):
            continue
        groups = {}
        for n in track['notes']:
            if 'tick' in n and n['end']-n['time'] >= .10:
                groups.setdefault(n['tick']//240, []).append(n)
        for group in groups.values():
            tones = {n['midi']%12 for n in group}
            if len(tones) < 3:
                continue
            i = edges.searchsorted(group[0]['time'] + .08, 'right') - 1
            if 0 <= i < len(data):
                data[i,list(tones)] = 1
    return data


def _held_harmony(chroma, bass, strikes, bar, pickup, beat):
    """Keep a repeated upper voicing stable across a short walking bass run."""
    processed = -1
    for i, voicing in enumerate(strikes):
        if i <= processed or not voicing.any() or bass[i].max() < .45:
            continue
        stop = min(i+bar-(i+pickup)%bar, i+4*beat, len(chroma))
        # At least three pitches must recur together a beat or more later.
        repeats = np.flatnonzero(strikes[i+beat:stop] @ voicing >= 3)
        if not len(repeats):
            continue
        known = np.maximum(voicing, (chroma[i] > .55).astype(float))
        low = bass[i].copy()
        # Release before the next changed voicing or genuine rest.
        for j in range(i+1, stop):
            v = strikes[j]
            fresh = np.count_nonzero((known == 0) & (v > 0))
            if chroma[j].max() < .12 or fresh > 1:
                stop = j
                break
            if fresh and bass[j].max() > .55 and low[bass[j].argmax()] < .25:
                stop = j
                break
        if stop <= i+beat+repeats[0]:
            continue
        for j in range(i+1, stop):
            processed = j
            known = np.maximum(known, strikes[j])
            chroma[j] = np.maximum(chroma[j], .80*known)
            bass[j] = np.maximum(.56*bass[j], .80*low)
            chroma[j] = np.maximum(chroma[j], .72*low)


def _voiced_quality(root, quality, voiced):
    """Retain short upper extensions struck together at the head of a chord."""
    if quality not in ('add9', 'maj7', 'm7', '6/9', '9', '7'):
        return quality
    seventh, major, ninth, sixth = (voiced[(root+n)%12] for n in (10,11,2,9))
    if quality == 'add9' and major and not seventh:
        return 'maj9'
    if quality == 'add9' and seventh and sixth:
        return '13'
    if quality == '6/9' and seventh and not major:
        return '13'
    if quality in ('9', '7') and sixth and seventh:
        return '13'
    if quality in ('maj7','m7') and ninth:
        return 'maj9' if quality=='maj7' else 'm9'
    return quality


def detect_chords(song, mix, stems=None) -> list[dict]:
    """Return chord symbols, source times, score ticks and heuristic confidence."""
    bpm, duration = float(song["bpm"]), float(song["duration"])
    if bpm <= 0 or duration <= 0:
        return []
    tick_step = 240 if bpm <= 150 else 480
    edges, start_tick = _grid(song, bpm, duration, tick_step)
    if len(edges) < 2:
        return []
    chroma, bass = _evidence(song, mix, stems or {}, edges)
    names = _spelling(chroma)
    strikes = _extensions(song, edges)
    beat = 480//tick_step
    bar = max(1, int(song.get("meter", 4))*beat)
    _held_harmony(chroma, bass, strikes, bar, start_tick//tick_step, beat)
    if song.get("beats"):
        chroma, bass = _repetitions(chroma, bass, bar, start_tick//tick_step)
    scores, strength = _emission(chroma, bass)
    states = _decode(scores, bass)
    boundaries = np.r_[0, np.flatnonzero(np.diff(states))+1, len(states)]
    result = []
    for begin, end in zip(boundaries, boundaries[1:]):
        state = states[begin]
        if state >= len(_LABELS) or edges[end]-edges[begin] < .32:
            continue
        root, quality = _LABELS[state]
        voiced = strikes[begin:min(end,begin+2)].max(axis=0)
        quality = _voiced_quality(root, quality, voiced)
        name = names[root] + quality
        local = strength[begin:end].mean(axis=0)
        low = bass[begin:end].mean(axis=0)
        lowest = int(low.argmax())
        if lowest != root and _MASK[state, lowest] and low[lowest] > .56 and low[lowest] > 2*low[root]:
            name += "/" + names[lowest]
        state = _LABELS.index((root, quality))
        fit = float(local @ _MASK[state])
        confidence = 2*fit / (float(local.sum()) + float(_MASK[state].sum()))
        if confidence < .62:
            continue
        if result and result[-1]['name'] == name and result[-1]['end'] == round(float(edges[begin]), 4):
            prev = result[-1]
            old, new = edges[begin]-prev['time'], edges[end]-edges[begin]
            prev['confidence'] = round(float((prev['confidence']*old+confidence*new)/(old+new)), 3)
            prev['end'] = round(float(edges[end]), 4)
            continue
        result.append(dict(name=name, time=round(float(edges[begin]), 4),
                           end=round(float(edges[end]), 4), tick=int(start_tick+begin*tick_step),
                           confidence=round(min(1., confidence), 3)))
    return result
