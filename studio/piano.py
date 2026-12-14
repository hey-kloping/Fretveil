"""Piano reading score. Keep performed seconds and written 480 PPQ time separate."""
from bisect import bisect_right
from collections import defaultdict
from itertools import groupby
from statistics import median

Q = 480
SIXTEENTH = 120
THIRD = 160


def _events(notes):
    events = defaultdict(list)
    for i, n in enumerate(notes):
        events[n['tick']].append(i)
    return sorted(events.items())


def _clock(song):
    beats = song.get('beats') or []
    duration = 60/song['bpm']

    def tick(t):
        if len(beats) < 2:
            return (t-song.get('offset', 0))*Q/duration
        b = min(len(beats)-2, max(0, bisect_right(beats, t)-1))
        return Q*(b+(t-beats[b])/(beats[b+1]-beats[b]))
    return tick


def _triplets(notes, events, clock, fixed):
    """Compare straight and three-part subdivisions using the actual attacks.

    A clear run can tolerate slightly late beats. Never fuse two attacks of
    the same key, and leave beats with an incompatible chord boundary alone.
    """
    candidates, strong = {}, set()
    for q, grouped in groupby(events, lambda e: e[0]//Q):
        start = Q*q
        if q in fixed:
            continue
        onsets = list(grouped)
        if len(onsets) not in (2, 3, 4):
            continue
        times = [(median(clock(notes[i]['time']) for i in ids)-start)/Q
                 for _, ids in onsets]
        slots = [round(t*3) for t in times]
        if min(slots) < 0 or max(slots) > 2:
            continue
        thirds = [abs(t-s/3) for t, s in zip(times, slots)]
        quarters = [abs(t-(x-start)/Q) for t, (x, _) in zip(times, onsets)]
        keys = [(s, notes[i]['midi']) for s, (_, ids) in zip(slots, onsets) for i in ids]
        if len(set(keys)) != len(keys) or len(set(slots)) < 2:
            continue
        complete = len(set(slots)) == 3
        # Listen for even spacing separately from the live player's phase.
        drift = [t-s/3 for t,s in zip(times,slots)]
        spread = max(drift)-min(drift)
        if max(thirds) > .16 or spread > .215:
            continue
        if complete and spread < .10 and sum(thirds)+.018 < sum(quarters):
            strong.add(q)
        candidates[q] = (complete, spread, dict(zip((x for x,_ in onsets), slots)))

    result = {}
    for q,(complete,spread,slots) in candidates.items():
        neighbors = sum(a in strong for a in (q-2, q-1, q+1, q+2))
        if ((q in strong and (neighbors or spread < .07))
                or (neighbors >= 2 and complete and spread < .17)
                or (neighbors and spread < .11 and complete)
                or (neighbors >= 2 and not complete and spread < .085)):
            result[q] = slots
    return result


def _rhythm(song, track, start, end):
    notes = track['notes']
    clock = _clock(song)
    events = _events(notes)
    fixed = {t//Q for t in [start]+[c['tick'] for c in song.get('chords', [])] if t%Q}
    triplets = _triplets(notes, events, clock, fixed)
    for tick, ids in events:
        q = tick//Q
        for i in ids:
            n = notes[i]
            n['sourceTick'], n['sourceTicks'] = tick, n['ticks']
            if q in triplets:
                n['tick'] = q*Q + triplets[q][tick]*THIRD

    # Cluster releases only when the *whole* cluster is within tolerance.
    # A later attack of the same pitch is always an upper limit.
    events = _events(notes)
    future = {}
    for pos in range(len(events)-1, -1, -1):
        tick, ids = events[pos]
        next_tick = events[pos+1][0] if pos+1 < len(events) else end
        step = THIRD if tick//Q in triplets else SIXTEENTH
        clusters = []
        for i in sorted(ids, key=lambda i: notes[i]['end']):
            n = notes[i]
            if not clusters or n['end']-clusters[-1][0]['end'] > .075:
                clusters.append([])
            clusters[-1].append(n)
        for group in clusters:
            target = median(clock(n['end']) for n in group)
            # A group close to a beat is easier to read with one common cutoff.
            unit = THIRD if int(target//Q) in triplets else SIXTEENTH
            release = round(target/unit)*unit
            beat = round(target/Q)*Q
            if len(group) > 1 and abs(beat-target) <= .63*unit:
                release = beat
            for n in group:
                p = n['midi']
                original_end = n['sourceTick']+n['sourceTicks']
                # A staccato dot shortens playback. Avoid also shortening its
                # written value on the basis of the same early decay.
                cutoff = (original_end if (n.get('staccato') or len(group)==1)
                          and original_end//Q not in triplets else release)
                stop = min(future.get(p, end), max(tick+step, cutoff))
                # A continuously rolling treble figure reads as legato triplets.
                # Keep long independent holds, basses and re-attacks intact.
                if (pos+1 < len(events) and tick//Q in triplets and p >= 60
                        and next_tick-tick == THIRD
                        and n['sourceTicks'] <= Q and not n.get('staccato')
                        and any(notes[j]['midi'] >= 60 for j in events[pos+1][1])):
                    stop = next_tick
                n['ticks'] = stop-tick
                future[p] = tick
                if n['ticks'] <= 0:
                    raise ValueError('Piano re-attack outside its written slot.')
    return sorted(triplets)


def _hands(notes):
    """Find a playable split, preferring continuity around the middle register."""
    held, previous = [], {}
    for tick, ids in _events(notes):
        held = [i for i in held if notes[i]['tick']+notes[i]['ticks'] > tick]
        pitches = sorted(ids, key=lambda i: notes[i]['midi'])

        def cost(k):
            value = 0
            hands = [[notes[i]['midi'] for i in held if notes[i]['hand'] == h]
                     for h in (0, 1)]
            for j,i in enumerate(pitches):
                p = notes[i]['midi']
                h = int(j < k)
                if (p < 60) != h:
                    value += 1 + .40*abs(59.5-p) + (3 if p >= 65 or p < 53 else 0)
                if p in previous and tick-previous[p][0] < Q*2 and h != previous[p][1]:
                    value += 1
                hands[h].append(p)
            for hand in hands:
                if hand:
                    value += .32*max(0,max(hand)-min(hand)-12)**1.6 + 3*max(0,len(hand)-5)
            if all(hands):
                value += max(0,max(hands[1])-min(hands[0]))*.8
            return value

        split = min(range(len(ids)+1), key=cost)
        for j,i in enumerate(pitches):
            n = notes[i]
            n['hand'] = int(j < split)
            previous[n['midi']] = tick,n['hand']
        held.extend(ids)


def _voices(notes, hand, bar):
    """Minimize ties and rests over overlapping notes, with lower stems down.

    Dynamic programming only retains live keys and whether the bar already
    needs a second layer. Settled paths have no bearing on future cuts.
    """
    ids = [i for i,n in enumerate(notes) if n['hand'] == hand]
    starts, releases = defaultdict(list), set()
    for i in ids:
        n = notes[i]
        starts[n['tick']].append(i)
        releases.add(n['tick']+n['ticks'])
    states = {((), False): (0., None)}
    prev = -1
    for tick in sorted(starts.keys() | releases):
        attacks = sorted(starts.get(tick, []), key=lambda i: notes[i]['midi'])
        best = {}
        for (active, two), (score, history) in states.items():
            held = [(i,v) for i,v in active if notes[i]['tick']+notes[i]['ticks'] > tick]
            ended = {v for i,v in active if notes[i]['tick']+notes[i]['ticks'] == tick}
            if tick//bar != prev:
                two = any(v for _,v in held)
            for k in range(len(attacks)+1):
                added = [(i,int(j<k)) for j,i in enumerate(attacks)]
                live = tuple(held+added)
                voices = {v for _,v in added}
                # A held pitch splits whenever *its own* layer changes.
                cuts = 0 if not tick%bar else sum(
                    1 + 4*(notes[i]['ticks'] >= 2*Q and notes[i]['tick']%Q == 0)
                    for i,v in held if v in voices|ended)
                upper = [notes[i]['midi'] for i,v in live if not v]
                lower = [notes[i]['midi'] for i,v in live if v]
                if max(len(lower),len(upper)) > 7:
                    continue
                extra = 1.6 if lower and not two else 0
                cross = min(1.35, .16*(max(lower)-min(upper))) if lower and upper else 0
                penalty = cuts+extra+max(0,cross)+.06*k
                if not upper and lower:
                    penalty += .18
                key = live, two or bool(lower)
                if key not in best or score+penalty < best[key][0]:
                    best[key] = score+penalty, (history, added)
        prev, states = tick//bar, best
    _, tree = min(states.values(), key=lambda x:x[0])
    while tree:
        tree, added = tree
        for i,v in added:
            notes[i]['voice'] = v


def _spell(pos, end, sounding):
    """Show the pulse on syncopations, use single values on strong beats."""
    room = end-pos
    if pos%Q and (room>Q or not sounding):
        room = min(room,Q-pos%Q)
    for value in (1,2,4,8,16):
        full = 4*Q//value
        if value != 16 and room >= full*3//2 and (sounding or not pos%Q):
            return full*3//2, value, 1
        if room >= full:
            return full, value, 0
    raise ValueError(f'Unsupported piano rhythm at tick {pos} before {end}.')


def _slice(notes, ids, a, b, boundaries):
    edges = {a,b}
    for i in ids:
        n = notes[i]
        edges.update((max(a,n['tick']), min(b,n['tick']+n['ticks'])))
    edges.update(x for x in boundaries if a < x < b)
    triplets = {x//Q for x in edges if x%SIXTEENTH}
    for q in triplets:
        edges.update(q*Q+j*THIRD for j in range(4))
    ordered = sorted(edges)
    beats = []
    for tick, stop in zip(ordered, ordered[1:]):
        sounding = [i for i in ids if notes[i]['tick'] <= tick < notes[i]['tick']+notes[i]['ticks']]
        sounding.sort(key=lambda i:notes[i]['midi'])
        while tick < stop:
            triple = tick//Q in triplets
            duration, value, dots = (THIRD,8,0) if triple else _spell(tick,stop,sounding)
            beats.append(dict(tick=tick,ticks=duration,value=value,dots=dots,
                              triplet=triple,notes=sounding))
            tick += duration
        if tick != stop:
            raise ValueError('Overlapping binary and triplet pulses.')
    return beats


def _engrave(song, track, start, count):
    notes = track['notes']
    bar = song['meter']*Q
    boundaries = {c['tick'] for c in song.get('chords', [])}
    parts = defaultdict(list)
    for i,n in enumerate(notes):
        for m in range(n['tick']//bar,(n['tick']+n['ticks']-1)//bar+1):
            parts[m,n['hand'],n['voice']].append(i)
    bars = []
    for m in range(count):
        voices = []
        for h in range(2):
            voices.append([_slice(notes, parts[m,h,v], max(start,m*bar), (m+1)*bar,
                                  boundaries if not h and not v else ())
                           for v in range(1+bool(parts[m,h,1]))])
        bars.append(voices)
    return bars


def arrange_piano(song, track, start, count):
    """Build matching GP, PDF and MIDI timing from performed note estimates."""
    notes = track['notes']
    for n in notes:
        if 'sourceTick' in n:
            n.update(tick=n['sourceTick'],ticks=n['sourceTicks'])
    bar = song['meter']*Q
    triplets = _rhythm(song,track,start,count*bar)
    _hands(notes)
    # The bass can stay in straight time under a rolling treble line.
    # Restore unambiguous half-beat releases in an otherwise undivided hand.
    moving = {(n['hand'], n['tick']//Q) for n in notes if n['tick']%Q}
    for n in notes:
        q, phase = divmod(n['tick']+n['ticks'], Q)
        if phase and n['sourceTick']+n['sourceTicks'] != q*Q+Q//2:
            moving.add((n['hand'], q))
    for n in notes:
        q = (n['tick']+n['ticks'])//Q
        if (q in triplets and (n['hand'],q) not in moving and
                n['sourceTick']+n['sourceTicks'] == q*Q+Q//2
                and n['tick'] < q*Q+Q//2 and n['tick']+n['ticks'] > q*Q):
            n['ticks'] = q*Q+Q//2-n['tick']
    for h in (0,1):
        _voices(notes,h,bar)
    track['pianoScore'] = dict(start=start, bars=_engrave(song,track,start,count),
                               pedals=track.get('pedals',[]), triplets=triplets)
    return track['pianoScore']


def engrave_edits(song, track, start, count):
    """Build notation without re-estimating or trimming any manual attacks."""
    notes = track['notes']
    track.pop('pianoScore', None)
    for n in notes:
        n.setdefault('hand', int(n['midi'] < 60))
        n.setdefault('voice', 0)
    # The legacy GP5 bridge handles rhythms outside the two supported grids.
    # Keep exact tick lengths in the project, preview and MIDI file.
    if any(n['tick'] < start or any(t%120 and t%160 for t in (n['tick'],n['tick']+n['ticks'])) for n in notes):
        return
    for hand in (0,1):
        for voice in (0,1):
            stops=[]
            for n in sorted(notes, key=lambda n:n['tick']):
                if (n['hand'],n['voice']) != (hand,voice):
                    continue
                stops=[t for t in stops if t>n['tick']]
                stops.append(n['tick']+n['ticks'])
                if len(stops)>7:
                    return
    try:
        bars = _engrave(song,track,start,count)
    except ValueError:
        return
    track['pianoScore'] = dict(start=start,bars=bars,pedals=track.get('pedals',[]))
