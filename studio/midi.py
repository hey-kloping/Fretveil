"""Local SMF interchange. Keep the performance clock separate from printed beats."""
from collections import defaultdict, deque
from io import BytesIO
import math
from pathlib import Path

import mido

from .score import PARTS, _parts
from .timeline import Timeline

LIMIT = 4 * 1024 * 1024
MIDI_IDS = {f"midi{i}": f"Part {i}" for i in range(1, 17)}
DRUM = 9


def _track(events):
    track = mido.MidiTrack()
    previous = 0
    for tick, _, message in sorted(events, key=lambda e: e[:2]):
        track.append(message.copy(time=tick - previous))
        previous = tick
    return track


def _tempo_map(song):
    if song.get("midiTempos"):
        return song["midiTempos"]
    # Beat maps often include a pickup before time zero. Preserve the written
    # pickup and the intervals between beats, not the video lead-in.
    beats = song.get("beats") or []
    result = []
    for i, (a, b) in enumerate(zip(beats, beats[1:])):
        tempo = min(0xFFFFFF, max(1, round((b - a) * 1e6)))
        if not result or tempo != result[-1][1]:
            result.append((480 * i, tempo))
    return result or [(0, mido.bpm2tempo(song["bpm"]))]


def midi_bytes(song, part=None):
    file = mido.MidiFile(type=1, ticks_per_beat=480, charset="utf8")
    num, den = song.get("midiMeter", [song["meter"], 4])
    conductor = [(0, 0, mido.MetaMessage("time_signature", numerator=num, denominator=den))]
    for tick, tempo in _tempo_map(song):
        conductor.append((tick, 1, mido.MetaMessage("set_tempo", tempo=tempo)))
    for chord in song.get("chords", []):
        conductor.append((chord["tick"], 2, mido.MetaMessage("marker", text=chord["name"])))
    file.tracks.append(_track(conductor))
    for t in _parts(song):
        if part and t["id"] != part:
            continue
        _, program, channel, _ = PARTS[t["id"]]
        channel = t.get("channel", channel)
        events = [(0, 0, mido.MetaMessage("track_name", name=t["name"]))]

        def add(tick, order, message, ch=channel, **values):
            events.append((tick, order, mido.Message(message, channel=ch, **values)))

        add(0, 0, "program_change", program=t.get("program", program))
        for event in t.get("controllers", []):
            at, message, values = event
            add(at, 3, message, **values)
        for p in t.get("pedals", []):
            add(p["tick"], 3, "control_change", control=64, value=127)
            add(p["tick"] + p["ticks"], 1, "control_change", control=64, value=0)
        # Dedicated effect channels isolate single-string bends from a chord.
        bending = (
            channel + 1 if t["kind"] in ("guitar", "bass") and not song.get("midiSource") else channel
        )
        if any(n.get("bend") for n in t["notes"]):
            if bending != channel:
                add(0, 0, "program_change", bending, program=t.get("program", program))
            for cc, value in [(101, 0), (100, 0), (6, 4), (38, 0), (101, 127), (100, 127)]:
                add(0, 0, "control_change", bending, control=cc, value=value)
        for n in t["notes"]:
            tick, stop = n["tick"], n["tick"] + n["ticks"]
            ch = bending if n.get("bend") else channel
            add(tick, 5, "note_on", ch, note=n["midi"], velocity=n.get("velocity", 88))
            add(stop, 1, "note_off", ch, note=n["midi"], velocity=0)
            if n.get("bend"):
                for (x, y), (x1, y1) in zip(n["bend"], n["bend"][1:]):
                    for j in range(int(x), int(x1)):
                        height = y + (y1 - y) * (j - x) / (x1 - x)
                        add(
                            tick + int(n["ticks"] * j / 60),
                            4,
                            "pitchwheel",
                            ch,
                            pitch=min(8191, round(height * 2048)),
                        )
                add(stop, 2, "pitchwheel", ch, pitch=0)
        file.tracks.append(_track(events))
    if len(file.tracks) == 1:
        raise ValueError("Unknown MIDI part.")
    data = BytesIO()
    file.save(file=data)
    return data.getvalue()


def _frets(notes, tuning):
    busy = {}
    for n in sorted(notes, key=lambda n: (n["tick"], -n["midi"])):
        options = [
            (n["midi"] - pitch, i)
            for i, pitch in enumerate(tuning, 1)
            if 0 <= n["midi"] - pitch <= 24 and busy.get(i, 0) <= n["tick"]
        ]
        if not options:
            for m in notes:
                m.pop("fret", None)
                m.pop("string", None)
            return False
        n["fret"], n["string"] = min(options)
        busy[n["string"]] = n["tick"] + n["ticks"]
    return True


def parse_midi(path, title):
    if Path(path).stat().st_size > LIMIT:
        raise ValueError("Choose a MIDI file up to 4 MB.")
    try:
        try:
            src = mido.MidiFile(path, charset="utf8")
        except UnicodeError:
            src = mido.MidiFile(path, charset="latin1")
    except (
        ValueError,
        EOFError,
        OSError,
        KeyError,
        IndexError,
        TypeError,
        OverflowError,
        ZeroDivisionError,
    ) as exc:
        raise ValueError("Could not read this MIDI file. Export a standard type 0 or 1 file.") from exc
    if src.type not in (0, 1) or src.ticks_per_beat <= 0:
        raise ValueError("Use a type 0 or 1 MIDI file with a musical beat clock.")
    tempos, meters, lanes = {0: 500000}, set(), {}
    end = total = 0
    controls = defaultdict(list)
    for i, track in enumerate(src.tracks):
        at = 0
        track_name = track.name
        program = defaultdict(int)
        pending = defaultdict(deque)
        for m in track:
            at += m.time
            tick = round(at * 480 / src.ticks_per_beat)
            if tick > 480 * 7200:
                raise ValueError("Choose a shorter MIDI performance.")
            end = max(end, tick)
            if m.type == "set_tempo":
                if not 100000 <= m.tempo <= 6000000:
                    raise ValueError("Use a MIDI tempo between 10 and 600 BPM.")
                tempos[tick] = m.tempo
            elif m.type == "time_signature":
                meters.add((m.numerator, m.denominator))
            elif m.type == "program_change":
                program[m.channel] = m.program
            elif m.type in ("control_change", "pitchwheel", "aftertouch", "polytouch"):
                values = {k: v for k, v in m.dict().items() if k not in ("type", "channel", "time")}
                controls[i, m.channel].append([tick, m.type, values])
            elif m.type in ("note_on", "note_off"):
                key = (m.channel, m.note)
                if m.type == "note_on" and m.velocity:
                    if m.channel == DRUM and not 35 <= m.note <= 81:
                        raise ValueError("Use General MIDI percussion keys 35–81 on channel 10.")
                    if m.channel != DRUM and not 21 <= m.note <= 108:
                        raise ValueError("The score supports pitched notes from A0 to C8.")
                    p = program[m.channel]
                    lane = (i, m.channel, p)
                    name = "".join(c for c in track_name if c.isprintable()).strip()[:40]
                    if name[:1] in ("=", "+", "-", "@"):
                        name = "Part " + name
                    entry = lanes.setdefault(lane, (name, m.channel, p, []))
                    note = dict(
                        tick=tick,
                        imported=True,
                        ticks=120,
                        midi=m.note,
                        velocity=m.velocity,
                        confidence=1.0,
                    )
                    pending[key].append(note)
                    entry[-1].append(note)
                    total += 1
                    if total > 50000 or len(lanes) > 16:
                        raise ValueError("Use up to 16 parts and 50,000 notes in one MIDI file.")
                elif pending[key]:
                    note = pending[key].popleft()
                    note["ticks"] = max(1, tick - note["tick"])
    if not lanes:
        raise ValueError("This MIDI file contains no audible notes.")
    if len(meters) > 1:
        raise ValueError("Changing meters are not supported yet. Import a section with a single meter.")
    num, den = next(iter(meters), (4, 4))
    if den <= 0 or num * 4 % den or not 2 <= num * 4 // den <= 12:
        raise ValueError("Choose a meter containing 2 to 12 whole quarter-note beats per bar.")
    meter = num * 4 // den
    end = max(end, max(n["tick"] + n["ticks"] for *_, notes in lanes.values() for n in notes))
    end = max(480 * meter, math.ceil(end / (480 * meter)) * 480 * meter)
    grid, seconds, tick, speed = [], 0.0, 0, tempos[0]
    for k in sorted(set(tempos) | set(range(0, end + 1, 480))):
        seconds += (k - tick) * speed / 480e6
        grid.append([seconds, k])
        tick, speed = k, tempos.get(k, speed)
    if seconds > 1200 or end // (480 * meter) > 1200:
        raise ValueError("Import at most 20 minutes and 1,200 bars of MIDI.")
    song = dict(
        title=title,
        mode="midi",
        midiSource=True,
        midiMeter=[num, den],
        audioOnly=True,
        duration=max(1.0, seconds),
        beats=[t for t, k in grid if not k % 480],
        anchors=grid,
        midiTempos=sorted(tempos.items()),
        bpm=round(60e6 / tempos[0]),
        offset=0,
        meter=meter,
        bars=end // (480 * meter),
        tuningName="MIDI",
        tuning=[],
        capo=0,
        tracks=[],
        notes=[],
        chords=[],
        visibility={},
        hintCount=0,
    )
    line = Timeline(song)
    free = [i for i in range(16) if i != DRUM]
    for j, ((track_id, source_ch, _), (name, channel, program, notes)) in enumerate(lanes.items(), 1):
        kind, tuning = ("drums" if channel == DRUM else "keys"), []
        if channel != DRUM:
            if not free:
                raise ValueError("MIDI supports up to 15 pitched parts plus drums.")
            channel = free.pop(free.index(channel) if channel in free else 0)
            if 24 <= program < 40:
                strings = [64, 59, 55, 50, 45, 40] if program < 32 else [43, 38, 33, 28]
                if _frets(notes, strings):
                    kind, tuning = ("guitar" if program < 32 else "bass"), strings
            elif program in (52, 53, 54):
                kind = "vocal"
        for n in notes:
            n.update(time=line.seconds(n["tick"]), end=line.seconds(n["tick"] + n["ticks"]))
            if kind == "keys":
                n["hand"] = int(n["midi"] < 60)
        song["tracks"].append(
            dict(
                id=f"midi{j}",
                kind=kind,
                name=name or f"{kind.title()} {j}",
                program=program,
                channel=channel,
                notes=notes,
                tuning=tuning,
                capo=0,
                controllers=controls.pop((track_id, source_ch), []),
            )
        )
    song["notes"] = song["tracks"][0]["notes"]
    return song


def synthesize(song, folder, report):
    """Create the local media clock and solo stems for an imported score."""
    import numpy as np
    from scipy.io.wavfile import write
    from . import media

    rate = 22050
    mix = np.zeros(math.ceil(rate * song["duration"]), dtype="f4")
    rng = np.random.default_rng(19)
    for j, part in enumerate(song["tracks"]):
        report(0.05 + 0.22 * j / len(song["tracks"]), "Synthesizing " + part["name"])
        track = np.zeros_like(mix)
        for n in part["notes"]:
            start = round(rate * n["time"])
            dur = min(10, max(0.04, n["end"] - n["time"]))
            drum = part["kind"] == "drums"
            count = min(len(track) - start, round(rate * (0.19 if drum else dur)))
            if count <= 0:
                continue
            t = np.arange(count) / rate
            phase = 2 * np.pi * 440 * 2 ** ((n["midi"] - 69) / 12) * t
            if drum:
                y = (
                    np.sin(2 * np.pi * (90 - 200 * t) * t)
                    if n["midi"] <= 36
                    else rng.normal(0, 0.45, count)
                ) * np.exp(-22 * t)
            else:
                y = (np.sin(phase) + 0.24 * np.sin(phase * 2) + 0.1 * np.sin(phase * 3)) * np.exp(
                    -1.6 * t
                )
                y *= np.minimum(1, 300 * t) * np.minimum(1, 60 * (count / rate - t))
            track[start : start + count] += y * (n.get("velocity", 88) / 127)
        mix += track
        write(
            folder / (part["id"] + ".wav"),
            rate,
            (track * (28000 / max(1, abs(track).max()))).astype("<i2"),
        )
    source = folder / "input.wav"
    write(source, rate, (mix * (28000 / max(1, abs(mix).max()))).astype("<i2"))
    media.normalize(
        source, folder / "source.mp4", media.probe(source), lambda x, msg: report(0.28 + 0.26 * x, msg)
    )
    song["waveform"] = media.waveform(folder / "source.mp4")
