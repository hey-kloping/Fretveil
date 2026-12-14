"""Choose playable strings for already detected pitches using hand position."""
from bisect import bisect_left, bisect_right
from itertools import combinations, groupby
from math import isfinite
from statistics import median
from collections import Counter


def _guide(hints, capo, manual):
    # Hints locate the hand on the physical neck. Tab numbers start at the capo.
    samples = sorted((t, max(0., fret - capo)) for t, fret in hints
                     if isfinite(t) and isfinite(fret) and 0 <= fret <= 24)
    if not samples:
        return None
    times, frets = zip(*samples)

    def position(t):
        if manual:
            # A manually selected section stays in force until the next one.
            return frets[max(0, bisect_right(times, t) - 1)]
        i = bisect_left(times, t)
        nearest = min(range(max(0, i-1), min(len(times), i+1)), key=lambda j: abs(times[j]-t))
        if abs(times[nearest] - t) > 2.5:
            return None
        # Use a short median rather than inventing in-between frets during
        # jumps. A single bad frame shouldn't force two rapid position shifts.
        left, right = max(0, nearest-1), min(len(times), nearest+2)
        values = [frets[k] for k in range(left, right) if abs(times[k]-times[nearest]) < 1.6]
        return median(values) if len(values) == 3 else frets[nearest]

    return position


def _stabilize(groups, positions, tuning, capo):
    """Pool hand evidence across fast repeated figures and compact scale runs."""
    start = 0
    for end in range(1, len(groups)+1):
        if (end < len(groups) and positions[end] is not None and positions[end-1] is not None
                and groups[end][0]['time'] - groups[end-1][0]['time'] < .42
                and groups[end][0]['time'] - groups[start][0]['time'] < 12):
            continue
        phrase = groups[start:end]
        centers = positions[start:end]
        start = end
        if len(phrase) < 6 or None in centers or max(centers)-min(centers) > 5:
            continue
        pitches = [max(g, key=lambda n: n.get('confidence', 1.))['midi'] for g in phrase]
        low, high = min(pitches), max(pitches)
        if (high-low <= 4 and len(set(pitches)) >= 2 and
                max(Counter(pitches).values()) >= len(phrase)/3):
            # A repeated close figure normally stays in one position even
            # when the fingertips disappear behind the neck now and then.
            # Fretted repetitions give a stronger location cue than an
            # open string (which can be played with the hand anywhere).
            # Require several samples to move a whole phrase as one.
            first = end - len(phrase)
            if low in [pitch+capo for pitch in tuning]:
                pressed = [p for p in centers if p >= 4]
                if len(pressed) >= len(centers)/3:
                    centers = pressed
                elif pressed:
                    continue
            positions[first:end] = [median(centers)] * len(phrase)
        elif high-low >= 16:
            # A fast scale does not usually move by five frets between
            # adjacent notes. Damp jitter without overriding a genuine shift.
            mid = median(centers)
            for i, p in enumerate(centers, end-len(phrase)):
                positions[i] = .5*(p+mid)


def _options(group, tuning, capo, max_fret=24):
    """One distinct string per pitch, with an escape for existing crossed shapes."""
    original = tuple((n['string'], n['fret']) for n in group)
    yield original
    for strings in combinations(range(len(tuning)), len(group)):
        shape = tuple((s+1, n['midi']-tuning[s]-capo) for s, n in zip(strings, group))
        if shape == original or any(not 0 <= f <= max_fret-capo for _, f in shape):
            continue
        held = [f for _, f in shape if f]
        if not held or max(held)-min(held) <= 5:
            yield shape


def _cost(group, shape, position, manual):
    frets = [f for _, f in shape if f]
    span = max(frets) - min(frets) if frets else 0
    cost = .12 * span + .5 * max(0, span-3)**2
    for n, (string, fret) in zip(group, shape):
        # Keep the previous solution when the visual evidence is ambiguous.
        cost += .28 * (n['string'] != string)
        distance = abs(fret-position) if fret else max(0, position-1.5)
        cost += (1.6 if manual else .43) * max(0, distance-1.1)
    return cost


def _movement(previous, shape, group, last, time):
    """Prefer common tones and avoid cutting short another ringing string."""
    cost = 0.
    for (s, f), n in zip(shape, group):
        for (prior_s, prior_f), p in zip(previous, last):
            if prior_s == s:
                cost += min(1.2, 5 * max(0, p['end']-time-.06))
            elif n['midi'] == p['midi']:
                cost += .7
            if len(previous) == len(shape) == 1:
                step = abs(n['midi']-p['midi'])
                cost += .12 * abs(prior_s-s)
                if prior_f and f:
                    cost += .12 * max(0, abs(f-prior_f)-3)
                if step <= 3 and prior_s != s:
                    cost += .2
    return cost * min(1, max(0, 1.3-(time-last[0]['time'])))


def refine_positions(notes, tuning, capo, hints, *, manual=False, max_fret=24):
    """Refine assigned notes in place before inferring playing techniques.

    Hints are (seconds, physical fret center) pairs. Automatic estimates expire
    in camera gaps. Manual positions are step changes at the supplied times.
    """
    guide = _guide(hints, capo, manual) if hints else None
    if not guide or not notes:
        return notes
    ordered = sorted(notes, key=lambda n: (n['tick'], -n['midi']))
    groups = [list(g) for _, g in groupby(ordered, key=lambda n: n['tick'])]
    centers = [guide(min(n['time'] for n in g)) for g in groups]
    if not manual:
        _stabilize(groups, centers, tuning, capo)
    previous, last = [(0., ())], []
    history = []
    for group, position in zip(groups, centers):
        time = min(n['time'] for n in group)
        choices, links = [], []
        for shape in _options(group, tuning, capo, max_fret):
            if position is None and choices:
                break
            best, index = min((score + (_movement(prev, shape, group, last, time) if last else 0.), i)
                              for i, (score, prev) in enumerate(previous))
            if position is not None:
                best += _cost(group, shape, position, manual)
            choices.append((best, shape))
            links.append(index)
        history.append((group, choices, links))
        previous, last = choices, group

    index = min(range(len(previous)), key=lambda i: previous[i][0])
    upcoming = {}
    for group, choices, links in reversed(history):
        for n, (s, f) in zip(group, choices[index][1]):
            n.update(string=s, fret=f)
            # Re-plucking a string releases its previous note. Sustain other
            # strings except where a new position makes holding them impossible.
            for string, later in upcoming.items():
                if later['tick'] > n['tick'] and (string == s or
                        (f and later['fret'] and abs(f-later['fret']) > 6)):
                    n['ticks'] = min(n['ticks'], later['tick']-n['tick'])
                    n['end'] = min(n['end'], later['time'])
        upcoming.update((n['string'], n) for n in group)
        index = links[index]
    return notes
