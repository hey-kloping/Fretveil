"""Map performance seconds to the score using actual attacks as time anchors."""
from bisect import bisect_right
from collections import defaultdict
from statistics import median

PITCHES = 'C C♯ D D♯ E F F♯ G G♯ A A♯ B'.split()


def pitch(midi: int, octave=False):
    return PITCHES[midi % 12] + (str(midi // 12 - 1) if octave else '')


def all_notes(song):
    return (n for track in song.get('tracks', [song]) for n in track['notes'])


def anchors(song):
    if song.get('beats'):
        return [[t, i*480] for i,t in enumerate(song['beats'])]
    times = defaultdict(list)
    for note in all_notes(song):
        times[note['tick']].append(note['time'])
    points = []
    for tick in sorted(times):
        when = median(times[tick])
        if not points or when > points[-1][0]:
            points.append([when, tick])
    return points or [[song.get("offset", 0), 0]]


class Timeline:
    def __init__(self, song):
        self.song = song
        self.speed = song['bpm'] * 8  # 480 ticks per quarter / 60 seconds
        self.anchors = song.get('anchors') or anchors(song)
        self.times = [a[0] for a in self.anchors]
        self.grid = [a[1] for a in self.anchors]
        self.notes = sorted(song['notes'], key=lambda n: n['time'])
        self.starts = [n['time'] for n in self.notes]
        self.bar = song['meter'] * 480
        last_note = max((n['tick'] + n['ticks'] for n in all_notes(song)), default=0)
        last_chord = max((c['tick'] + 120 for c in song.get('chords', [])), default=1)
        self.bars = (max(last_note, last_chord)-1) // self.bar + 1
        self.longest = max(.13, max((n['end'] - n['time'] for n in self.notes), default=0))

    def tick(self, time):
        i = bisect_right(self.times, time)
        t, k = self.anchors[max(i-1, 0)]
        rate = self.speed
        if 0 < i < len(self.times):
            t2, k2 = self.anchors[i]
            rate = (k2 - k) / (t2 - t)
        return max(0, min(self.bars * self.bar - 1, k + (time - t) * rate))

    def seconds(self, tick):
        i = bisect_right(self.grid, tick)
        t, k = self.anchors[max(i-1, 0)]
        rate = self.speed
        if 0 < i < len(self.grid):
            t2, k2 = self.anchors[i]
            rate = (k2-k)/(t2-t)
        return max(0, min(self.song['duration'], t+(tick-k)/rate))

    def sounding(self, time):
        start = bisect_right(self.starts, time - self.longest)
        end = bisect_right(self.starts, time)
        return {n['string']: n for n in self.notes[start:end]
                if time < n['end']}
