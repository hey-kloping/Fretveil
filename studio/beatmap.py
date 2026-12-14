"""Map a live rhythm section to a shared score, allowing modest tempo drift."""
import numpy as np
from scipy.ndimage import gaussian_filter1d

from .transcribe import _attacks

RATE = 100


def track_beats(raw, bpm, meter):
    step = 60 * RATE / bpm
    attacks = [n for notes in raw.values() for n in notes]
    seconds = max(n['end'] for n in attacks)
    first = min(n['time'] for n in attacks)
    if seconds < 12 or len(raw['drums']) < 10:
        return []
    length = int(np.ceil(seconds * RATE)) + 1
    hits = np.zeros(length)
    kick = np.zeros(length)
    back = np.zeros(length)
    for key, notes in raw.items():
        for group in _attacks(notes):
            i = int(round(group[0]['time'] * RATE))
            pitches = {n['midi'] for n in group}
            if key == 'drums':
                hits[i] += 1.6
                if 36 in pitches:
                    kick[i] += 1.3
                if 38 in pitches:
                    back[i] += 1.6
            else:
                hits[i] += 1. if key == 'bass' else .36
                if key == 'bass':
                    kick[i] += 1
    def curve(x):
        return gaussian_filter1d(x, .042*step)*(.10*step)
    local = curve(hits)
    x = np.arange(length)
    # Include supporting eighth-note activity without allowing it to dominate.
    score = np.minimum(local, 3) + .25*np.interp(x+.5*step, x, local, right=0)
    advance = np.arange(round(.86*step), round(1.14*step)+1)
    penalty = .18 + 1.7*((advance - step)/(.08*step))**2
    # Each batch only depends on completed batches.
    width = advance[0]
    best = np.zeros(length+advance[-1])
    prev = np.zeros(length, dtype=int)
    for i in range(0,length,width):
        block = x[i:i+width]
        choices = best[block[:, None]-advance] - penalty
        arg = np.argmax(choices, axis=1)
        weight = choices[np.arange(len(arg)),arg]
        best[block] = score[block] + np.maximum(0,weight)
        prev[block] = np.where(weight > 0, block-advance[arg], -1)
    last = int(np.argmax(best[:length]))
    beats = []
    while last >= 0:
        beats.append(last)
        last = int(prev[last])
    beats = np.array(beats[::-1])
    if len(beats) < 8 or beats[-1]-beats[0] < .65*(seconds-first)*RATE:
        return []
    # Weight early downbeats more, with a bonus for a full-band entry.
    spans = np.arange(len(beats))
    strong, weak = curve(kick)[beats], curve(back)[beats]
    weights = 1/(1+spans/28)
    support = strong - .9*weak + .25*local[beats]
    phase_scores = []
    for b in range(meter):
        pos = (spans-b) % meter
        value = support * (pos==0)
        if meter == 4:
            value += .28*support*(pos==2) + .65*(weak-.25*strong)*(pos%2==1)
        phase_scores.append(np.sum(value*weights)+1.9*support[b] if b<len(beats) else -1e3)
    phase = int(np.argmax(phase_scores))
    beats = beats.astype(float)
    # Smooth deviations from a straight grid, preserving the slope at the edges.
    grid = step*spans
    beats = (grid + gaussian_filter1d(beats-grid, .85, mode='nearest'))/RATE
    # Retain pickups by starting in a partially silent bar. Source time may
    # be negative for those leading rests. Interactive seeking clamps at 0.
    if beats[phase] - first > (60/bpm)*.19:
        phase -= meter
    if phase < 0:
        beats = np.r_[beats[0]+np.arange(phase,0)*60/bpm,beats]
    elif phase:
        beats = beats[phase:]
    if beats[0] - first > .22*(60/bpm):
        count = meter * int(np.ceil((beats[0]-first)/(meter*60/bpm)))
        beats = np.r_[beats[0]+np.arange(-count,0)*60/bpm,beats]
    beats = np.r_[beats, np.arange(beats[-1]+60/bpm,seconds+2*60/bpm,60/bpm)]
    return beats.round(5).tolist()


def apply_grid(raw, bpm, meter):
    beats = track_beats(raw, bpm, meter)
    first = min(n['time'] for part in raw.values() for n in part)
    if not beats:
        # Short takes are already quantized by band._grid.
        n = min((n for part in raw.values() for n in part),key=lambda n:n['time'])
        return bpm, max(0,first-n.get('tick',0)/(bpm*8)), []
    ticks = np.arange(len(beats))*4
    def snap(t):
        return int(round(np.interp(t, beats, ticks)))*120
    for part in raw.values():
        for group in _attacks(part):
            tick = snap(group[0]['time'])
            for n in group:
                n['tick'] = tick
                n['ticks'] = max(120, snap(n['end'])-tick)
    return bpm, beats[0], beats
