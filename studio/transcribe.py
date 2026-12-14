"""Polyphonic guitar transcription from a local video or audio track.

Time and end in a note refer to the original recording. Tick and ticks describe
the score, on a sixteenth-note grid with 480 ticks per quarter note.
"""
from collections.abc import Callable
from functools import lru_cache
from itertools import combinations, groupby
from pathlib import Path
import subprocess

import numpy as np
import onnxruntime as ort
from scipy.signal import find_peaks

from .media import MAX_SECONDS

RATE, HOP = 22_050, 256
DT = HOP / RATE
WINDOW, MARGIN, FRAMES = 43_844, 16, 140
MODEL = Path(__file__).resolve().parents[1] / "models" / "nmp.onnx"
Progress = Callable[[float, str], None]


@lru_cache(maxsize=1)
def _session() -> ort.InferenceSession:
    if not MODEL.is_file():
        raise ValueError("Missing Basic Pitch model. Run python3 models/fetch.py to restore it.")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(str(MODEL), opts, providers=["CPUExecutionProvider"])


def _decode(path: str, *, allow_silence: bool = False) -> np.ndarray:
    # Keep audio in sync with the video even when the audio stream starts late.
    args = ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
            "-i", path, "-map", "0:a:0", "-t", str(MAX_SECONDS),
            "-af", f"aresample={RATE}:async=1:first_pts=0",
            "-ac", "1", "-f", "f32le", "pipe:1"]
    proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if proc.returncode or not proc.stdout:
        raise ValueError("No readable audio track. Include the guitar sound in your video.")
    samples = np.frombuffer(proc.stdout, dtype="<f4")
    if not np.isfinite(samples).all() or (
            not allow_silence and max(samples.max(), -samples.min()) < .0001):
        raise ValueError("The audio is silent. Use a recording with audible guitar.")
    return samples


def _activations(samples: np.ndarray, low: int, high: int,
                 progress: Progress) -> tuple[np.ndarray, np.ndarray]:
    """Use frame-aligned windows so there is no clock drift on long recordings."""
    session = _session()
    frames = (len(samples) + HOP - 1) // HOP
    scores = np.empty((2, frames, high - low + 1), dtype=np.float32)
    window = np.empty((1, WINDOW, 1), dtype=np.float32)
    output_names = ["StatefulPartitionedCall:1", "StatefulPartitionedCall:2"]
    for start in range(0, frames, FRAMES):
        offset = (start - MARGIN) * HOP
        left, right = max(-offset, 0), min(WINDOW, len(samples) - offset)
        window.fill(0)
        window[0, left:right, 0] = samples[offset + left:offset + right]
        block = session.run(output_names, {"serving_default_input_2:0": window})
        n = min(FRAMES, frames - start)
        for k, values in enumerate(block):
            scores[k, start:start + n] = values[0, MARGIN:MARGIN + n, low - 21:high - 20]
        progress(.05 + .78 * (start + n) / frames, "Listening for notes and chords")
    return scores[0], scores[1]


def _events(frames: np.ndarray, onsets: np.ndarray, low: int, duration: float, *,
            guitar: bool = True) -> list[dict]:
    """Use note activity for sustain and separate attacks for repeated pitches."""
    notes = []
    for key, (pitch, onset) in enumerate(zip(frames.T, onsets.T)):
        # A sharp rise catches softer plucks where the onset head is uncertain.
        rise = pitch - np.pad(pitch, (4, 0))[:-4]
        strength = np.maximum(onset, rise * .95)
        peaks, _ = find_peaks(np.pad(strength, 1), height=.43, distance=7)
        attacks = []
        for start in peaks - 1:
            before = min(pitch[max(start - 6, 0):start + 1]) if start >= 6 else 0.
            level = max(pitch[start:start + 7])
            change = level - before
            # Other strings often excite a second onset on the tail of a
            # ringing note. Require a stronger attack when already sounding.
            if before > .29 and strength[start] + .66 * change < .78:
                continue
            if level < .31 or (strength[start] + .6 * change < .57):
                continue
            # Suppress weak octave, fifth and double-octave overtones picked
            # up along with their substantially louder fundamentals.
            if any(key >= gap and frames[start:start + 7, key - gap].max() > level + .19
                   for gap in (12, 19, 24)):
                continue
            attacks.append(start)
        # End a note after four consecutive weak frames. A dip on a single
        # frame is common in the tail of a ringing guitar string.
        quiet = np.flatnonzero(np.convolve((pitch < .25).astype(int),
                                           np.ones(4, dtype=int), 'valid') == 4)
        for i, start in enumerate(attacks):
            j = quiet.searchsorted(start + 3)
            stop = quiet[j] if j < len(quiet) else len(pitch)
            if i + 1 < len(attacks):
                stop = min(stop, attacks[i + 1])
            if stop - start < 5:
                continue
            level = float(pitch[start:min(stop, start + 14)].mean())
            if level < .32 and not (level > .27 and strength[start] > .6):
                continue
            confidence = .65 * level + .35 * float(strength[start])
            notes.append(dict(time=round(float(start) * DT + .009, 5),
                              end=round(min(duration, float(stop) * DT + .009), 5),
                              midi=key + low, confidence=round(confidence, 4)))
    notes.sort(key=lambda n: n["time"])
    if not guitar:
        return notes
    # In a fast single-note run, an isolated octave leap can come from a
    # louder second partial. Only lower it with independent model evidence.
    for prev, note, nxt in zip(notes, notes[1:], notes[2:]):
        t, pitch = note["time"], note["midi"]
        if (pitch >= low + 12 and .055 < t - prev["time"] < .24
                and .055 < nxt["time"] - t < .24
                and abs(prev["midi"] - pitch + 12) <= 4
                and abs(nxt["midi"] - pitch + 12) <= 4):
            i, k = round(t / DT), pitch - low - 12
            if frames[i:i + 6, k].max() > .25 and onsets[i - 3:i + 3, k].max() > .48:
                note["midi"] -= 12
    # Low-confidence overtones and subharmonics can appear on the same
    # attack. Keep quiet voices with substantial sustain.
    groups = _attacks(notes)
    for group in groups:
        loudest = max(n["confidence"] for n in group)
        for n in group:
            if n["confidence"] < min(.48, loudest - .18) and n["end"] - n["time"] < .20:
                n["confidence"] = 0.
    # In a dense melodic passage an overtone may get its own attack. Prefer
    # the fundamental when both pitches have support, but keep real chords
    # elsewhere in the performance.
    for run in _rapid_passages(groups):
        for group in run:
            if len(group) == 2:
                lo, hi = sorted(group, key=lambda n: n["midi"])
                if hi["midi"] - lo["midi"] in (12, 19, 24) and hi["confidence"] < lo["confidence"] + .08:
                    hi["confidence"] = 0.
    return [n for n in notes if n["confidence"]]


def _attacks(notes: list[dict]) -> list[list[dict]]:
    groups = []
    for note in notes:
        if not groups or note["time"] - groups[-1][0]["time"] > .047:
            groups.append([])
        groups[-1].append(note)
    return groups


def _merge_ringing(notes: list[dict], samples: np.ndarray) -> list[dict]:
    """Avoid transcribing a ringing string again when another one is picked.

    In a mostly arpeggiated passage, double-check secondary onsets against
    the first two partials in adjacent 80 ms windows. Dense strums can mask
    these partials, so keep the model's decisions there.
    """
    groups = _attacks(notes)
    prior = {}
    result = []
    half = int(.08 * RATE)
    window = np.hanning(half)
    for i, group in enumerate(groups):
        loudest = max(n["confidence"] for n in group)
        nearby = groups[max(0, i-8):i+9]
        sparse = sum(len(g) == 1 for g in nearby) > len(nearby) / 2
        for n in group:
            pitch = n["midi"]
            prev = prior.get(pitch)
            center = round(n["time"] * RATE)
            if (sparse and prev and n["time"] - prev["end"] < .08
                    and n["confidence"] < loudest - .05 and half <= center <= len(samples) - half):
                pair = samples[center-half:center+half].reshape(2, half) * window
                spectrum = abs(np.fft.rfft(pair, n=4096))
                fundamental = 440 * 2**((pitch - 69) / 12) * 4096 / RATE
                indices = np.rint([fundamental, 2 * fundamental]).astype(int)
                energy = spectrum[:, indices].sum(axis=1)
                if energy[1] < 1.35 * energy[0]:
                    prev["end"] = n["end"]
                    continue
            result.append(n)
            prior[pitch] = n
    return result


def _rapid_passages(groups: list[list[dict]]):
    """Find stretches of mostly single, closely spaced attacks."""
    start = 0
    for end in range(1, len(groups) + 1):
        if end < len(groups):
            gap = groups[end][0]["time"] - groups[end - 1][0]["time"]
            if gap <= .245 and groups[end][0]["time"] - groups[start][0]["time"] < 4.:
                continue
        run = groups[start:end]
        if len(run) >= 6 and sum(len(g) > 1 for g in run) <= len(run) * .2:
            yield run
        start = end


def _run_bounds(notes: list[dict], tuning: list[int], capo: int) -> dict[float, tuple[float, float]]:
    """Constrain hand position by the range of a quick run on six strings.

    The highest pitch implies a minimum physical fret even on the first
    string. The lowest pitch analogously limits the opposite end. Use this
    only when a single five-fret hand span can cover the entire phrase.
    """
    bounds = {}
    for run in _rapid_passages(_attacks(notes)):
        pitches = [max(g, key=lambda n: n["confidence"])["midi"] for g in run]
        minimum = max(pitches) - max(tuning) - capo - 2.5
        maximum = min(pitches) - min(tuning) - capo + 2.5
        if minimum <= maximum:
            for group in run:
                bounds[group[0]["time"]] = (minimum, maximum)
    return bounds


def _tempo(groups: list[list[dict]]) -> int:
    """Find a pulse supported by the attacks, including eighths and sixteenths.

    Average spectra over short spans instead of relying on a fixed phase through
    the whole performance. Candidate frequencies map directly to BPM.
    """
    if len(groups) < 4:
        return 100
    times = np.array([g[0]["time"] for g in groups])
    times -= times[0]
    weights = np.array([max(n["confidence"] for n in g) * len(g)**.35 for g in groups])
    # 240 Hz gives 4 ms resolution. A zero-padded 60s spectrum has 1 BPM bins.
    clicks = np.bincount(np.rint(times * 240).astype(int), weights)
    candidates = np.arange(58, 191)
    scores = np.zeros(len(candidates))
    for start in range(0, len(clicks), 240 * 12):
        block = clicks[start:start + 240 * 24]
        if np.count_nonzero(block) < 3:
            continue
        power = abs(np.fft.rfft(block, n=240 * 60))
        scores += power[candidates] + .82 * power[2 * candidates] + .48 * power[4 * candidates]
    scores *= np.exp(-.45 * np.log(candidates / 111)**2)
    return int(candidates[scores.argmax()])


def _quantize(notes: list[dict], bpm: float | None, *,
              offset: float | None = None) -> tuple[float, float]:
    groups = _attacks(notes)
    bpm = bpm or _tempo(groups)
    step = 15 / bpm
    if offset is None:
        first = groups[0][0]["time"]
        # Correct small systematic leading/lagging bias while keeping the first
        # attack at tick zero, independent of the length of the video intro.
        phase = np.array([(g[0]["time"] - first) / step for g in groups[:100]])
        residual = np.median(phase - np.rint(phase))
        offset = max(0., round(first + float(residual) * step, 5))
    # At high tempos the release and pluck can straddle a sixteenth.
    # An extended run of even eighths is easy to spot from the intervals.
    # Snap it as eighths only if its phase also agrees with the pulse.
    positions = np.array([(g[0]["time"] - offset)/step for g in groups])
    written = np.rint(positions)*120
    if bpm >= 135 and len(groups) >= 12:
        gaps = np.diff(positions)/2
        # Fit the whole phrase, so a few late attacks near the rounding
        # boundary cannot shift the accent to the following sixteenth.
        eighths = np.cumsum(np.r_[round(positions[0]/2), np.rint(gaps)])
        if (np.mean(abs(gaps-1)<.30) >= .85 and np.min(gaps) > .55
                and abs(positions[0]/2-eighths[0]) <= .25
                and np.max(abs(positions/2-eighths)) < .65):
            written = eighths*240
    for chord, position in zip(groups, written):
        tick = max(0, int(position))
        for n in chord:
            n["tick"] = tick
            n["ticks"] = max(120, round((n["end"] - offset) / step) * 120 - tick)
    # Smooth short release tails that would otherwise produce many tied
    # chords in a picked run. Keep the source timestamps for playback.
    for current, following in zip(groups, groups[1:]):
        for note in current:
            gap = following[0]["time"] - note["end"]
            length = following[0]["tick"] - note["tick"]
            if length > 0 and -.075 <= gap <= .09:
                note["ticks"] = length
    return bpm, offset


# A voicing is a tuple of (one-based string, fret relative to capo, note).
def _voicings(chord: list[dict], tuning: list[int], capo: int, max_fret=24):
    """Consider playable chord shapes, backing off to subsets only if necessary."""
    unique = {}
    for n in sorted(chord, key=lambda n: -n["confidence"]):
        unique.setdefault(n["midi"], n)
    pitches = sorted(list(unique)[:len(tuning)], reverse=True)
    for count in range(len(pitches), 0, -1):
        found = False
        for subset in combinations(pitches, count):
            for strings in combinations(range(len(tuning)), count):
                frets = [p - tuning[s] - capo for p, s in zip(subset, strings)]
                if min(frets) < 0 or max(frets) > max_fret - capo:
                    continue
                pressed = [f for f in frets if f]
                if pressed and max(pressed) - min(pressed) > 5:
                    continue
                found = True
                yield tuple((s + 1, f, unique[p]) for p, s, f in zip(subset, strings, frets))
        if found:
            break


def _shape_cost(shape, hint: float | None) -> float:
    frets = [f for s, f, n in shape if f]
    cost = -sum(n["confidence"] for s, f, n in shape) * 3.
    cost += .08 * (shape[-1][0] - shape[0][0] + 1 - len(shape))
    if frets:
        span = max(frets) - min(frets)
        cost += .075 * span + .4 * max(0, span - 3) ** 2
    for _, fret, _ in shape:
        if hint is None:
            cost += (.09 + .036 * fret) if fret else 0.
        elif fret:
            cost += .25 * max(0, abs(fret - hint) - 1.0)
        else:
            cost += .24 * max(0, hint - 2.5)
    return cost


def _transition(before, after, time: float) -> float:
    if not before:
        return 0.
    gap = time - before[0][2]["time"]
    if gap >= 1.5:
        return 0.
    before_frets = [f for _, f, n in before if f]
    after_frets = [f for _, f, n in after if f]
    cost = 0.
    if before_frets and after_frets:
        shift = abs(min(before_frets) - min(after_frets))
        cost += .065 * shift + .35 * max(0, shift - 3)
    for s1, f1, n1 in before:
        for s2, f2, n2 in after:
            if s1 == s2:
                # Preserve ringing strings during an arpeggio.
                cut = n1["end"] - time - .075
                cost += min(1., max(0., cut) * 4.)
            elif n1["midi"] == n2["midi"]:
                cost += .7
    if len(before) == len(after) == 1:
        cost += .24 * abs(before[0][0] - after[0][0])
    return cost * min(1., 1.5 - gap)


def _alternating_runs(notes):
    """Find repeated two-fret figures with occasional coincident overtones.

    The same player rarely crosses back and forth between strings just to
    alternate adjacent pitches. Keep these short motifs in a stable position.
    """
    groups = [sorted(g, key=lambda n:n['midi']) for _,g in groupby(notes, key=lambda n:n['tick'])]
    i = 0
    while i+4 < len(groups):
        first = groups[i][0]
        second = groups[i+1][0]
        step = second['tick'] - first['tick']
        if not (0 < step <= 480 and 0 < abs(first['midi']-second['midi']) <= 4):
            i += 1
            continue
        j = i
        while j < len(groups):
            g = groups[j]
            a = g[0]
            expected = first if (j-i)%2==0 else second
            if (a['tick'] != first['tick']+(j-i)*step or expected['midi'] != a['midi']
                    or (j>i and a['time']-groups[j-1][0]['time']>.36)
                    or any(n['midi']-a['midi'] not in (12,19,24) for n in g[1:])):
                break
            j += 1
        if j-i >= 5 and sum(len(g)==1 for g in groups[i:j]) >= (j-i)*.5:
            yield groups[i:j]
            i = j
        else:
            i += 1


def _repeated_positions(notes):
    prefer_same = set()
    ignore = set()
    for run in _alternating_runs(notes):
        for i, group in enumerate(run):
            base = group[0]
            if i:
                prefer_same.add(base['tick'])
            for upper in group[1:]:
                # A short overtone in an otherwise single-note figure.
                if (upper['end'] <= base['end']+.075 and
                        upper['confidence'] <= base['confidence']+.08):
                    ignore.add(id(upper))
    return [n for n in notes if id(n) not in ignore], prefer_same


def _assign(notes: list[dict], tuning: list[int], capo: int,
            hints: list[tuple[float, float]], *, max_fret=24) -> list[dict]:
    """Viterbi path over guitar voicings, conditioning on visible hand position."""
    notes, repeated = _repeated_positions(notes) if len(tuning) == 6 else (notes, set())
    bounds = _run_bounds(notes, tuning, capo)
    prior = [(0., ())]
    history = []
    if hints:
        times, frets = np.array(sorted(hints)).T
    for _, chord in groupby(notes, key=lambda n: n["tick"]):
        group = list(chord)
        time = group[0]["time"]
        hint = None
        if hints:
            i = np.searchsorted(times, time)
            nearby = slice(max(0, i - 1), i + 1)
            if np.min(abs(times[nearby] - time)) < .8:
                hint = max(1., float(np.interp(time, times, frets)) - capo)
        if time in bounds:
            left, right = bounds[time]
            if hint is not None or left >= 3.:
                hint = min(right, max(left, hint if hint is not None else 5.))
        choices, links = [], []
        for shape in _voicings(group, tuning, capo, max_fret):
            keep_string = group[0]['tick'] in repeated and len(shape)==1
            cost, index = min((c + _transition(prev, shape, time) +
                               (2. if keep_string and len(prev)==1 and shape[0][0]!=prev[0][0] else 0.), k)
                              for k, (c, prev) in enumerate(prior))
            choices.append((cost + _shape_cost(shape, hint), shape))
            links.append(index)
        if choices:
            history.append((choices, links))
            prior = choices
    index = min(range(len(prior)), key=lambda j: prior[j][0])
    result = []
    upcoming = {}
    for choices, links in reversed(history):
        for string, fret, n in choices[index][1]:
            n.update(string=string, fret=fret)
            if string in upcoming:
                nxt = upcoming[string]
                n["ticks"] = min(n["ticks"], nxt["tick"] - n["tick"])
                n["end"] = min(n["end"], nxt["time"])
            upcoming[string] = n
            result.append(n)
        index = links[index]
    ordered = sorted(result, key=lambda n: (n["time"], n["string"]))
    _release_shifts(ordered)
    return ordered


def _release_shifts(notes):
    """Don't sustain a fretted bass through a jump to the far end of the neck.

    The audio model sometimes follows residual resonance or an accompanying
    instrument. Keep the attack, but release it when a new position would
    require holding two distant frets at the same time. Open strings can ring.
    """
    held = {}
    for note in notes:
        if note["fret"]:
            for prev in held.values():
                if (prev["fret"] and prev["tick"] < note["tick"] and
                        abs(note["fret"] - prev["fret"]) > 6):
                    prev["ticks"] = min(prev["ticks"], note["tick"] - prev["tick"])
                    prev["end"] = min(prev["end"], note["time"])
        held[note["string"]] = note


def transcribe(path: str, *, tuning: list[int], capo: int, bpm: float | None,
               meter: int, hints: list[tuple[float, float]], progress: Progress) -> dict:
    """Extract a guitar score, retaining source timestamps for video playback."""
    progress(0., "Decoding the audio track")
    samples = _decode(path)
    duration = len(samples) / RATE
    low, high = min(tuning) + capo, max(tuning) + 24
    frames, onsets = _activations(samples, low, high, progress)
    progress(.84, "Finding note attacks")
    notes = _events(frames, onsets, low, duration)
    del frames, onsets
    notes = _merge_ringing(notes, samples)
    del samples
    if not any(n["confidence"] >= .47 for n in notes):
        raise ValueError("No clear guitar notes found. Try a louder recording with less background noise.")
    progress(.91, "Mapping the rhythm")
    bpm, offset = _quantize(notes, bpm)
    progress(.94, "Choosing strings and frets")
    notes = _assign(notes, tuning, capo, hints)
    if not notes:
        raise ValueError("No notes fit this tuning. Check the guitar tuning and capo setting.")
    progress(1., "Tab ready")
    return dict(bpm=bpm, meter=meter, offset=offset, notes=notes)
