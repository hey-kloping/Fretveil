"""Transcribe independent stereo sources, then reconcile attacks before voicing.

The source for a quiet rhythm guitar can have notes absent from a transcription
of the mono mix. Keep independent attacks, suppress weak copies and flag
ambiguous player assignments.
"""
from itertools import groupby

import numpy as np

from .band import BASS, _level, _tonal, _percussion, _grid, _voices, _bass_bleed
from .beatmap import apply_grid
from .transcribe import RATE, _attacks, _assign, _decode
from .positions import refine_positions


def extract(paths, tuning, capo, progress):
    found = {}
    for idx, (key, path) in enumerate(paths.items()):
        kind = 'guitar' if key.startswith('guitar') else key
        samples = _decode(str(path), allow_silence=True)
        level = _level(samples)
        def step(value, message):
            progress((idx + value)/len(paths), 'Transcribing '+key.replace('guitar','guitar '))
        step(0, '')
        if level < .00003:
            found[key] = []
        elif kind == 'drums':
            found[key] = _percussion(samples)
        else:
            found[key] = _tonal(samples, kind, BASS if kind=='bass' else tuning,
                                capo if kind=='guitar' else 0, max(level*.025,.0005), step)
    progress(1., 'Independent parts ready')
    return found


def _levels(signals, note):
    """Compare pitch-specific partials on the same audio clock across stems."""
    pos = max(0, round(RATE*(note['time']-.012)))
    length = min(2496, signals.shape[1]-pos)
    if length < 256:
        return np.zeros(len(signals))
    fundamental = 440.*2**((note['midi']-69)/12)
    bins = np.rint(fundamental*np.arange(1,6)*4096/RATE).astype(int)
    bins = np.clip(bins[:,None]+np.arange(-2,3), 1, 2048)
    wave = signals[:,pos:pos+length]
    spectrum = np.fft.rfft(wave*np.hanning(length), n=4096, axis=-1)
    values = np.max(abs(spectrum[:,bins]), axis=2)
    return values @ np.array([1., .6, .42, .32, .25])


def check_register(raw, paths, tuning, limits):
    """Check pitches above a known instrument or hand range for an octave error.

    Retain a lower octave when its fundamental is present under a strong
    second harmonic or the same pitch recurs nearby. Avoid transcribing
    overtones as separate fingers. Mark these repairs for review.
    """
    for key, ranges in limits.items():
        samples = _decode(str(paths[key]), allow_silence=True)
        events = raw[key]
        kept = []
        for i,n in enumerate(events):
            t, pitch = n['time'], n['midi']
            highest = min((f for start,stop,f in ranges if start<=t<stop),default=24)
            if pitch <= max(tuning)+highest:
                kept.append(n)
                continue
            lower = pitch-12
            near = [m for m in events[max(i-24,0):i+25] if m['midi']==lower and abs(m['time']-t)<1.6]
            if any(abs(m['time']-t)<.10 for m in near):
                continue
            start = round(RATE*t)
            wave = samples[start:start+2800]
            if len(wave)<512:
                continue
            power = abs(np.fft.rfft(wave*np.hanning(len(wave)),n=8192))
            index = 440.*2**((lower-69)/12)*8192/RATE
            radius = max(2,round(index*.018))
            peak = max(power[round(index)-radius:round(index)+radius+1])
            if near or peak > .025*power.max():
                kept.append(dict(n, midi=lower, octaveAdjusted=True))
        raw[key] = kept


def reconcile(raw, paths):
    """Compare the strength of each attack. Do not partition a mono note list."""
    keys = [k for k in paths if k.startswith('guitar')]
    signals = [_decode(str(paths[k]), allow_silence=True) for k in keys]
    signals = np.stack([s[:min(map(len,signals))] for s in signals])
    results = {k:[] for k in keys}
    for i,key in enumerate(keys):
        for n in raw[key]:
            start = int(RATE*n['time'])
            segment = signals[:,start:start+int(.14*RATE)]
            if segment.shape[1] < 256:
                continue
            level = segment.std(axis=1)
            # A weak echo can still cause a confident pitch prediction when
            # a model normalizes its own input window. Check the full mix.
            if level[i] < .16*max(level):
                continue
            strength = _levels(signals, n)
            own = float(strength[i])
            others = float(max(np.delete(strength, i), default=0.))
            if own < 1.e-4 or own < .66*others:
                continue
            row = dict(n, separationDb=round(float(np.clip(20*np.log10(own/(others+1.e-6)),-60,60)),1))
            results[key].append(row)
    # Merge cross-source copies within one onset tolerance. Two strong,
    # independent unisons are retained if each has a distinct local attack.
    for pitch in {n['midi'] for notes in results.values() for n in notes}:
        rows = sorted(((n['time'],k,n) for k,ns in results.items() for n in ns if n['midi']==pitch),
                      key=lambda a:a[0])
        for j,(t,k,n) in enumerate(rows):
            if n.get('_remove'):
                continue
            for later,other,m in rows[j+1:]:
                if later-t>.075:
                    break
                if k==other or m.get('_remove'):
                    continue
                if n['separationDb']>3 and m['separationDb']>3 and later-t>.045:
                    continue
                winner = max((n,m), key=lambda a:a['separationDb']+6*a['confidence'])
                (m if winner is n else n)['_remove'] = True
                if winner is m:
                    break
    for k,ns in results.items():
        raw[k] = [n for n in ns if not n.get('_remove')]
    return raw


def set_grid(raw, beats):
    grid = np.arange(len(beats))*4
    def snap(t):
        return int(round(np.interp(t, beats, grid)))*120
    for part in raw.values():
        for chord in _attacks(part):
            tick = snap(chord[0]['time'])
            for n in chord:
                n['tick'] = tick
                n['ticks'] = max(120, snap(n['end'])-tick)


def arrange(raw, tuning, capo, bpm, meter, *, beats=None, players=(), names=None, zones=None, max_frets=None):
    """Build one playable tab per stereo source. Positions are physical frets.

    Optional neck zones describe intervals with a different physical nut,
    as on a double-neck guitar. The shared track uses physical fret numbers.
    """
    raw['bass'] = _bass_bleed(raw['bass'], sorted(
        [n for key in raw if key.startswith('guitar') for n in raw[key]], key=lambda n:n['time']))
    if beats is not None:
        offset = beats[0]
        set_grid(raw, beats)
    else:
        bpm,offset = _grid(raw,bpm)
        bpm,first,beats = apply_grid(raw,bpm,meter)
        if beats:
            offset = first
    parts = []
    for key, notes in raw.items():
        guitar = key.startswith('guitar')
        setup = tuning if guitar else BASS if key=='bass' else []
        name = (names or {}).get(key, key.replace('guitar','Guitar ').capitalize())
        if not guitar:
            notes = _voices(notes,key)
            if setup:
                notes = _assign(notes,setup,0,[])
        else:
            markers = players.get(key,[]) if players else []
            kept = []
            hints = []
            for n in notes:
                cues = [c for c in markers if c['time'] <= n['time'] < c['end']]
                if any(c.get('activity') == 0 and c.get('activityConfidence',0) >= .75 for c in cues):
                    continue
                kept.append(n)
                hand = next((c.get('fret') for c in cues if c.get('fret') is not None), None)
                if hand is not None:
                    n['handCenter'] = hand
                    hints.append((n['time'],hand))
                camera = any((c.get('activity') or 0) >= .7 for c in cues)
                n['assignment'] = 'inferred' if n.get('octaveAdjusted') else 'camera' if camera and n.get('separationDb',0)>=3 else (
                    'stereo' if n.get('separationDb',0)>=7 else 'inferred')
            notes = kept
            sections = (zones or {}).get(key,[])
            if any(f < capo or f > 12 for a,b,f in sections):
                raise ValueError('A neck capo must be at or above the track capo and at most 12.')
            # Treat a rolled chord that straddles a switch as a single shape.
            by_tick = {}
            for n in notes:
                nut = next((f for a,b,f in sections if a <= n['time'] < b), capo)
                by_tick.setdefault(n['tick'], nut)
            played = []
            for nut, run in groupby(notes,key=lambda n:by_tick[n['tick']]):
                group = [n for n in run if n['midi'] >= min(setup)+nut]
                if not group:
                    continue
                selected = [(t,f) for t,f in hints if group[0]['time'] <= t <= group[-1]['time']]
                limit = (max_frets or {}).get((key,nut), (max_frets or {}).get(key,24))
                if nut != capo:
                    # Use the known open position on the capoed neck between sightings.
                    selected += [(n['time'], n.get('handCenter',nut+1.5)) for n in group]
                voiced = _assign(group,setup,nut,selected,max_fret=limit)
                refine_positions(voiced,setup,nut,selected,max_fret=limit)
                if nut != capo:
                    for n in voiced:
                        n['fret'] += nut-capo
                        n['neckCapo'] = nut
                if voiced and played:
                    # Each neck was voiced independently. A change of neck ends
                    # the previous phrase even if the old string rings briefly.
                    first = voiced[0]
                    for old in reversed(played):
                        if old.get('neckCapo',capo) == nut:
                            break
                        old['end'] = min(old['end'],first['time'])
                        old['ticks'] = min(old['ticks'],first['tick']-old['tick'])
                played.extend(voiced)
            notes = played
        parts.append(dict(id=key, name=name, kind='guitar' if guitar else key,
                          capo=capo if guitar else 0, tuning=setup, notes=notes))
    return dict(bpm=bpm, offset=offset, beats=beats, meter=meter, tracks=parts,
                guitarSplit='spatial', notes=parts[0]['notes'])
