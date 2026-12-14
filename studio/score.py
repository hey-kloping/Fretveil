"""Guitar Pro scores and aligned instrumental parts from a 480 PPQ timeline."""

from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import unicodedata
from zipfile import BadZipFile, ZipFile

import guitarpro
from guitarpro import models as gp


PPQ = 480
GRID = PPQ // 4
GP_SCALE = gp.Duration.quarterTime // PPQ
# Fallback names, General MIDI program, zero-based channel, colour.
# The input order sets score order and which part carries the chord labels.
PARTS = {
    "guitar1": ("Guitar 1", 27, 0, (237, 129, 75)),
    "guitar2": ("Guitar 2", 25, 2, (49, 153, 145)),
    "guitar3": ("Guitar 3", 25, 10, (198, 128, 210)),
    "bass": ("Bass", 33, 4, (82, 130, 196)),
    "drums": ("Drums", 0, 9, (206, 164, 65)),
    "keys": ("Keys", 0, 6, (188, 106, 119)),
    "keys2": ("Keyboard 2", 4, 8, (145, 115, 185)),
    "female": ("Female vocal", 53, 12, (202, 85, 114)),
    "male": ("Male vocal", 53, 13, (57, 132, 169)),
    "harmony": ("Harmony", 52, 14, (135, 145, 75)),
}


for i in range(1,17):
    PARTS[f'midi{i}'] = (f'Part {i}', 0, i-1, (96,169,178))


def _text(value, limit=128):
    text = unicodedata.normalize("NFC", str(value or ""))
    text = "".join(c for c in " ".join(text.split()) if c.isprintable())
    # alphaTab writes titles and annotations inside GPIF CDATA sections.
    return text.replace("]]>", "]] >")[:limit].strip()


def _legacy(text):
    return text.encode("cp1252", "ignore").decode("cp1252").strip()


def _grid(tick, unit=GRID):
    return max(0, round(tick / unit) * unit)


def _attack_time(note):
    # Retain fine editor timing to a 64th. Quantize the release independently.
    unit = 30 if note.get("manual") or note.get("imported") else GRID
    tick = _grid(note["tick"], unit)
    return tick, max(unit, _grid(note["tick"] + note["ticks"], unit)-tick)


def _bend_points(curve):
    """Convert semitones to the quarter-tone units used by both GP readers."""
    points = []
    for position, semitones in curve or ():
        height = 2 * semitones
        if points and points[-1] == (position, height):
            continue  # A point peak can be written twice as a zero-length hold.
        if (int(position) != position or not 0 <= position <= 60
                or int(height) != height or not 0 <= height <= 12
                or points and position <= points[-1][0]):
            raise ValueError("Bends need increasing positions from 0 to 60 and rises of "
                             "0 to 6 semitones in half-semitone steps.")
        points.append((int(position), int(height)))
    if points and points[0][0] > 0:
        points.insert(0, (0, points[0][1]))
    if points and points[-1][0] < 60:
        points.append((60, points[-1][1]))
    return points


def _bend_window(note, start, end):
    """Clip one bend to this written beat. Adjacent ties share a boundary pitch."""
    curve = note["bend"]
    duration = note["end"] - note["start"]
    lo = 60 * (start - note["start"]) / duration
    hi = 60 * (end - note["start"]) / duration

    def height(x):
        for (a, y), (b, z) in zip(curve, curve[1:]):
            if x <= b:
                return round(y + (z - y) * (x - a) / (b - a))
        return curve[-1][1]

    points = [(0, height(lo))]
    for x, y in curve:
        if lo < x < hi:
            offset = min(59, max(1, round(60 * (x - lo) / (hi - lo))))
            points.append((offset, y))
    points.append((60, height(hi)))
    return points


def _bend_limit(points, length):
    """Add a tie if a single GPIF bend would lose a change of direction."""
    if length < 60 or len(points) < 3:
        return length
    heights = [y for _, y in points]
    for i, (x, y) in enumerate(points[1:-1], 1):
        # GPIF has one middle height. A dip followed by a second bend
        # needs another segment. Also, alphaTab reads a falling endpoint
        # as a simple release even if there is a higher peak in between.
        trough = heights[i - 1] > y <= heights[i + 1] and y < max(heights[i + 1:])
        release = heights[0] > heights[-1] and y == max(heights) and y > heights[0]
        # A stair-step rise or fall needs two separate ramp offsets.
        step = (y == heights[i + 1] and min(heights[0], heights[-1]) < y
                < max(heights[0], heights[-1]))
        if trough or release or step:
            # A sixty-fourth is the shortest regular GP5 duration.
            return max(30, min(length - 30, round(length * x / 60 / 30) * 30))
    return length


def _bend_segment(note, start, end):
    points = _bend_window(note, start, end)
    peak = max(y for _, y in points)
    if not peak and start == note["start"]:
        return None
    if len({y for _, y in points}) == 1:
        points = [points[0], points[-1]]
    # A pre-bend may be held before release. An upward bend can reach
    # pitch early. Encode the ramp's actual offsets, since GPIF readers
    # simplify intermediate points on a monotone bend.
    while len(points) > 2 and points[0][1] == points[1][1]:
        points.pop(0)
    while len(points) > 2 and points[-1][1] == points[-2][1]:
        points.pop()
    origin, destination = points[0][1], points[-1][1]
    if peak > max(origin, destination):
        # GPIF has two middle positions sharing a single peak height.
        tops = [p for p in points if p[1] == peak]
        points = [points[0], tops[0], tops[-1], points[-1]]
        kind = gp.BendType.bendRelease
    else:
        points = [points[0], points[-1]]
        if origin > destination:
            kind = gp.BendType.prebendRelease
        elif origin:
            kind = gp.BendType.prebend
        else:
            kind = gp.BendType.bend
    # The binary stores offsets out of 60 and a semitone as 50 units.
    # PyGuitarPro scales x by five and y by 25. Preserve fractional x
    # until its writer rounds in the file's native coordinate system.
    return gp.BendEffect(kind, peak * 25,
                         [gp.BendPoint(x * gp.BendEffect.maxPosition / 60, y) for x, y in points])


def _attacks(notes, capo, strings):
    # Only the strongest simultaneous attack can occupy a physical string.
    attacks = {}
    for note in notes:
        string, fret = int(note["string"]), int(note["fret"])
        if not (1 <= string <= strings and 0 <= fret <= 24 - capo):
            raise ValueError("A note falls outside the playable instrument range.")
        tick, length = _attack_time(note)
        group = attacks.setdefault(tick, {})
        confidence = float(note.get("confidence") or 0)
        if string not in group or confidence > group[string]["confidence"]:
            group[string] = dict(
                start=tick, end=tick + length, fret=fret, confidence=confidence,
                technique=note.get("technique"), let_ring=bool(note.get("letRing")),
                bend=_bend_points(note.get("bend")) if note.get("technique") == "bend" else [],
                vibrato=bool(note.get("vibrato")),
            )
    return attacks


def _effects(note, target, start, end):
    """Sustain markings follow ties. A transition leaves the final segment only."""
    technique = note["technique"]
    effect = gp.NoteEffect(
        letRing=note["let_ring"], vibrato=note["vibrato"] or technique == "vibrato",
        palmMute=technique == "palmMute",
        bend=_bend_segment(note, start, end) if note["bend"] else None,
    )
    if target:
        # Both formats derive hammer-on vs pull-off from the pitch change.
        # Ignore a stale marking if an edit no longer supports that direction.
        step = target["fret"] - note["fret"]
        effect.hammer = (technique == "hammer" and step > 0) or (technique == "pull" and step < 0)
        if technique == "slide" and step:
            # A shift slide keeps both attacks, unlike a single legato glide.
            effect.slides.append(gp.SlideType.shiftSlideTo)
    return effect


def _midi_attacks(notes, drums=False):
    """GP5 stores even non-fretted instruments in up to seven hidden lanes.

    A percussion value is its drum key. Pitched lanes all start at A0 and hold
    one sounding pitch per voice until release, so ties stay on the same lane.
    """
    attacks, lanes = {}, {}
    low, high = (35, 81) if drums else (21, 108)
    ordered = sorted(notes, key=lambda n: (_attack_time(n)[0], -float(n.get("confidence") or 0)))
    for n in ordered:
        tick, duration = _attack_time(n)
        midi = int(n["midi"])
        if not low <= midi <= high:
            raise ValueError("A note falls outside the supported drum kit or pitched staff range.")
        group = attacks.setdefault(tick, {})
        lanes = {k: v for k, v in lanes.items() if v["end"] > tick}
        fret = midi if drums else midi - 21
        lane = next((k for k, v in lanes.items() if v["fret"] == fret), None)
        if lane in group:
            continue
        if lane is None:
            # Preserve the newest attacks in very dense sustained passages.
            lane = min((k for k in range(1, 8) if k not in group),
                       key=lambda k: lanes[k]["end"] if k in lanes else 0, default=None)
        if lane is None:
            continue
        duration = GRID if drums else duration
        lanes[lane] = group[lane] = dict(start=tick, end=tick + duration, fret=fret)
    return attacks


def _duration(position: int, length: int) -> gp.Duration:
    """Prefer a single dotted value, splitting off-beat ties at beat lines."""
    if position % PPQ and length > PPQ:
        length = min(length, PPQ - position % PPQ)
    for value in (1, 2, 4, 8, 16, 32, 64):
        unit = 4 * PPQ // value
        if length >= 3 * unit // 2 and value not in (16, 64):
            return gp.Duration(value, isDotted=True)
        if length >= unit:
            return gp.Duration(value)
    raise ValueError("The score contains a duration shorter than a sixty-fourth.")


def _fill_voice(track, index, attacks, chords, pickup, first_tick):
    # Sweep starts, releases, chord changes and bar lines. Tie ringing notes
    # through other attacks, replacing them when a string is plucked again.
    boundaries = iter(sorted(attacks.keys() | chords.keys()))
    upcoming = next(boundaries, None)
    active = {}
    tick = first_tick
    for measure in track.measures:
        voice = measure.voices[index]
        bar = measure.length // GP_SCALE
        while tick < measure.number * bar:
            if tick == upcoming:
                active.update(attacks.get(tick, {}))
                upcoming = next(boundaries, None)
            stop = measure.number * bar
            if upcoming is not None:
                stop = min(stop, upcoming)
            # A whole-bar rest inside a pickup derives its duration from the
            # other parts, which are absent in a standalone file. Spell it out.
            if (pickup and tick == first_tick and not active and stop == bar
                    and (not first_tick or bar - tick >= 4 * PPQ)):
                stop = tick + PPQ
            if track.isPercussionTrack and active:
                # Notate the spacing of kit hits without tying their tails.
                for hit in active.values():
                    hit["end"] = min(stop, tick + PPQ - tick % PPQ)
            if active:
                stop = min(stop, min(n["end"] for n in active.values()))
            duration = _duration(tick % bar, stop - tick)
            for note in active.values():
                if note.get("bend"):
                    length = duration.time // GP_SCALE
                    points = _bend_window(note, tick, tick + length)
                    limit = _bend_limit(points, length)
                    if limit < length:
                        duration = _duration(tick % bar, limit)
            beat = gp.Beat(
                voice, start=gp.Duration.quarterTime + tick * GP_SCALE, duration=duration,
                text=chords.get(tick) if track.number == 1 else None,
                status=gp.BeatStatus.normal if active else gp.BeatStatus.rest,
            )
            next_tick = tick + duration.time // GP_SCALE
            following = attacks.get(next_tick, {})
            for string, note in active.items():
                kind = gp.NoteType.normal if note["start"] == tick else gp.NoteType.tie
                written = gp.Note(beat, value=note["fret"], string=string, type=kind)
                if note.get("technique") or note.get("let_ring") or note.get("vibrato"):
                    written.effect = _effects(note, following.get(string), tick, next_tick)
                beat.notes.append(written)
            voice.beats.append(beat)
            tick = next_tick
            active = {s: note for s, note in active.items() if note["end"] > tick}


def _voices(part):
    notes = part["notes"]
    if part["kind"] == "drums":
        return [_midi_attacks(notes, drums=True)]
    if part["kind"] == "vocal":
        return [_midi_attacks(notes)]
    if part["kind"] == "keys":
        if part.get("pianoScore"):
            # The two GP5 voices retain the original straight grid. The
            # native file gets the independent four-voice engraving below.
            notes = [n if n.get("manual") else dict(n, tick=n.get("sourceTick", n["tick"]),
                          ticks=n.get("sourceTicks", n["ticks"])) for n in notes]
        return [_midi_attacks([n for n in notes if bool(n.get("hand", n["midi"] < 60)) == left])
                for left in (False, True)]
    strings = 4 if part["kind"] == "bass" else 6
    if not (0 <= part["capo"] <= 12 and len(part["tuning"]) == strings
            and all(0 <= p <= 103 for p in part["tuning"])):
        raise ValueError("Check the capo and instrument tuning.")
    return [_attacks(notes, part["capo"], strings)]


def _parts(song):
    if "tracks" not in song:
        return [dict(song, id="guitar1", name="Guitar", kind="guitar")]
    return [track for track in song["tracks"] if track["id"] in PARTS]


def _sections(song):
    """Rehearsal marks are attached to whole bars, including a pickup."""
    result = {}
    for mark in song.get("sections", []):
        bar = int(mark.get("bar") or (mark.get("tick", 0) // (song["meter"] * PPQ) + 1))
        name = _text(mark.get("name"), 80)
        if bar > 0 and name:
            result[bar] = name
    return result


def write_score(song: dict, path: str) -> None:
    """Save a GP5 file. Offsets belong to the source movie, not to bar one."""
    _write_score(song, path, 0)


def _write_score(song, path, first_tick):
    meter = int(song["meter"])
    if not 2 <= meter <= 12:
        raise ValueError("Check the time signature.")
    parts = _parts(song)
    if not parts or ("tracks" not in song and not song["notes"]):
        raise ValueError("There are no guitar notes to export.")
    voices = [_voices(p) for p in parts]
    chords = {}
    for event in song.get("chords", []):
        name = _text(event["name"], 32).replace("♯", "#").replace("♭", "b")
        if _legacy(name):
            chords[max(first_tick, _grid(event["tick"]))] = _legacy(name)
    last = max((n["end"] for group in voices for attacks in group
                for notes in attacks.values() for n in notes.values()), default=0)
    last = max(last, max(chords, default=0) + GRID)
    if song.get('editorVersion'):
        last = max(last, song.get('bars',0)*meter*PPQ)
    for part in parts:
        if part.get("pianoScore"):
            last = max(last, len(part["pianoScore"]["bars"]) * meter * PPQ)
    key = gp.KeySignature((int(song.get("fifths", 0)), 0))
    marks = _sections(song)
    score = gp.Song(
        title=_legacy(_text(song.get("title"))) or "Guitar", tempo=round(song["bpm"]),
        tempoName="", measureHeaders=[], tracks=[], key=key,
    )
    # All parts share the same bars, including silent introductions and endings.
    beams = [2 * (meter // 4 + (i < meter % 4)) for i in range(4)]
    for number, tick in enumerate(range(0, last, meter * PPQ), 1):
        score.addMeasureHeader(gp.MeasureHeader(
            number=number, start=gp.Duration.quarterTime + tick * GP_SCALE,
            timeSignature=gp.TimeSignature(numerator=meter, beams=beams),
            keySignature=key,
            marker=gp.Marker(_legacy(marks[number])) if number in marks else None,
        ))
    beats = song.get("beats") or []
    pickup = bool(beats and beats[0] < 0)
    for i, (part, group) in enumerate(zip(parts, voices), 1):
        fallback, program, channel, color = PARTS[part["id"]]
        kind = part["kind"]
        fretted = kind in ("guitar", "bass")
        tuning = part["tuning"] if fretted else [0 if kind == "drums" else 21] * 7
        track = gp.Track(
            score, number=i, name=_legacy(_text(part.get("name"), 40)) or fallback,
            strings=[gp.GuitarString(j, int(p)) for j, p in enumerate(tuning, 1)],
            isPercussionTrack=kind == "drums", indicateTuning=fretted,
            offset=int(part.get("capo", 0)), color=gp.Color(*color),
            fretCount=24 if fretted else 87,
            channel=gp.MidiChannel(
                channel=part.get('channel',channel),
                effectChannel=part.get('channel',channel + 1 if fretted or part["id"] == "keys" else channel),
                instrument=part.get('program', program if "tracks" in song else 25),
            ),
        )
        score.tracks.append(track)
        track.settings.showRhythm = track.settings.tablature = fretted
        for voice, attacks in enumerate(group):
            _fill_voice(track, voice, attacks, chords if voice == 0 else {}, pickup, first_tick)
    guitarpro.write(score, path, version=(5, 1, 0))


def _save_native(data, path):
    # alphaTab 1.9 labels six-string guitars as Bass and writes a stray
    # '>' in MultiVoice. Keep the four-string bass label intact.
    with ZipFile(BytesIO(data)) as source, ZipFile(path, "w") as target:
        for entry in source.infolist():
            blob = source.read(entry)
            if entry.filename == "Content/score.gpif":
                title, end, body = blob.partition(b"]]>")
                body = body.replace(b"<MultiVoice>1></", b"<MultiVoice>1</")
                body = re.sub(
                    rb"(<Pitches>([\d ]+)</Pitches>(?:(?!</Property>).)*?<Instrument>)Bass</",
                    _tuning_label, body,
                )
                blob = title + end + body
            target.writestr(entry, blob)


def _tuning_label(match):
    count = len(match[2].split())
    name = {6: b"Guitar", 7: b"Undefined"}.get(count, b"Bass")
    return match[1] + name + b"</"


def _pickup_start(song, parts):
    """First sixteenth of the recorded pickup. Never trim an attack or chord change."""
    for part in parts:
        if part.get("pianoScore"):
            return int(part["pianoScore"]["start"])
    beats = song.get("beats") or []
    if not song.get("duration") or not beats or beats[0] >= 0:
        return 0
    for i, (left, right) in enumerate(zip(beats, beats[1:])):
        if left < 0 <= right:
            # Count only the grid before the recording. Keep any real silence
            # between the video start and the first played note.
            cut = _grid(PPQ * (i - left / (right - left)))
            cut = min(cut, int(song["meter"]) * PPQ - GRID)
            first = min((_grid(n["tick"]) for p in parts for n in p["notes"]), default=cut)
            # A chord already in effect at the start follows the cut forward.
            # Leave room for its label if the next change is close.
            labels = sorted({_grid(c["tick"]) for c in song.get("chords", [])})
            if len(labels) > 1:
                cut = min(cut, labels[1] - GRID)
            return min(first, cut)
    return 0


def _native_part(part):
    info = dict(kind=part["kind"], name=_text(part.get("name"), 40) or PARTS[part["id"]][0])
    if part["kind"] == "keys" and part.get("pianoScore"):
        info["pianoScore"] = part["pianoScore"]
        fields = ("tick", "ticks", "midi", "velocity", "dynamic", "staccato")
        info["notes"] = [{k: n[k] for k in fields if k in n} for n in part["notes"]]
    return info


def _convert(song, gp5_path, gp_path, separate):
    bridge = Path(__file__).with_name("score_native.mjs")
    parts = _parts(song)
    metadata = dict(title=_text(song.get("title")) or "Guitar", beats=song.get("beats") or [],
                    sections=_sections(song), fifths=song.get("fifths", 0),
                    tracks=[_native_part(p) for p in parts])
    try:
        with TemporaryDirectory() as tmp:
            # The legacy download retains its full-length first bar. Only the
            # private bridge input has a short first bar for GPIF Anacrusis.
            start = _pickup_start(song, parts)
            if start:
                gp5_path = Path(tmp) / "pickup.gp5"
                _write_score(song, gp5_path, start)
            command = ["node", str(bridge), str(gp5_path)]
            if separate:
                command.append(tmp)
            result = subprocess.run(
                command, input=json.dumps(metadata).encode(), capture_output=True,
                check=True, timeout=180,
            )
            _save_native(result.stdout, gp_path)
            if separate:
                for i, part in enumerate(parts):
                    data = (Path(tmp) / f"{i}.gp").read_bytes()
                    _save_native(data, Path(gp_path).with_name(part["id"] + ".gp"))
    except (OSError, BadZipFile, subprocess.SubprocessError) as exc:
        raise ValueError("Native .gp export failed. Open the .gp5 file in Guitar Pro 8.") from exc


def write_native_score(song: dict, gp5_path: str, gp_path: str) -> None:
    """Convert a completed GP5 to the Unicode .gp format and check its notes."""
    _convert(song, gp5_path, gp_path, False)


def write_band_scores(song: dict, folder) -> None:
    """Save the ensemble and a separate synchronized .gp for each player."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    write_score(song, folder / "score.gp5")
    _convert(song, folder / "score.gp5", folder / "score.gp", True)
