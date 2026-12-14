"""Transcribe separated instrument stems on a common score and video clock."""
from itertools import groupby
from bisect import bisect_left
from pathlib import Path

import numpy as np
from scipy.fft import rfft
from scipy.ndimage import maximum_filter1d, uniform_filter1d
from scipy.signal import find_peaks, resample_poly

from .beatmap import apply_grid
from .transcribe import (RATE, Progress, _activations, _assign, _attacks, _decode,
                         _events, _merge_ringing, _quantize, _tempo)


BASS = [43, 38, 33, 28]
PARTS = (
    ("guitar1", "Guitar 1", "guitar"),
    ("guitar2", "Guitar 2", "guitar"),
    ("bass", "Bass", "bass"),
    ("drums", "Drums", "drums"),
    ("keys", "Keys", "keys"),
)


def _level(samples):
    """Loud-section RMS in 100ms blocks, robust to isolated peaks."""
    block = RATE // 10
    n = len(samples) // block
    if not n:
        return float(np.max(np.abs(samples), initial=0))
    frames = samples[:n * block].reshape(n, block)
    power = np.einsum("ij,ij->i", frames, frames) / block
    return float(np.sqrt(max(np.quantile(power, .96), .025 * power.max())))


def _keyboard_attacks(notes, samples):
    """Keep quiet chord voices on a real swell, distrust isolated weak echoes."""
    kept = []
    for group in _attacks(notes):
        pos = round(group[0]["time"] * RATE)
        before = samples[max(0, pos-2200):max(0, pos-760)]
        after = samples[pos:pos+1700]
        if not len(after):
            continue
        onset = after.std() / max(.0001, before.std() if len(before) else 0.)
        if onset >= 1.75 and len(group) >= 2:
            # A soft key can register a few frames later than its chord.
            # Anchor to the attack of the first key, preserving rolled chords.
            minimum = .41
            early = samples[max(0, pos-1100):pos]
            crossings = np.flatnonzero(abs(early) > .25 * after.std())
            shift = min(.035, (len(early) - crossings[0]) / RATE) if len(crossings) else 0.
        else:
            minimum = .50 if onset >= 1.25 else .61
            shift = 0.
        for n in group:
            if n["confidence"] >= minimum:
                n["time"] = round(max(0., n["time"] - float(shift)), 5)
                kept.append(n)
    return sorted(kept, key=lambda n: n["time"])


def _tonal(samples, kind, tuning, capo, floor, progress):
    if kind == "keys":
        low, high = 21, 108
    else:
        low, high = min(tuning) + capo, max(tuning) + 24
    # At the model's native frame size an open bass E sounds for too few
    # cycles. Listen an octave higher and restore both pitch and wall time.
    signal = resample_poly(samples, 1, 2) if kind == "bass" else samples
    shift = 12 if kind == "bass" else 0
    frames, onsets = _activations(signal, low + shift, high + shift, progress)
    found = _events(frames, onsets, low, len(signal) / RATE, guitar=kind == "guitar")
    if kind == "bass":
        for note in found:
            note["time"] *= 2
            note["end"] = min(note["end"] * 2, len(samples) / RATE)
    if kind == "guitar":
        found = _merge_ringing(found, samples)
    if kind == "keys":
        found = _keyboard_attacks(found, samples)
    threshold = .41 if kind == "keys" else .445
    if kind == "guitar" and len(found) > 20:
        # A clean, prominent lead often leaves only low-confidence fragments
        # from the other guitar in the same stem.
        upper = np.quantile([n["confidence"] for n in found], .75)
        threshold = max(threshold, upper - .29)
    result = []
    for note in found:
        # The neural model rescales each window. Reject near-silent windows
        # against the level of the whole stem, especially separation leakage.
        start = round(RATE * note["time"])
        segment = samples[start:start + RATE // 10]
        if np.dot(segment, segment) < len(segment) * floor**2:
            continue
        if note["confidence"] < threshold:
            continue
        result.append(note)
    return result


def _energy(samples, note):
    """Compare the first three partials of the same pluck in both channels."""
    start = round(note["time"] * RATE)
    x = samples[start:start + 2048]
    if len(x) < 128:
        return 0.
    spectrum = abs(rfft(x * np.hanning(len(x)), n=4096))
    f = 440 * 2**((note["midi"] - 69) / 12) * 4096 / RATE
    bins = np.rint(f * np.arange(1, 4)).astype(int)
    return float(spectrum[bins].sum())


def _guitars(left, right, channels):
    """Remove doubled attacks. Keep a combined part when most attacks coincide."""
    if not left or not right:
        return left, right, False
    by_pitch = {}
    for note in right:
        by_pitch.setdefault(note["midi"], []).append(note)
    times = {p: np.array([n["time"] for n in ns]) for p, ns in by_pitch.items()}
    pairs = []
    taken = set()
    for n in left:
        pitch, t = n["midi"], n["time"]
        if pitch not in times:
            continue
        j = int(times[pitch].searchsorted(t))
        nearby = by_pitch[pitch][max(0, j-1):j+1]
        peer = min(nearby, key=lambda a: abs(a["time"] - t))
        if abs(peer["time"] - t) <= .075 and id(peer) not in taken:
            pairs.append((n, peer))
            taken.add(id(peer))
    common = 2 * len(pairs) / (len(left) + len(right))
    rejected = set()
    for a, b in pairs:
        if common > .70:
            weaker = min((a, b), key=lambda n: n["confidence"])
        else:
            e1 = _energy(channels[0], a) * a["confidence"]
            e2 = _energy(channels[1], a) * b["confidence"]
            weaker = b if e1 >= e2 else a
        rejected.add(id(weaker))
    left = [n for n in left if id(n) not in rejected]
    right = [n for n in right if id(n) not in rejected]
    if common <= .70:
        return left, right, False

    # Ambiguous duplicates are folded into a single playable reduction.
    return sorted(left + right, key=lambda n: n["time"]), [], True


def _drum_features(samples):
    """Banded attack energy, computed in batches to cap FFT scratch memory."""
    width, hop = 1024, 128
    x = np.pad(samples, (width // 2, width // 2))
    windows = np.lib.stride_tricks.sliding_window_view(x, width)[::hop]
    window = np.hanning(width).astype("f")
    edges = np.searchsorted(np.fft.rfftfreq(width, 1 / RATE), [32, 120, 350, 850, 3800, 5400])
    bands = np.empty((len(windows), len(edges)), dtype="f")
    for start in range(0, len(windows), 2048):
        block = windows[start:start + 2048] * window
        power = abs(rfft(block, axis=1)) ** 2
        bands[start:start + len(block)] = np.sqrt(np.add.reduceat(power, edges, axis=1))
    return hop / RATE, bands


def _percussion(samples):
    """Detect kick, snare and cymbal-family transients in the isolated drum stem."""
    dt, bands = _drum_features(samples)
    # Compare each attack to its own band so a loud kick cannot hide hats.
    flux = np.maximum(0, bands - np.pad(bands, ((4, 0), (0, 0)))[:-4])
    envelope = uniform_filter1d(flux, 3, axis=0)
    scale = np.maximum(np.quantile(envelope, .99, axis=0), envelope.max(axis=0) * .18)
    score = envelope / np.maximum(scale, 1e-8)
    kick, body, mid, wire, _, hat = score.T
    attacks = (kick, .4 * body + .18 * mid + .42 * wire, hat)
    notes = []
    for family, curve in enumerate(attacks):
        peaks, _ = find_peaks(curve, height=.23, distance=11, prominence=.16)
        local = maximum_filter1d(curve, 13)
        for i in peaks:
            levels = bands[i:i + 6].max(axis=0)
            lo, head, middle, snap, _, high = levels
            if curve[i] < .65 * local[i]:
                continue
            if family == 0:
                if lo < max(.16 * head, .25 * middle, .16 * snap, .10 * high):
                    continue
                midi = 36
            elif family == 1:
                if head + middle < .21 * lo or head + middle + snap < .50 * high:
                    continue
                if snap + middle < .09 * (lo + head) or (lo > 2*head and wire[i] < .75):
                    continue
                if snap < high and head + middle < .42 * high:
                    continue
                midi = 38
            else:
                if high < max(.05 * lo, .13 * head, .21 * snap):
                    continue
                tail = bands[i+12:i+23, -1]
                sustain = float(tail.mean() / max(high, 1e-8)) if len(tail) else 0.
                if sustain > .4 and curve[i] < .30:
                    continue
                if (sustain > .55 and curve[i] >= 1.25) or (sustain > .85 and lo > 3 * high):
                    midi = 49
                elif sustain > .42:
                    midi = 46
                else:
                    midi = 42
            t = round(float(i * dt), 5)
            end = min(len(samples) / RATE, t + (.24 if midi in (46, 49) else .09))
            if end > t:
                notes.append(dict(time=t, end=round(end, 5), midi=midi,
                                  confidence=round(min(.99, .36 + .48 * float(curve[i])), 4)))
    return sorted(notes, key=lambda n: n["time"])


def _band_tempo(raw, beats):
    bpm = _tempo(_attacks(beats))
    # A syncopated kick and a repeating hi-hat can imply double tempo.
    # Check for snare backbeats four pulses apart at the fast candidate.
    snare = [n["time"] for n in raw["drums"] if n["midi"] == 38 and n["confidence"] > .70]
    if bpm >= 132 and len(snare) >= 4:
        intervals = np.diff(snare) * bpm / 60
        slow = np.count_nonzero(abs(intervals - 4) < .35)
        fast = np.count_nonzero(abs(intervals - 2) < .22)
        if slow > fast and slow > .35 * len(intervals):
            bpm = round(bpm / 2)
    return bpm


def _grid(raw, bpm):
    notes = sorted((n for part in raw.values() for n in part), key=lambda n: n["time"])
    if not notes:
        raise ValueError("No distinct instrument notes found. Try a clearer, louder recording.")
    # Bass and drum attacks generally carry a steadier pulse than a solo.
    rhythm = sorted(raw["drums"] + raw["bass"], key=lambda n: n["time"])
    beats = rhythm if len(rhythm) >= 12 else notes
    bpm = bpm or _band_tempo(raw, beats)
    first = notes[0]["time"]
    step = 15 / bpm
    phases = [(n["time"] - first) / step for n in beats[:300]]
    phase = np.angle(np.mean(np.exp(2j * np.pi * np.array(phases)))) / (2 * np.pi)
    offset = round(max(0., first + float(phase) * step), 5)
    for part in raw.values():
        if part:
            _quantize(part, bpm, offset=offset)
    return bpm, offset


def _bass_bleed(bass, guitar):
    """Protect long bass notes from repeated guitar leakage into the stem.

    Only suppress a higher onset when a confident lower bass note is
    already sounding, the same pitch attacks on guitar, and the problem
    recurs. Keep unison attacks when neither player was already sustaining.
    """
    guitar_times = {}
    for n in guitar:
        guitar_times.setdefault(n['midi'], []).append(n['time'])
    held, suspect = [], []
    for n in bass:
        t = n['time']
        held = [m for m in held if m['end'] > t+.025]
        if any(m['midi']+7 <= n['midi'] and m['confidence'] >= n['confidence']+.04
               and t-m['time'] >= .085 for m in held):
            times = guitar_times.get(n['midi'], [])
            j = bisect_left(times, t-.075)
            if j < len(times) and times[j] <= t+.075:
                suspect.append(n)
        if n['confidence'] >= .68:
            held.append(n)
    if len(suspect) < 4:
        return bass
    bleed = {id(n) for n in suspect}
    moments = [n['time'] for n in suspect]
    # The same attack may generate a quieter overtone as well.
    return [n for n in bass if id(n) not in bleed and
            not (n['midi'] >= 52 and n['confidence'] < .55
                 and bisect_left(moments,n['time']-.035) < bisect_left(moments,n['time']+.035))]


def _voices(notes, kind):
    """Keep one attack per lane and never sustain two bass notes together."""
    ordered = []
    active = {}
    for tick, group in groupby(notes, key=lambda n: n["tick"]):
        candidates = sorted(group, key=lambda n: -n["confidence"])
        if kind == "bass":
            # The low fundamental can be quieter than a distortion octave.
            candidates = [max(candidates, key=lambda n: n["confidence"] - .009 * n["midi"])]
        played = set()
        for n in candidates:
            pitch = n["midi"]
            if pitch in played or len(played) >= 6:
                continue
            played.add(pitch)
            if kind == "drums":
                n["ticks"] = 120
            lane = 0 if kind == "bass" else pitch
            active = {k: v for k, v in active.items() if v["tick"] + v["ticks"] > tick
                      or v["end"] > n["time"]}
            if lane in active:
                prev = active.pop(lane)
                prev["ticks"] = min(prev["ticks"], tick - prev["tick"])
                prev["end"] = min(prev["end"], n["time"])
            if kind == "keys" and len(active) >= 6:
                old = min((v for v in active.values() if v["tick"] < tick),
                          key=lambda v: v["end"])
                old["ticks"] = min(old["ticks"], tick - old["tick"])
                old["end"] = min(old["end"], n["time"])
                active.pop(old["midi"])
            active[lane] = n
            ordered.append(n)
    return sorted(ordered, key=lambda n: (n["time"], n["midi"]))


def transcribe_band(stems: dict[str, str | Path], mix: str | Path, *,
                    tuning: list[int], capo: int, bpm: float | None, meter: int,
                    progress: Progress, hints=(), lineup="band") -> dict:
    """Build the selected lineup. An inaudible instrument can stay empty."""
    one_guitar = lineup != "band"
    parts = [(key, "Guitar" if key == "guitar1" and one_guitar else name, kind)
             for key, name, kind in PARTS
             if not ((key == "guitar2" and one_guitar) or (key == "keys" and lineup == "trio"))]
    progress(0., "Measuring the mix")
    mix_level = _level(_decode(str(mix), allow_silence=True))
    raw, channels = {}, []
    roles = False
    for i, (key, title, kind) in enumerate(parts):
        start = .02 + i * .18
        label = f"Transcribing {title.lower()}"
        progress(start, label)
        samples = _decode(str(stems[key]), allow_silence=True) if stems.get(key) else np.empty(0, "f")
        level = _level(samples)
        if level < max(.00003, mix_level * .008):
            raw[key] = []
        elif kind == "drums":
            raw[key] = _percussion(samples)
        else:
            floor = max(mix_level * .004, level * .025)
            raw[key] = _tonal(samples, kind, BASS if kind == "bass" else tuning,
                              capo if kind == "guitar" else 0, floor,
                              lambda p, _: progress(start + p * .18, label))
        if kind == "guitar" and not one_guitar:
            channels.append(samples)
        if key == "guitar2":
            raw["guitar1"], raw["guitar2"], roles = _guitars(raw["guitar1"], raw["guitar2"], channels)
            channels.clear()
        del samples
    if one_guitar:
        raw["bass"] = _bass_bleed(raw["bass"], raw["guitar1"])
    if roles:
        parts = [p for p in parts if p[0] != "guitar2"]
        parts[0] = ("guitar1", "Guitars", "guitar")
    progress(.93, "Aligning the band to one beat grid")
    bpm, offset = _grid(raw, bpm)
    bpm, start_time, beats = apply_grid(raw, bpm, meter)
    if beats:
        offset = start_time
    tracks = []
    for i, (key, title, kind) in enumerate(parts):
        progress(.94 + i * .01, f"Writing {title.lower()}")
        setup = tuning if kind == "guitar" else BASS if kind == "bass" else []
        part_capo = capo if kind == "guitar" else 0
        notes = raw[key] if kind == "guitar" else _voices(raw[key], kind)
        if setup:
            notes = _assign(notes, setup, part_capo, hints if one_guitar and kind=="guitar" else [])
        tracks.append(dict(id=key, name=title, kind=kind, notes=notes,
                           tuning=list(setup), capo=part_capo))
    progress(1., "Band score ready")
    return dict(bpm=bpm, meter=meter, offset=offset, notes=tracks[0]["notes"],
                tracks=tracks, beats=beats, guitarSplit="single" if one_guitar else "combined" if roles else "stereo")
