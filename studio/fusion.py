"""Use time-local camera observations to guide two otherwise ambiguous guitars."""
from bisect import bisect_right
from collections import Counter
from itertools import groupby
import json
import os

import numpy as np
from scipy import signal
from scipy.io import wavfile
from scipy.ndimage import gaussian_filter

from .positions import refine_positions
from .transcribe import _assign


def _lookup(rows):
    times = [r['time'] for r in rows]

    def at(t):
        i = bisect_right(times, t)-1
        return rows[i] if i >= 0 and t < rows[i]['end'] else {}

    return at


def _evidence(note, cue, tuning, capo):
    # Picking by one musician does not exclude the other. A hand away
    # from the strings is much stronger evidence about a fresh attack.
    score = 0.
    if cue.get('activity') is not None:
        v = cue['activity']*2-1
        score += v * (8 if v < 0 else 3.5) * cue.get('activityConfidence', .9)
    if cue.get('fret') is not None:
        frets = [note['midi']-m for m in tuning if capo <= note['midi']-m <= 24]
        distance = min((abs(f-cue['fret']) for f in frets), default=24)
        # An open string can sound in any position.
        if capo in frets:
            distance = min(3., distance)
        score += cue.get('fretConfidence', .6) * (.55 - min(6., max(0., distance-1.6)))
    return score


def fingerprints(notes, path):
    """Stereo balance, phase coherence and relative levels at actual harmonics."""
    rate, raw = wavfile.read(path, mmap=True)
    if raw.ndim == 1:
        raw = raw[:, None]
    size = round(.092*rate)
    win = np.hanning(size)[:, None]
    nfft = 2**int(np.ceil(np.log2(size*2)))
    rows = []
    for note in notes:
        i = int(note['time']*rate)
        clip = raw[i:i+size]
        f0 = 440*2**((note['midi']-69)/12)
        spec = np.fft.rfft(clip*win[:len(clip)], n=nfft, axis=0)
        bins = np.rint(f0*nfft/rate*np.arange(1, 7)).astype(int)[:, None]+np.arange(-3, 4)
        bins = np.clip(bins, 1, len(spec)-1)
        p = spec[bins]
        energy = np.sum(abs(p)**2, axis=1)
        left, right = np.sqrt(energy[:, 0]), np.sqrt(energy[:, -1])
        amp = left+right+1.e-8
        weights = np.sqrt(amp/amp.sum())
        pan = np.clip((right-left)/amp, -.6, .6)
        phase = (p[:, :, 0].conj()*p[:, :, -1]).sum(axis=1).imag/(left*right+1e-8)
        # Collapse the upper partials, where low energy makes single bins noisy.
        avg = lambda x: [np.average(x[k], weights=weights[k]) for k in
                         (slice(None), slice(0, 2), slice(2, None))]
        rows.append([*avg(pan), *avg(phase), *np.log(.005+amp/amp.sum())])
    return np.asarray(rows)


def _tone_vote(x, strength, pitches):
    """Estimate similarity to visible attacks of each player, balancing seed counts."""
    if x is None:
        return np.zeros(len(strength))
    center = np.median(x, axis=0)
    z = np.clip((x-center) / np.maximum(x.std(axis=0), .04), -3, 3)
    z *= [1.25, .7, .8, .6, .4, .4, .5, .45, .4, .35, .35, .35]
    groups = [np.where(strength*direction >= .85)[0] for direction in (1, -1)]
    if min(map(len, groups)) < 3:
        return np.zeros(len(x))
    estimates = []
    for group in groups:
        weights = np.minimum(2., abs(strength[group]))
        scores = []
        # Similar nearby pitches are stronger evidence than distant pitches
        # with the same harmonic balance. Never split on pitch alone.
        for start in range(0, len(x), 128):
            sl = slice(start, start+128)
            dist = ((z[sl,None]-z[group])**2).sum(axis=2)
            distance = np.abs(pitches[sl,None]-pitches[group])
            prob = np.exp(-dist/6)/(1 + (distance/9)**2)
            scores.extend((prob @ weights) / (weights.sum()+1.e-6))
        estimates.append(np.array(scores))
    return np.clip(np.log((estimates[0]+.006)/(estimates[1]+.006)), -2., 2.)


def _single_attack_vote(notes, strength):
    """Learn a difference in chord density only when both players have examples."""
    ticks = Counter(n['tick'] for n in notes)
    fractions = []
    for direction in (1, -1):
        labeled = {n['tick'] for n, s in zip(notes, strength) if s*direction >= .85}
        if len(labeled) < 2:
            return 0.
        fractions.append((1+sum(ticks[t] == 1 for t in labeled))/(2+len(labeled)))
    a, b = fractions
    if abs(a-b) <= .35:
        return 0.
    return np.array([.75*np.log(a/b) if ticks[n['tick']] == 1 else 0. for n in notes])


def assign_players(notes, tuning, capo, guides, features=None):
    """Distribute each original attack exactly once. A camera gap is unknown."""
    players = list(guides['players'].values())
    if len(players) != 2 or not notes:
        raise ValueError('Choose two players and a recording with guitar notes.')
    lookups = [_lookup(rows) for rows in players]
    cues = [[look(n['time']) for look in lookups] for n in notes]
    evidence = np.asarray([[_evidence(n, c, tuning, capo) for c in pair]
                           for n, pair in zip(notes, cues)])
    strength = evidence[:, 0]-evidence[:, 1]
    if not any(strength > .25) or not any(strength < -.25):
        raise ValueError('Add a clear picking or resting passage for each guitar. The current cues do not distinguish both players.')
    pitches = np.array([n['midi'] for n in notes])
    tone = _tone_vote(features, strength, pitches)
    coupling = 1.55
    if features is not None and np.any(tone) and np.max(abs(features[:, :3])) < .001:
        # In mono, a few similar attacks can pull an entire phrase into
        # the wrong part. Weight the local timbre more than its neighbors.
        coupling = .65
        tone += _single_attack_vote(notes, strength)
    # Local graph propagation follows a melodic line through neighboring
    # attacks. Tones still ringing under a new phrase get less weight.
    neighbors = []
    for i, n in enumerate(notes):
        j = i-1
        while j >= 0:
            m = notes[j]
            dt = n['time']-m['time']
            if dt > .8:
                break
            step = abs(n['midi']-m['midi'])
            affinity = np.exp(-dt/.44 - step/4)
            if n['tick'] == m['tick']:
                affinity = .29
            elif n['time']+.10 < m['end']:
                affinity *= .18
            if step == 0:
                affinity *= 1.7
            if affinity > .01:
                neighbors.append((i, j, affinity))
            j -= 1
    score = strength + tone
    if neighbors:
        a, b, w = np.array(neighbors).T
        src, dst = np.r_[a,b].astype(int), np.r_[b,a].astype(int)
        weights = np.r_[w,w]
        denom = np.maximum(1., np.bincount(dst, weights, minlength=len(notes)))
        for _ in range(9):
            prior = np.bincount(dst, np.tanh(score[src])*weights, minlength=len(notes))
            score = strength + tone + coupling*prior/denom
    parts = [[], []]
    for i, n in enumerate(notes):
        who = int(score[i] < 0)
        cue = cues[i][who]
        observed = (abs(strength[i]) >= .5 and strength[i]*score[i] > 0)
        row = dict(n, assignment='camera' if observed else 'inferred')
        for key in ('technique', 'letRing', 'handCenter'):
            row.pop(key, None)
        if cue.get('fret') is not None:
            row['handCenter'] = cue['fret']
        parts[who].append(row)
    if not all(parts):
        raise ValueError('Add a clearer passage for each player before separating the guitars.')
    for part in parts:
        # Re-optimize each separate neck. Preserve the incoming playable
        # shape if a chord simplification would discard a detected attack.
        hints = [(n['time'], n['handCenter']) for n in part if 'handCenter' in n]
        proposed = _assign([n.copy() for n in part], tuning, capo, hints)
        if len(proposed) == len(part):
            part[:] = proposed
        # Use the nearest hand region to stabilize the local phrase. Only
        # observations at the actual attack are reported as handCenter.
        refine_positions(part, tuning, capo, hints)
        chords = [list(g) for _, g in groupby(part, key=lambda n: n['tick'])]
        known = lambda group: any('handCenter' in n for n in group)
        for marked, run in groupby(chords, key=known):
            if marked:
                phrase = [n for chord in run for n in chord]
                exact = [(n['time'], n['handCenter']) for n in phrase if 'handCenter' in n]
                refine_positions(phrase, tuning, capo, exact, manual=True)
    return parts


def separate_audio(original, folder, parts, progress):
    """Complementary soft harmonic masks on the guitar bus for solo monitoring."""
    rate, samples = wavfile.read(original)
    if samples.ndim > 1:
        samples = samples.astype('f').mean(axis=1).round().astype('<i2')
    raw = samples.astype('f')/32768
    first = np.empty_like(raw)
    size, hop = 4096, 1024
    step = hop*round(14*rate/hop)
    for i in range(0, len(raw), step):
        start = max(0, i-size*4)
        end = min(len(raw), i+step+size*4)
        freq, ts, spec = signal.stft(raw[start:end], fs=rate, nperseg=size, noverlap=size-hop)
        ts += start/rate
        masks = np.zeros((2, *spec.shape), dtype='f')
        activity = np.zeros((2, len(ts)), dtype='f')
        for k, notes in enumerate(parts):
            for n in notes:
                if n['end']+.15 < ts[0] or n['time']-.06 > ts[-1]:
                    continue
                on, off = np.searchsorted(ts, (n['time']-.045, n['end']+.065))
                activity[k, on:off] = 1
                base = 440*2**((n['midi']-69)/12)
                for j in range(1, 13):
                    f = j*base
                    width = max(17., .019*f)
                    lo, hi = np.searchsorted(freq, (f-2*width, f+2*width))
                    partial = np.exp(-.5*((freq[lo:hi]-f)/width)**2)
                    masks[k, lo:hi, on:off] += partial[:, None] / j**.55
        activity = gaussian_filter(activity, (0, 3.5))
        masks = gaussian_filter(masks, (0, .6, 1.35)) + .002 + .041*activity[:, None]
        mask = masks[0]/masks.sum(axis=0)
        piece = signal.istft(spec*mask, fs=rate, nperseg=size, noverlap=size-hop)[1]
        count = min(step, len(raw)-i)
        first[i:i+count] = piece[i-start:i-start+count]
        progress((i+count)/len(raw), 'Matching guitar sounds to the two parts')
    target = samples.astype('i4')
    channel = np.clip(np.rint(first*32768), np.maximum(-32768, target-32767),
                      np.minimum(32767, target+32768)).astype('i4')
    for idx, wave in enumerate([channel, target-channel], 1):
        wavfile.write(folder/f'guitar{idx}.wav', rate, wave.astype('<i2'))


def guide(original, folder, anchors, report, *, guides=None, names=None, title=None):
    """Create a separate two-player project and keep the original reduction intact."""
    from .pipeline import annotate_guitars, export, stage
    from .player_vision import player_guides

    song = json.loads((original/'song.json').read_text())
    if song.get('guitarSplit') not in ('combined', 'stereo', 'guided', 'pitch'):
        raise ValueError('Choose a project with two guitars.')
    source = folder/'source.mp4'
    os.link(original/'source.mp4', source)
    if guides is None:
        guides = player_guides(source, anchors, progress=stage(report, .01, .12))
    report(.13, 'Comparing the sound of both guitars')
    guitars = [t for t in song['tracks'] if t['kind'] == 'guitar']
    others = [t for t in song['tracks'] if t['kind'] != 'guitar']
    bus = folder/'bus.wav'
    if (original/'bus.wav').exists():
        os.link(original/'bus.wav', bus)
    elif len(guitars) == 1:
        os.link(original/'guitar1.wav', bus)
    else:
        rate, a = wavfile.read(original/'guitar1.wav')
        b = wavfile.read(original/'guitar2.wav')[1]
        wavfile.write(bus, rate, np.clip(a.astype('i4')+b, -32768, 32767).astype('<i2'))
    # Work from the unedited reduction on repeated guidance passes. Do not
    # reinforce a prior guess by re-transcribing the masked monitor tracks.
    reduction = original/'reduction.json'
    if reduction.is_file() and not song.get('edited'):
        notes = json.loads(reduction.read_text())
    elif len(guitars) == 1:
        notes = guitars[0]['notes']
    else:
        notes = sorted([n.copy() for t in guitars for n in t['notes']], key=lambda n: n['time'])
        notes = _assign(notes, song['tuning'], song['capo'], [])
    (folder/'reduction.json').write_text(json.dumps(notes))
    features = fingerprints(notes, bus)
    parts = assign_players(notes, song['tuning'], song['capo'], guides, features)
    report(.23, 'Checking which notes fit each visible fret position')
    separate_audio(bus, folder, parts, stage(report, .23, .42))
    if not names:
        names = [t['name'] for t in guitars] if song['guitarSplit']=='guided' else ['Guitar A', 'Guitar B']
    song['tracks'] = [dict(guitars[0], id=f'guitar{k}', name=name, notes=part)
                      for k, (part, name) in enumerate(zip(parts, names), 1)] + others
    for t in others:
        name = t['id']+'.wav'
        os.link(original/name, folder/name)
    song.update(title=title or song['title'].removesuffix(' · Guided')+' · Guided',
                guitarSplit='guided', notes=parts[0], pan=None, edited=False,
                playerMarkers=list(anchors.values()))
    report(.44, 'Measuring releases and checking transitions')
    stems = {t['id']:folder/(t['id']+'.wav') for t in song['tracks']}
    annotate_guitars(song, source, stems)
    export(song, folder, report)
