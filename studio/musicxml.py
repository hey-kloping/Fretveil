"""MusicXML 3.0 partwise scores, built on demand from saved Fretveil timelines."""
from collections import defaultdict
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from .midi import _tempo_map
from .score import PARTS, PPQ, _parts, _pickup_start, _sections, _text


HEADER = (b'<?xml version="1.0" encoding="UTF-8"?>\n'
          b'<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 3.0 Partwise//EN" '
          b'"http://www.musicxml.org/dtds/partwise.dtd">\n')
TYPES = {1: "whole", 2: "half", 4: "quarter", 8: "eighth", 16: "16th", 32: "32nd", 64: "64th"}


def add(parent, tag, value=None, **attrs):
    child = ET.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})
    if value is not None:
        child.text = str(value)
    return child


def layout(song):
    """Use the whole ensemble to size even silent, individually downloaded parts."""
    parts = _parts(song)
    bar = song["meter"] * PPQ
    first = _pickup_start(song, parts)
    # Edits can put a new attack before a cached piano pickup.
    first = min(first, min((n["tick"]//120*120 for p in parts for n in p["notes"]), default=first))
    last = max([bar, song.get("bars", 0) * bar] +
               [n["tick"] + n["ticks"] for p in parts for n in p["notes"]] +
               [c["tick"] + 1 for c in song.get("chords", [])])
    return parts, first, (last + bar - 1) // bar


def drum_score(song, track, mode="pdf"):
    _, first, count = layout(song)
    data = dict(notes=track["notes"], meter=song["meter"], count=count, first=first,
                signature=song.get("midiMeter", [song["meter"], 4]),
                title=_text(song["title"]), bpm=song["bpm"], sections=_sections(song))
    result = subprocess.run(["node", str(Path(__file__).with_name("drum_score.mjs")), mode],
                            input=json.dumps(data).encode(), capture_output=True,
                            check=True, timeout=90)
    return result.stdout if mode == "pdf" else json.loads(result.stdout)


def _pitch(note, midi, fifths):
    # Spell diatonic keys first, including E-sharp and C-flat at the extremes.
    pc = midi % 12
    natural = "C D E F G A B".split()
    key = "FCGDAEB"[:fifths] if fifths > 0 else "BEADGCF"[:-fifths]
    options = []
    for step, base in zip(natural, (0, 2, 4, 5, 7, 9, 11)):
        alter = (pc - base + 6) % 12 - 6
        if abs(alter) <= 1:
            key_alter = (1 if fifths > 0 else -1) if step in key else 0
            weight = (alter != key_alter, abs(alter), alter if fifths < 0 else -alter)
            options.append((weight, step, alter, (midi-base-alter)//12-1))
    _, step, alter, octave = min(options)
    p = add(note, "pitch")
    add(p, "step", step)
    if alter:
        add(p, "alter", alter)
    add(p, "octave", octave)


def _direction(measure, tag, value, offset=0, placement="above"):
    direction = add(measure, "direction", placement=placement)
    add(add(direction, "direction-type"), tag, value)
    if offset:
        add(direction, "offset", offset)
    return direction


def _instruments(listing, track, pid, kit):
    part = add(listing, "score-part", id=pid)
    fallback, program, channel, _ = PARTS[track["id"]]
    name = _text(track.get("name"), 60) or fallback
    add(part, "part-name", name)
    drums = track["kind"] == "drums"
    sounds = {int(m): item["name"] for m, item in kit.items()} or {None: name}
    for key, title in sounds.items():
        inst = add(part, "score-instrument", id=f"{pid}-I{key or 1}")
        add(inst, "instrument-name", title)
    for key in sounds:
        midi = add(part, "midi-instrument", id=f"{pid}-I{key or 1}")
        add(midi, "midi-channel", 10 if drums else track.get("channel", channel) + 1)
        add(midi, "midi-program", 1 if drums else track.get("program", program) + 1)
        # MusicXML numbers channels, programs and unpitched keys from 1.
        if key is not None:
            add(midi, "midi-unpitched", key + 1)


def _attributes(measure, song, kind):
    attrs = add(measure, "attributes")
    add(attrs, "divisions", PPQ)
    if kind != "drums":
        add(add(attrs, "key"), "fifths", song.get("fifths", 0))
    signature = add(attrs, "time")
    num, den = song.get("midiMeter", [song["meter"], 4])
    add(signature, "beats", num)
    add(signature, "beat-type", den)
    clefs = {"keys": [("G", 2), ("F", 4)], "bass": [("F", 4)],
             "drums": [("percussion", 3)]}.get(kind, [("G", 2)])
    if len(clefs) > 1:
        add(attrs, "staves", len(clefs))
    for i, (sign, line) in enumerate(clefs, 1):
        clef = add(attrs, "clef", number=i) if len(clefs) > 1 else add(attrs, "clef")
        add(clef, "sign", sign)
        add(clef, "line", line)
    if kind == "drums":
        add(add(attrs, "staff-details"), "staff-lines", 5)
    if kind in ("guitar", "bass"):
        trans = add(attrs, "transpose")
        add(trans, "diatonic", 0)
        add(trans, "chromatic", 0)
        add(trans, "octave-change", -1)


def _segments(notes, indices, start, end, span):
    """Split at releases and re-attacks. A continuing chord tone gets a tie."""
    if not indices and start % span == 0:
        yield dict(tick=start, ticks=end-start, notes=[], measure=True)
        return
    steps = {start, end}
    events = defaultdict(list)
    for i in indices:
        n = notes[i]
        t = max(start, n["tick"])
        events[t].append(i)
        steps.update((t, min(end, n["tick"] + n["ticks"])))
    ternary = {t // PPQ for t in steps if t % 30}
    for q in ternary:
        steps.update(q * PPQ + i * 160 for i in range(4))
    steps = sorted(steps)
    active = set()
    for tick, stop in zip(steps, steps[1:]):
        active = {i for i in active if notes[i]["tick"] + notes[i]["ticks"] > tick}
        active.update(events[tick])
        sounding = sorted(active, key=lambda i: (notes[i]["midi"], i))
        while tick < stop:
            if tick // PPQ in ternary:
                yield dict(tick=tick, ticks=160, notes=sounding, triplet=True, value=8)
                tick += 160
                continue
            room = stop - tick
            if tick % PPQ and (not sounding or room > PPQ):
                room = min(room, PPQ - tick % PPQ)
            for value in TYPES:
                length = 1920 // value
                if length <= room:
                    break
            dots = int(length >= 60 and room >= length * 3 // 2 and bool(sounding))
            length += dots * length // 2
            yield dict(tick=tick, ticks=length, notes=sounding, dots=dots, value=value)
            tick += length


def _pitched(track, span, first, count):
    original = track["notes"]
    piano = track.get("pianoScore")
    if piano and len(piano["bars"]) == count and piano["start"] == first:
        return original, piano["bars"]
    # Respect notated triplets. Humanized MIDI and mixed grids are rounded
    # independently at the attack and release to the nearest 64th.
    hands = 2 if track["kind"] == "keys" else 1
    def staff(n):
        return int(n.get("hand", n["midi"] < 60)) if hands > 1 else 0

    straight = {(staff(n), t//PPQ) for n in original
                for t in (n["tick"], n["tick"] + n["ticks"]) if t % 160}
    notes = []
    for n in original:
        hand = staff(n)
        a, b = n["tick"], n["tick"] + n["ticks"]
        for t in (a, b):
            if b-a < 30 or first % PPQ and t // PPQ == first // PPQ:
                straight.add((hand, t//PPQ))
    by_bar = defaultdict(list)
    for i, n in enumerate(original):
        hand = staff(n)
        def snap(t):
            return round(t / 30) * 30 if (hand, t // PPQ) in straight else t
        a = max(first, min(snap(n["tick"]), count*span - 30))
        b = min(count*span, max(a + 30, snap(n["tick"] + n["ticks"])))
        notes.append(dict(n, tick=a, ticks=b-a, attackOffset=n["tick"]-a,
                          releaseOffset=n["tick"]+n["ticks"]-b))
        for j in range(a//span, (b-1)//span+1):
            by_bar[j, hand].append(i)
    bars = []
    for j in range(count):
        start, end = max(first, j*span), (j+1)*span
        bars.append([[list(_segments(notes, by_bar[j, h], start, end, span))]
                     for h in range(hands)])
    return notes, bars


def _note(measure, beat, source, chord, voice, staff, kind, pid, kit, fifths):
    node = add(measure, "note")
    t, length = beat["tick"], beat["ticks"]
    ties = []
    if chord:
        add(node, "chord")
    if source is None:
        add(node, "rest", **({"measure": "yes"} if beat.get("measure") else {}))
    else:
        midi = source["midi"]
        if kind == "drums":
            key = kit[str(midi)]
            obj = add(node, "unpitched")
            add(obj, "display-step", key["pitch"][0])
            add(obj, "display-octave", key["pitch"][1])
        else:
            _pitch(node, midi + (12 if kind in ("guitar", "bass") else 0), fifths)
            if t > source["tick"]:
                ties.append("stop")
            if t + length < source["tick"] + source["ticks"]:
                ties.append("start")
            # Express sub-grid MIDI timing at the two ends of the tie chain.
            if "stop" not in ties and source.get("attackOffset"):
                node.set("attack", str(source["attackOffset"]))
            if "start" not in ties and source.get("releaseOffset"):
                node.set("release", str(source["releaseOffset"]))
        if source.get("velocity"):
            node.set("dynamics", str(round(source["velocity"] * 100 / 90, 2)))
    add(node, "duration", length)
    for tie in ties:
        add(node, "tie", type=tie)
    if source and kind == "drums":
        add(node, "instrument", id=f"{pid}-I{midi}")
    add(node, "voice", voice)
    if not beat.get("measure"):
        add(node, "type", TYPES[beat["value"]])
    for _ in range(beat.get("dots", 0)):
        add(node, "dot")
    if beat.get("triplet"):
        mod = add(node, "time-modification")
        add(mod, "actual-notes", 3)
        add(mod, "normal-notes", 2)
    if source and kind == "drums":
        add(node, "stem", "up" if voice == 1 else "down")
        add(node, "notehead", key["head"])
    if kind == "keys":
        add(node, "staff", staff)
    if not chord:
        for number, mode in enumerate(beat.get("beams", []), 1):
            add(node, "beam", mode, number=number)
    marks = ET.Element("notations")
    for tie in ties:
        add(marks, "tied", type=tie)
    if beat.get("triplet") and not chord and t % PPQ in (0, 320):
        add(marks, "tuplet", type="start" if t % PPQ == 0 else "stop")
    if source and "stop" not in ties:
        if source.get("string"):
            tech = add(marks, "technical")
            add(tech, "string", source["string"])
            add(tech, "fret", source["fret"])
            if source.get("bend"):
                rise = max(y for _, y in source["bend"])
                add(add(tech, "bend"), "bend-alter", rise)
        if source.get("staccato") and not ties:
            add(add(marks, "articulations"), "staccato")
        if source.get("dynamic") in ("ppp", "pp", "p", "mp", "mf", "f", "ff", "fff"):
            add(add(marks, "dynamics"), source["dynamic"])
    if len(marks):
        node.append(marks)


def _conductor(song, first, span):
    events = defaultdict(list)
    for c in song.get("chords", []):
        t = max(c["tick"], first)
        events[t//span].append((t, "chord", c["name"]))
    # Preserve the performance clock without printing a new tempo at every beat.
    for t, micro in _tempo_map(song):
        t = max(t, first)
        events[t//span].append((t, "tempo", round(60_000_000 / micro, 4)))
    return events


def _directions(measure, song, events, section, start, initial):
    if initial:
        direction = add(measure, "direction", placement="above")
        mm = add(add(direction, "direction-type"), "metronome")
        add(mm, "beat-unit", "quarter")
        add(mm, "per-minute", song["bpm"])
    if section:
        _direction(measure, "rehearsal", section)
    for tick, tag, value in sorted(events):
        offset = tick-start
        if tag == "chord":
            # Some importers play <harmony> as accompaniment, even on channel 10.
            # Plain directions keep the chart readable without adding attacks.
            _direction(measure, "words", _text(value, 48), offset)
        else:
            sound = add(measure, "sound", tempo=value)
            if offset:
                add(sound, "offset", offset)


def _part(song, track, pid, listing, first, count, conductor):
    span = song["meter"] * PPQ
    kind = track["kind"]
    kit = {}
    if kind == "drums":
        engraved = drum_score(song, track, "json")
        kit = engraved["kit"]
        notes = track["notes"]
        bars = [[voices] for voices in engraved["bars"]]
    else:
        notes, bars = _pitched(track, span, first, count)
    _instruments(listing, track, pid, kit)
    sections = _sections(song)
    result = ET.Element("part", id=pid)
    pedals = defaultdict(list)
    for p in track.get("pedals", []):
        a, b = max(first, p["tick"]), min(count*span, p["tick"]+p["ticks"])
        if a < b:
            pedals[a//span].append((a, "start"))
            pedals[(b-1)//span].append((b, "stop"))
    for j, bar in enumerate(bars):
        start, end = max(first, j*span), (j+1)*span
        # A short implicit bar must be numbered 0. Some importers otherwise
        # discard its divisions and transposition on the next save.
        measure = add(result, "measure", number=j if first else j+1)
        if not j:
            if first:
                measure.set("implicit", "yes")
            _attributes(measure, song, kind)
        if conductor is not None:
            _directions(measure, song, conductor[j], sections.get(j+1), start, not j)
        for t, mode in pedals[j]:
            d = add(measure, "direction", placement="below")
            add(add(d, "direction-type"), "pedal", type=mode, line="yes")
            if t > start:
                add(d, "offset", t-start)
            if kind == "keys":
                add(d, "staff", 2)
        for h, staff in enumerate(bar):
            for v, voice in enumerate(staff):
                if h or v:
                    add(add(measure, "backup"), "duration", end-start)
                at = start
                for beat in voice:
                    if beat["tick"] != at:
                        raise ValueError("Non-contiguous notation in measure " + str(j+1))
                    for k, i in enumerate(beat["notes"] or [None]):
                        source = notes[i] if i is not None else None
                        _note(measure, beat, source, k, 2*h+v+1, h+1, kind, pid, kit,
                              song.get("fifths", 0))
                    at += beat["ticks"]
                if at != end:
                    raise ValueError("Incomplete measure " + str(j+1))
        if j == count-1:
            add(add(measure, "barline", location="right"), "bar-style", "light-heavy")
    return result


def musicxml_bytes(song, part="all"):
    parts, first, count = layout(song)
    if part != "all":
        parts = [p for p in parts if p["id"] == part]
    if not parts:
        raise ValueError("Unknown score part.")
    score = ET.Element("score-partwise", version="3.0")
    title = _text(song.get("title")) or "Fretveil"
    add(add(score, "work"), "work-title", title)
    add(score, "movement-title", title)
    add(add(add(score, "identification"), "encoding"), "software", "Fretveil")
    listing = add(score, "part-list")
    events = _conductor(song, first, song["meter"] * PPQ)
    for j, track in enumerate(parts):
        score.append(_part(song, track, "P"+str(j+1), listing, first, count,
                           None if j else events))
    return HEADER + ET.tostring(score, encoding="utf-8")


def musicxml_bundle(song):
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        archive.writestr("Full score.musicxml", musicxml_bytes(song))
        for i, track in enumerate(_parts(song), 1):
            title = re.sub(r'[^\w -]', '-', _text(track.get("name"), 42)) or track["id"]
            archive.writestr(f"{i:02d} - {title}.musicxml", musicxml_bytes(song, track["id"]))
    return stream.getvalue()
