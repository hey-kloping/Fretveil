"""Draw a practice video from the same timed score used by the interactive player."""
from bisect import bisect_left, bisect_right
from functools import lru_cache
import math
from pathlib import Path
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFont

from .bends import page_phases, tone
from .timeline import Timeline, pitch

FONTS = Path(__file__).resolve().parents[1] / 'static' / 'fonts'
INK, MUTED, ACCENT = '#faf7f2', '#a9a8a7', '#ff8852'
BASE, PANEL, LINE = '#101112', '#1c1d1f', '#38393c'
BEND = '#80e7d1'
WIDTH, HEIGHT, FPS = 1920, 1080, 30
PART_COLORS = {
    'guitar2': ('#72d6bf', '#35645e'),
    'guitar3': ('#dca8ed', '#75597b'),
    'bass': ('#8dbbff', '#415d83'),
    'drums': ('#f3c875', '#7a613a'),
    'keys': ('#f3a1b5', '#774a55'),
    'keys2': ('#c2aafa', '#675886'),
}
KIT = {35: 'Kick', 36: 'Kick', 37: 'Rim', 38: 'Snare', 40: 'Snare',
       42: 'Hat', 44: 'Pedal', 45: 'Low tom', 46: 'Open hat', 47: 'Mid tom', 49: 'Crash',
       50: 'High tom', 51: 'Ride'}


@lru_cache(maxsize=64)
def font(size, weight=550, mono=False, cjk=False):
    if cjk:
        for path in ('/System/Library/Fonts/PingFang.ttc', '/Library/Fonts/Arial Unicode.ttf',
                     'C:/Windows/Fonts/msyh.ttc', '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'):
            if Path(path).is_file():
                return ImageFont.truetype(path, size)
    if mono:
        return ImageFont.truetype(FONTS / 'IBMPlexMono-Medium.ttf', size)
    face = ImageFont.truetype(FONTS / 'DMSans.ttf', size)
    face.set_variation_by_axes([min(40, size), weight])
    return face


def label(draw, xy, text, size=24, color=INK, weight=550, anchor='lm', mono=False):
    text = str(text).replace('♯', '#')
    draw.text(xy, text, font=font(size, weight, mono, any(ord(c) >= 0x3000 for c in text)),
              anchor=anchor, fill=color)


def clock(t):
    return f'{int(t)//60:02d}:{int(t)%60:02d}'


def bend_amount(points):
    return tone(max(y for _, y in points))


def _motion(draw, start, end):
    """Draw a TAB arrow at 4× resolution. Only a pre-bend is vertical."""
    x, y = start
    xx, yy = end
    span = abs(yy-y)
    tip = min(10, max(6, span*.65))
    side = min(5, tip*.6)
    sign = 1 if yy < y else -1
    finish = yy+sign*tip*.78
    # Cubic with a horizontal tangent at the fret and vertical at the head.
    path = []
    for i in range(33):
        t = i/32
        s = 1-t
        u = xx-(xx-x)*(s**3+.69*s*s*t)
        v = y+(finish-y)*(.96*s*t*t+t**3)
        path.append((4*u, 4*v))
    draw.line(path, BEND, 10, joint='curve')
    draw.polygon([(4*xx,4*yy), (4*(xx-side),4*(yy+sign*tip)),
                  (4*(xx+side),4*(yy+sign*tip))], BEND)


def _wave(draw, x, end, y):
    length = end-x
    cycles = max(2, round(length/11))
    draw.line([(4*(x+length*i/(cycles*20)), 4*(y+3*math.sin(math.pi*i/10)))
               for i in range(cycles*20+1)], BEND, 9, joint='curve')


def _stamp(image, layer, x, y):
    reduced = layer.resize((layer.width//4, layer.height//4), Image.Resampling.LANCZOS)
    image.paste(reduced, (round(x), round(y)), reduced)


def wave(image, x, y, length):
    layer = Image.new('RGBA', (4*(round(length)+4), 48))
    _wave(ImageDraw.Draw(layer), 2, length+2, 6)
    _stamp(image, layer, x-2, y-6)


def bend_symbol(image, levels, x, baseline, width, top, *, tied=False, vibrato=False, labels=True):
    """Engrave actions rather than graph the pitch samples over time."""
    peak = max(v for v, _ in levels)
    if not peak:
        if vibrato:
            wave(image, x, baseline-6, width)
        return
    pad = 20
    height = baseline-top
    layer = Image.new('RGBA', ((round(width)+2*pad)*4, (round(height)+2*pad)*4))
    d = ImageDraw.Draw(layer)
    # Stack partial bends above the staff, even on the lower strings.
    def position(value):
        return pad+(min(41, height)*(1-value/peak) if value else height)

    def interval(xx, yy, value, up):
        if value and labels:
            size = 17 if value == 2 else 20
            label(d, (4*xx,4*(yy+(-11 if up else 10))), tone(value),
                  size*4, BEND, 780, 'mm')

    steps = len(levels)-1
    start = levels[0][0]
    if start and not tied:
        _motion(d, (pad,pad+height), (pad,position(start)))
    if start:
        interval(pad, position(start), start, True)
    # Allocate enough horizontal space to recognize a quick release. Use
    # the remainder for dashed sustains and vibrato, never a sampling grid.
    shake = (min(56, width*.38) if levels[-1][0] else max(width*.35, width-steps*48-15)) if vibrato and steps else 0
    holds = [duration if value and duration >= 4 else 0 for value,duration in levels]
    if start:
        holds[0] = max(holds[0], 8)
    stride = min(44, (width-shake)/max(1, steps)) if sum(holds) else (width-shake)/max(1,steps)
    spare = width-shake-stride*steps
    xx = pad
    yy = position(start)
    for i,(value,_) in enumerate(levels):
        if i:
            y2 = position(value)
            _motion(d, (xx,yy), (xx+stride,y2))
            interval(xx+stride, y2, value, y2<yy)
            xx, yy = xx+stride, y2
        hold = spare*holds[i]/max(1,sum(holds))
        if vibrato and i == steps:
            _wave(d, xx+1, xx+hold+shake, yy)
        elif hold > 4:
            for j in range(2, round(hold)-1, 10):
                d.line((4*(xx+j),4*yy,4*(xx+min(j+6,hold-1)),4*yy), BEND, 7)
        xx += hold
    _stamp(image, layer, x-pad, top-pad)


def fitted(draw, x, y, text, width, size, weight, color, minimum=16):
    """Fit a complete chord symbol, including extensions and a slash bass."""
    text = text.replace('♯', '#')
    while size > minimum and font(size, weight).getlength(text) > width:
        size -= 1
    if font(size, weight).getlength(text) <= width:
        label(draw, (x, y), text, size, color, weight)


def part_label(draw, x, y, name, width, size, suffix=''):
    """Keep custom player names within their column, reserving the tab suffix."""
    cjk = any(ord(c) >= 0x3000 for c in name)
    while size > 15 and font(size, 670, False, cjk).getlength(name+suffix) > width:
        size -= 1
    face = font(size, 670, False, cjk)
    if face.getlength(name+suffix) > width:
        while name and face.getlength(name+'…'+suffix) > width:
            name = name[:-1]
        name += '…'
    label(draw, (x, y), name+suffix, size, weight=670)


class PartStrip:
    """A moving pitch strip, with its playhead fixed one second from the left."""
    left, now, right, speed = 1518, 1590, 1836, 72

    def __init__(self, track, row, template):
        self.kind = track['kind']
        self.bright, self.dim = PART_COLORS[track['id']]
        self.notes = sorted(track['notes'], key=lambda n: n['time'])
        self.starts = [n['time'] for n in self.notes]
        self.longest = max((n['end'] - n['time'] for n in self.notes), default=0)
        pitches = [n['midi'] for n in self.notes]
        self.low = min(pitches, default=0)
        self.span = max(5, max(pitches, default=0) - self.low)
        self.y = y = 495 + row * 41
        template.circle((1077, y), 5, self.bright)
        part_label(template, 1096, y, track['name'], 121, 22)
        template.rounded_rectangle((self.left, y-17, self.right, y+17), 6, fill='#151618')

    def draw(self, d, time):
        first = bisect_left(self.starts, time - 1 - max(.13, self.longest))
        last = bisect_right(self.starts, time + (self.right-self.now)/self.speed)
        active = {}
        for n in self.notes[first:last]:
            start, end = n['time'], n['end']
            if self.kind == 'drums':
                end = max(start+.13, end)
            a = max(self.left, round(self.now + (start-time)*self.speed))
            b = min(self.right, round(self.now + (end-time)*self.speed))
            if b <= a:
                continue
            y = self.y + 11 - round(22 * (n['midi'] - self.low) / self.span)
            live = start <= time < end
            if live:
                active[n.get('string', n['midi'])] = n
            color = self.bright if live else self.dim
            d.rounded_rectangle((a, y-2, b-1, y+2), 2, fill=color)
        d.line((self.now, self.y-15, self.now, self.y+15), '#e5dfd7', 2)
        active = sorted(active.values(), key=lambda n: n['midi'])
        if self.kind == 'drums':
            text = ' + '.join(KIT.get(n['midi'], 'Tom') for n in active)
        else:
            text = '  '.join(pitch(n['midi'], True) for n in active)
            if len(active) == 1 and 'fret' in active[0]:
                n = active[0]
                beats = n['ticks']/480
                text += f"   /   Fret {n['fret']}   /   {beats:g} {'beat' if beats == 1 else 'beats'}"
        fitted(d, 1220, self.y, text or '—', 277, 22, 580, self.bright if active else MUTED)


class PracticeVideo:
    """Cache the sheet until a page change, and the neck until a new fingering."""
    def __init__(self, song):
        self.song = song
        self.voices = [t for t in song.get('tracks',[]) if t.get('kind')=='vocal']
        self.vocal_page = False
        self.line = Timeline(song)
        self.per_page = max(1, min(4, 12 // song['meter']))
        self.page_ticks = self.line.bar * self.per_page
        self.sorted_notes = sorted(song['notes'], key=lambda n: n['tick'])
        self.ticks = [n['tick'] for n in self.sorted_notes]
        self.chords = sorted(song.get('chords', []), key=lambda c: c['time'])
        self.chord_times = [c['time'] for c in self.chords]
        self.chord_ticks = [c['tick'] for c in self.chords]
        self.template = Image.new('RGB', (WIDTH, HEIGHT), BASE)
        d = ImageDraw.Draw(self.template)
        title = song['title']
        face = font(40, 680, False, any(ord(c) >= 0x3000 for c in title))
        while title and face.getlength(title) > 1030:
            title = title[:-1]
        for i, half in enumerate((10, 19, 28, 16, 8)):
            x = 52 + i * 10
            d.rounded_rectangle((x, 57-half, x+6, 57+half), 3, fill=ACCENT)
        label(d, (124, 57), title + ('…' if title != song['title'] else ''), 40, weight=680)
        self.zones = song.get('tracks', [{}])[0].get('neckZones', [])
        if self.voices:
            label(d, (1870,57), f"G major    /    {song['meter']}/4    /    Live tempo", 26, MUTED, anchor='rm')
        elif not self.zones:
            label(d, (1870, 57), f"{song['tuningName']}    /    Capo {song['capo']}    /    "
                  f"{song['bpm']:g} BPM    /    {song['meter']}/4", 26, MUTED, anchor='rm')
        # A 16:9 well holds the uncropped source. Other aspect ratios are fitted by FFmpeg.
        d.rounded_rectangle((43, 105, 1012, 654), 8, fill='#28292b')
        d.rounded_rectangle((1036, 106, 1875, 653), 24, fill=PANEL, outline=LINE, width=2)
        if self.chords:
            label(d, (1074, 141), 'CHORD', 18, ACCENT, 700)
            d.line((1323, 138, 1323, 202), LINE, 2)
        else:
            label(d, (1076, 162), 'Fretboard', 31, weight=670)
            label(d, (1834, 162), 'Fret numbers', 23, MUTED, anchor='rm')
        others = [p for p in song.get('tracks', []) if p['id'] in PART_COLORS]
        self.strips = [PartStrip(p, (i+.5)*4/len(others)-.5, d) for i, p in enumerate(others)]
        line_y = 465 if self.strips else 524
        d.line((1075, line_y, 1835, line_y), LINE, 2)
        if not self.strips:
            label(d, (1076, 578), 'Sounding', 24, MUTED)
        d.rounded_rectangle((44, 680, 1875, 1025), 24, fill=PANEL, outline=LINE, width=2)
        if song.get('tracks'):
            part_label(d, 82, 720, song['tracks'][0]['name'], 222, 30, ' tab')
        else:
            label(d, (82, 720), 'Tablature', 30, weight=670)
        self.inferred = inferred = any(n.get('assignment') == 'inferred' for n in self.sorted_notes)
        if inferred:
            d.circle((1394, 720), 7, PANEL, ACCENT, 2)
            label(d, (1413, 720), 'Inferred player', 21, MUTED)
        if song.get('guitarSplit') == 'combined':
            label(d, (540, 720), 'Combined guitars  /  Player assignments unclear', 22, '#f3bc82', 580)
        else:
            kinds = {n.get('technique') for n in self.sorted_notes}
            if any(n.get('vibrato') for n in self.sorted_notes):
                kinds.add('vibrato')
            if 'bend' in kinds:
                bend_symbol(self.template, [(0,0),(2,0)], 531,733,22,707,labels=False)
            key = [v for k, v in [('bend','Bend'), ('hammer', 'H   Hammer-on'), ('pull', 'P   Pull-off'), ('slide', 'S   Slide'),
                                  ('vibrato', '~   Vibrato'), ('palmMute', 'PM   Palm mute')] if k in kinds]
            if any(n.get('letRing') for n in self.sorted_notes):
                key.append('LR   Let ring')
            if key:
                fitted(d, 564 if 'bend' in kinds else 533, 720, '     '.join(key), 805 if inferred else 986, 21, 610, '#7adacc')
        self.longest = max((n.get('ticks',120) for n in self.sorted_notes),default=120)
        label(d, (1833, 720), f"/  {clock(song['duration'])}", 23, MUTED, anchor='rm', mono=True)
        self.sheet_key = None
        self.left, self.right = 153, 1825
        self.dx = (self.right - self.left) / self.page_ticks
        self.page_start = 0
        self.neck_start = 0

    def _harmony(self, d, current, following):
        name = self.chords[current]['name'] if current >= 0 else '—'
        fitted(d, 1073, 184, name, 230, 45, 700, ACCENT)
        upcoming = self.chords[following:following + 3]
        if upcoming:
            label(d, (1358, 141), 'UP NEXT', 18, MUTED, 700)
            width = 480 / len(upcoming)
            for i, chord in enumerate(upcoming):
                x = round(1358 + width*i)
                fitted(d, x, 184, chord['name'], width-28, 31, 640, INK if not i else '#bebec0')
                if i:
                    d.line([(x-26, 177), (x-19, 184), (x-26, 191)], '#797b80', 2)
        else:
            label(d, (1358, 170), 'End of progression', 23, MUTED)
        # Align chord regions to the six-string tab below. Genuine gaps in the
        # harmonic analysis remain blank, including during count-ins and rests.
        for index, left, right in self.regions:
            active = current == index
            d.rounded_rectangle((left, 753, right, 792), 7, fill='#513125' if active else '#292b2f')
            if active:
                d.line((left+3, 792, right-3, 792), ACCENT, 3)
            fitted(d, left+9, 772, self.chords[index]['name'], right-left-13,
                   23, 700, ACCENT if active else '#d0d0d2')

    def _neck(self, d, live):
        frets = [n['fret'] for n in live.values() if n['fret']]
        # Keep the window still through runs, including intervening rests.
        if frets and (min(frets) <= self.neck_start or max(frets) > self.neck_start+12):
            low = max(0, max(frets)-12)
            high = min(min(frets)-1, 12)
            self.neck_start = min(high, 4*math.ceil(low/4))
        start = self.neck_start
        count = max(12, max(frets, default=0) - start)
        left, width = 1160, 586
        y, dy = (246, 31) if self.strips else (260, 37)
        step = width / count
        d.rounded_rectangle((left-4, y-18, left+width+5, y+5*dy+18), 6, fill='#2e2724')
        footer = y+dy*5+42
        location = 'Open' if live else 'Rest'
        if frets:
            lo, hi = min(frets), max(frets)
            location = f'Fret {lo}' if lo == hi else f'Frets {lo}–{hi}'
            d.rectangle((left+(lo-start-1)*step, y-17, left+(hi-start)*step, y+5*dy+17),
                        fill='#503729')
        fitted(d, 1060, footer, location, 102, 19, 640, ACCENT if live else MUTED)
        label(d, (1799, footer), 'Beats', 19, MUTED, 610, 'mm')
        for i in range(count + 1):
            x = round(left + i*step)
            d.line((x, y-18, x, y+dy*5+18), '#b8aa99' if i==0 and start==0 else '#625951',
                   7 if i==0 and start==0 else 3)
            if i == 0:
                continue
            fret = i + start
            center = x - step / 2
            label(d, (center, footer), fret, 20, ACCENT if fret in frets else MUTED, anchor='mm', mono=True)
            if fret % 12 in (0, 3, 5, 7, 9):
                for offset in ([1.5, 3.5] if fret % 12 == 0 else [2.5]):
                    d.circle((center, y+dy*offset), 6, '#796757')
        for i, midi in enumerate(self.song['tuning']):
            yy = y + dy*i
            d.line((left, yy, left+width, yy), '#b6aa96', 1+i//2)
            label(d, (1084, yy), pitch(midi), 22, MUTED, anchor='mm')
        for n in live.values():
            x = left + (n['fret'] - start - .5)*step if n['fret'] else left - 37
            yy = y + (n['string']-1)*dy
            inferred = n.get('assignment') == 'inferred'
            d.circle((x, yy), 15 if self.strips else 18, PANEL if inferred else ACCENT, ACCENT, 3)
            if n.get('bend'):
                edge = x+(15 if self.strips else 18)
                d.circle((x,yy), edge-x+1, outline=BEND, width=3)
                bend_symbol(self.overlay, [(0,0),(1,0)], edge, yy, 13, yy-22, labels=False)
            label(d, (x, yy), n['fret'], 19 if self.strips else 22,
                  ACCENT if inferred else BASE, 730, 'mm')
            d.rounded_rectangle((1762, yy-14, 1836, yy+14), 6, fill='#233837')
            label(d, (1799, yy), f"{n['ticks']/480:g}", 20, '#91e6d4', 700, 'mm')
        if self.strips:
            return
        notes = [pitch(m, True) for m in sorted(n['midi'] for n in live.values())]
        for i, name in enumerate(notes):
            x = 1280+i*93
            d.rounded_rectangle((x, 549, x+80, 606), 12, fill='#3c2b23')
            label(d, (x+40, 577), name, 25, ACCENT, 680, 'mm')
        if not notes:
            label(d, (1280, 578), 'Rest', 25, MUTED)

    def _bend_header(self, d, note):
        """Keep the entire gesture visible, even when the TAB changes page."""
        points = note['bend']
        levels = page_phases(points)
        action = 'Bend'
        if points[0][1]:
            action = 'Pre-bend'
            if len(levels)>1 and levels[1][0]>points[0][1]:
                action += f" {tone(points[0][1])} to {bend_amount(points)}"
        if any(a[0]>b[0] for a,b in zip(levels,levels[1:-1])):
            action += ' + re-bend'
        if len(levels)>1 and levels[-1][0] < levels[-2][0]:
            action += ' + release'
        if note.get('vibrato'):
            action += ' + vibrato'
        d.rectangle((511,691,1380 if self.inferred else 1574,748), PANEL)
        d.rounded_rectangle((524,695,700,744), 10, fill='#193a35')
        extent = min(96, max(42, (len(levels)-1)*39))
        bend_symbol(self.overlay, levels, 540, 735, extent, 705,
                    vibrato=note.get('vibrato'), labels=False)
        label(d, (664,720), bend_amount(points), 23, BEND, 780, 'mm')
        fitted(d, 721,720, f"{action}   /   String {note['string']}   /   Fret {note['fret']}",
               646 if self.inferred else 836, 23, 680, BEND)

    def _bend_marks(self, sheet, bends):
        d = ImageDraw.Draw(sheet)
        if self.vocal_page:
            label(d,(100,822),'TAB',18,BEND,700,'mm')
        for n in bends:
            start = (self.page_start-n['tick'])*60/n['ticks']
            stop = start+self.page_ticks*60/n['ticks']
            levels = page_phases(n['bend'], start, stop)
            tied = start>0
            anchor = self.left+max(60,n['tick']-self.page_start+60)*self.dx
            y = 855 if self.vocal_page else self.top+(n['string']-1)*self.dy
            if self.vocal_page or tied:
                name = f"({n['fret']})" if tied else str(n['fret'])
                d.rounded_rectangle((anchor-17,y-11,anchor+17,y+11),5,fill=PANEL)
                label(d, (anchor,y), name, 18, BEND if tied else INK, 680, 'mm')
            x = anchor if levels[0][0] else anchor+10
            right = self.left+(n['tick']+n['ticks']-self.page_start+60)*self.dx
            width = min(470, self.right+21-x, max(30, right-x-19))
            offset = 13 if levels[0][0] else 2 if self.vocal_page else 9
            bend_symbol(sheet, levels, x, y-offset, width, 818,
                        tied=tied, vibrato=n.get('vibrato') and stop>=60)


    def _sheet(self, page):
        self.page_start = page * self.page_ticks
        sheet = self.template.copy()
        d = ImageDraw.Draw(sheet)
        hi = bisect_left(self.ticks, self.page_start+self.page_ticks)
        visible = [n for n in self.sorted_notes[bisect_left(self.ticks, self.page_start-self.longest):hi]
                   if n['tick']+n.get('ticks',120) > self.page_start]
        bends = [n for n in visible if n.get('bend')]
        self.has_bends = bool(bends)
        self.top, self.dy = top, dy = (852,26) if bends else (818,32)
        for s in range(6):
            y = top + s * dy
            label(d, (100, y), pitch(self.song['tuning'][s]), 24, MUTED, anchor='mm', mono=True)
            d.line((self.left, y, self.right, y), '#66676a', 2)
        for i in range(self.per_page+1):
            bar = page * self.per_page + i
            x = self.left + self.line.bar*i*self.dx
            d.line((x, top, x, top+5*dy), '#878789', 2)
            if i < self.per_page and bar < self.line.bars:
                if not self.chords:
                    label(d, (x, 780), f'{bar+1:02d}', 21, MUTED, mono=True)
                for beat in range(1, self.song['meter']):
                    xx = x + 480*beat*self.dx
                    d.line((xx, top-11, xx, top+5*dy+11), '#343538', 1)
        # Duration bars continue through bar lines and onto the next page.
        for n in visible:
            self._articulation(sheet, d, n)
        if self.strips and not self.sorted_notes:
            d.rounded_rectangle((778, 866, 1142, 930), 12, fill=PANEL)
            label(d, (960, 898), 'No guitar notes detected', 24, MUTED, anchor='mm')
        self.regions = []
        lo = max(0, bisect_right(self.chord_ticks, self.page_start) - 1)
        hi = bisect_left(self.chord_ticks, self.page_start + self.page_ticks)
        for i in range(lo, hi):
            c = self.chords[i]
            end = c['tick'] + round((c['end']-c['time']) * self.song['bpm'] * 8)
            if i + 1 < len(self.chords):
                end = min(end, self.chord_ticks[i+1])
            x = self.left + max(0, c['tick']-self.page_start)*self.dx
            right = min(self.right, self.left + (end-self.page_start)*self.dx)
            if right-x > 10:
                self.regions.append((i, round(x), round(right)-4))
        if self.voices:
            self._vocal_sheet(d)
        if bends:
            self._bend_marks(sheet, bends)
        if not self.vocal_page:
            for n in visible:
                if n['tick'] >= self.page_start:
                    self._note(d, n, False)
        return sheet

    def _vocal_sheet(self, d):
        """Replace rests on the guitar staff with three readable vocal lines."""
        start, stop = self.page_start, self.page_start+self.page_ticks
        colors = {'female':('#ffad89','#523127'), 'male':('#8de3d6','#204742'),
                  'harmony':('#cdbaff','#393055')}
        self.vocal_boxes = []
        for track in self.voices:
            ns = [n for n in track['notes'] if n['tick']<stop and n['tick']+n['ticks']>start]
            self.vocal_boxes.append((track,ns))
        self.vocal_page = any(ns for _,ns in self.vocal_boxes)
        if not self.vocal_page:
            return
        d.rectangle((65,695,1565,749),PANEL)
        label(d,(82,720),'Duet + tab' if self.has_bends else 'Vocal lines',30,weight=670)
        section = next((s['name'] for s in reversed(self.song.get('sections',[]))
                        if s['tick']<stop and s['tick']<=start+840),'')
        fitted(d,530,720,section,890,23,600,'#bdbcbf')
        d.rectangle((61,795,1858,1007),PANEL)
        for j in range(self.per_page*self.song['meter']+1):
            x=self.left+round(j*480*self.dx)
            d.line((x,798,x,997), '#55555b' if j%self.song['meter']==0 else '#343437',1)
        self.blocks=[]
        top, row_height = (870, 45) if self.has_bends else (798,67)
        for i,(tr,ns) in enumerate(self.vocal_boxes):
            color,bg=colors[tr['id']]
            y=top+i*row_height+row_height//2
            label(d,(99,y),{'female':'F','male':'M','harmony':'BVs'}[tr['id']],22,color,700,'mm')
            if i<2:
                d.line((76,y+row_height//2,1825,y+row_height//2),'#39393d',1)
            if not ns:
                continue
            # Each simultaneous backing pitch gets an independent lane.
            ends=[]
            for n in ns:
                a,b=n['tick'],n['tick']+n['ticks']
                lane=next((j for j,end in enumerate(ends) if end<=a),len(ends))
                if lane==len(ends): ends.append(b)
                else: ends[lane]=b
                n['_row']=lane
            lanes=len(ends)
            for n in ns:
                lane=n.pop('_row')
                x=max(self.left,round(self.left+(n['tick']-start)*self.dx))+1
                end=min(self.right,round(self.left+(n['tick']+n['ticks']-start)*self.dx))-1
                mid=round(y+((lane+.5)/lanes-.5)*(row_height-5))
                if lanes==1:
                    center={'female':66,'male':57,'harmony':66}[tr['id']]
                    span = 5 if self.has_bends else 12
                    mid-=max(-span,min(span,n['midi']-center))
                h=min(16 if self.has_bends else 18,round((row_height-9)/(2*lanes))-1)
                box=(x,mid-h,end,mid+h)
                text=pitch(n['midi'],True)
                block=(n,box,text,color,bg)
                self.blocks.append(block)
                self._vocal_note(d,block,False)

    @staticmethod
    def _vocal_note(d, block, active):
        n,box,text,color,bg=block
        x,top,end,bottom=box
        size=min(bottom-top-1,21)
        if end<=x:
            return
        d.rounded_rectangle(box,5,color if active else bg)
        if end-x>13:
            fitted(d,x+3,(top+bottom)//2,text,end-x-5,size,660,BASE if active else color,12)

    def _articulation(self, sheet, d, n):
        x = self.left + (n['tick'] - self.page_start + 60)*self.dx
        end = x + n.get('ticks', 120)*self.dx
        y = self.top + (n['string']-1)*self.dy
        kind = n.get('technique')
        mark = {'hammer':'H', 'pull':'P', 'slide':'S', 'vibrato':'~', 'palmMute':'PM'}.get(kind)
        if n.get('vibrato') and not mark and not n.get('bend'):
            mark = '~'
        color = '#79dcca'
        right = min(self.right, end-13)
        if (n.get('ticks',120) >= 240 or n.get('letRing')) and right > x+11:
            left = max(self.left, x)
            tint = color if n.get('letRing') else '#91a3b5'
            d.line((left,y,right,y), tint, 3)
            d.line((right,y-4,right,y+4), tint, 2)
        if n.get('bend'):
            return
        if mark == '~':
            left = max(self.left,x+8)
            wave(sheet,left,y-16,max(18,right-left))
            return
        if n['tick'] < self.page_start:
            return
        if n.get('letRing') and not mark:
            mark = 'LR'
        if not mark:
            return
        # Leave the fret numbers unobscured, even in a sixteenth-note run.
        link = mark in ('H','P','S')
        stop = min(self.right, end)
        mid = min(self.right-9, (x+stop)/2 if link else x+19)
        if link and stop-x > 25:
            d.arc((x+3,y-15,stop-3,y+7), 193,347,fill=color,width=2)
        tw = 11 if len(mark)>1 else 7
        mark_y = y-(20 if link and stop-x < 42 else 13)
        d.rounded_rectangle((mid-tw,mark_y-8,mid+tw,mark_y+7), 4, fill='#1d3836')
        label(d,(mid,mark_y),mark,14,color,740,'mm')

    def _note(self, d, n, playing):
        x = self.left+(n['tick']-self.page_start+60)*self.dx
        y = self.top+(n['string']-1)*self.dy
        w = 17 if n['fret'] >= 10 else 13
        h = 13 if self.has_bends else 15
        d.rounded_rectangle((x-w, y-h, x+w, y+h), 7, fill=ACCENT if playing else PANEL,
                            outline=BEND if n.get('bend') else None,width=2)
        label(d, (x, y), n['fret'], 21 if self.has_bends else 24, BASE if playing else INK, 730, 'mm')
        if n.get('assignment') == 'inferred':
            d.circle((x-w+2, y-11), 4, PANEL, ACCENT, 2)

    def frame(self, time):
        tick = self.line.tick(time)
        page = int(tick // self.page_ticks)
        if self.sheet_key != page:
            self.sheet_key = page
            self.sheet = self._sheet(page)
            self.state = None
        live = self.line.sounding(time)
        bar = int(tick // self.line.bar) + 1
        following = bisect_right(self.chord_times, time)
        current = following - 1
        if current >= 0 and time >= self.chords[current]['end']:
            current = -1
        nut = next((f for a,b,f in self.zones if a <= time < b), 0)
        key = (bar, int(time), current, following, nut, tuple(n['tick']*8+n['string'] for n in live.values()))
        if self.vocal_page:
            singing=[b for b in self.blocks if b[0]['time']<=time<b[0]['end']]
            key += (tuple(b[1] for b in singing),)
        if key != self.state:
            self.state = key
            self.overlay = self.sheet.copy()
            d = ImageDraw.Draw(self.overlay)
            if self.zones:
                position = f"Upper neck   /   Capo {nut}   /   Physical frets" if nut else "Lower neck   /   No capo"
                label(d, (1870,57), position+f"    /    {self.song['bpm']:g} BPM    /    {self.song['meter']}/4",
                      25, MUTED, anchor='rm')
            if self.chords:
                self._harmony(d, current, following)
            self._neck(d, live)
            label(d, (325, 720), f"Bar {bar} of {self.line.bars}", 24, ACCENT)
            label(d, (1705, 720), clock(time), 23, INK, anchor='rm', mono=True)
            if self.vocal_page:
                for block in singing:
                    self._vocal_note(d,block,True)
            else:
                for n in live.values():
                    if self.page_start <= n['tick'] < self.page_start + self.page_ticks:
                        self._note(d, n, True)
            active_bend = next((n for n in live.values() if n.get('bend')), None)
            if active_bend:
                self._bend_header(d, active_bend)
        frame = self.overlay.copy()
        d = ImageDraw.Draw(frame, 'RGBA')
        for strip in self.strips:
            strip.draw(d, time)
        x = min(self.right, self.left+(tick-self.page_start+(0 if self.vocal_page else 60))*self.dx)
        marker = 796
        d.rounded_rectangle((x-16, marker+3, x+16, 998), 8, fill=(255,135,80,40))
        if self.has_bends:
            d.polygon(((x-8, 1011), (x+8, 1011), (x, 1003)), ACCENT)
        else:
            d.polygon(((x-8, marker), (x+8, marker), (x, marker+8)), ACCENT)
        d.line((x, marker+4, x, 997), (255,145,80,105), 2)
        d.rectangle((0, HEIGHT-7, WIDTH, HEIGHT), LINE)
        d.rectangle((0, HEIGHT-7, WIDTH*time/self.song['duration'], HEIGHT), ACCENT)
        return frame


def guitar_view(song, part):
    """Feature a chosen player and keep the other instruments on the timeline."""
    tracks = song['tracks'][:]
    index = next(i for i, t in enumerate(tracks) if t['id']==part and t['kind']=='guitar')
    if index and tracks[0]['kind']!='guitar':
        tracks.insert(0,tracks.pop(index))
    elif index:
        tracks[0], tracks[index] = dict(tracks[index], id='guitar1'), dict(tracks[0], id=part)
    return dict(song, notes=tracks[0]['notes'], tracks=tracks, capo=tracks[0]['capo'],
                tuning=tracks[0]['tuning'])


def render_video(song, source, dst, progress):
    view = PracticeVideo(song)
    total = math.ceil(song['duration'] * FPS)
    # The movie and all five parts follow the source's own clock and audio.
    graph = ('[1:v]scale=960:540:force_original_aspect_ratio=decrease:force_divisible_by=2,'
             'pad=960:540:(ow-iw)/2:(oh-ih)/2:color=0x0b0c0d,setsar=1[film];'
             '[0:v][film]overlay=x=48:y=110:eof_action=repeat:format=yuv420[v]')
    args = ['ffmpeg', '-nostdin', '-y', '-v', 'error', '-f', 'rawvideo', '-s', '1920x1080',
            '-pix_fmt', 'rgb24', '-r', str(FPS), '-i', 'pipe:0', '-i', str(source),
            '-filter_complex', graph, '-map', '[v]', '-map', '1:a:0', '-c:a', 'copy',
            '-c:v', 'libx264', '-threads', '6', '-preset', 'veryfast', '-crf', '17',
            '-t', str(song['duration']), '-movflags', '+faststart', '-metadata', 'title='+song['title']]
    with tempfile.TemporaryFile() as log, subprocess.Popen(
        [*args, str(dst)], stdin=subprocess.PIPE, stderr=log
    ) as process:
        try:
            for i in range(total):
                if i % 12 == 0:
                    progress(i / total, 'Rendering the practice video')
                process.stdin.write(view.frame(i / FPS).tobytes())
            process.stdin.close()
        except BrokenPipeError:
            pass
        except BaseException:
            process.kill()
            raise
        if process.wait():
            log.seek(0)
            raise RuntimeError('FFmpeg could not render the video. ' + log.read(2000).decode(errors='replace'))
    progress(1, 'Practice video ready')
