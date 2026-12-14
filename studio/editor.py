"""Validated, non-destructive score revisions. Clients never supply paths or media."""
import json
import os
import re
import shutil
import threading
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import midi
from .pipeline import export_scores
from .timeline import Timeline
from .techniques import valid_link


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    index: int | None = Field(None, ge=0)
    remove: bool = False
    tick: int = Field(0, ge=0, le=480 * 7200)
    ticks: int = Field(120, ge=1, le=480 * 7200)
    midi: int = Field(60, ge=21, le=108)
    velocity: int = Field(88, ge=1, le=127)
    hand: int | None = Field(None, ge=0, le=1)
    string: int | None = Field(None, ge=1, le=6)
    fret: int | None = Field(None, ge=0, le=24)
    technique: Literal["", "hammer", "pull", "slide", "vibrato", "palmMute", "bend"] = ""
    bend: list[list[float]] | None = Field(None, min_length=2, max_length=61)
    letRing: bool = False
    vibrato: bool = False

    @model_validator(mode="after")
    def valid(self):
        if self.remove:
            if self.index is None:
                raise ValueError("Missing original note.")
            return self
        if self.technique == "bend":
            b = self.bend
            if (
                not b
                or any(len(p) != 2 or not p[0].is_integer() or not 0 <= p[1] <= 4 for p in b)
                or b[0][0] != 0
                or b[-1][0] != 60
                or any(a[0] >= z[0] for a, z in zip(b, b[1:]))
                or max(y for x, y in b) <= 0
            ):
                raise ValueError("Invalid bend.")
        elif self.bend:
            raise ValueError("Select a bend first.")
        return self


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parts: dict[str, list[Edit]] = Field(max_length=16)
    programs: dict[str, int] = Field(default_factory=dict, max_length=16)
    revision: str = Field("", pattern="^([0-9a-f]{32})?$")
    title: str = Field("", max_length=120)
    part: str = Field("", max_length=24)
    key: int | None = Field(None, ge=0, le=11)
    tick: int = Field(0, ge=0, le=480 * 7200)

    @model_validator(mode="after")
    def size(self):
        if any(not 0 <= n <= 127 for n in self.programs.values()):
            raise ValueError("Check the MIDI instrument number.")
        if sum(map(len, self.parts.values())) > 100000 or any(
            not re.fullmatch(r"[a-z0-9]{1,24}", k) for k in self.parts.keys() | self.programs.keys()
        ):
            raise ValueError("Check the part names and note count.")
        return self


draft_lock = threading.Lock()


def draft_path(root, source):
    return root / ".drafts" / (source.name + ".json")


def draft(root, source):
    path = draft_path(root, source)
    return json.loads(path.read_text("utf8")) if path.exists() else {"revision": "", "parts": {}}


def store(root, source, data):
    path = draft_path(root, source)
    with draft_lock:
        if data.revision != draft(root, source)["revision"]:
            raise ValueError(
                "This draft changed in another window. Save a new version to keep your edits."
            )
        if not data.parts and not data.programs:
            path.unlink(missing_ok=True)
            return ""
        path.parent.mkdir(mode=0o700, exist_ok=True)
        version = uuid4().hex
        tmp = path.with_suffix(".tmp")
        tmp.write_text(data.model_copy(update={"revision": version}).model_dump_json(), encoding="utf8")
        tmp.replace(path)
        return version


def _update(track, edits, line):
    notes = track["notes"]
    changed = set()
    result = list(notes)
    kind = track.get("kind", "guitar")
    for change in edits:
        i = change.index
        if i is not None and (i >= len(notes) or i in changed):
            raise ValueError("This note changed. Reopen the project.")
        if i is not None:
            changed.add(i)
        if change.remove:
            result[i] = None
            continue
        prev = {} if i is None else notes[i]
        n = {
            **prev,
            "midi": change.midi,
            "velocity": change.velocity,
            "tick": change.tick,
            "ticks": change.ticks,
            "confidence": 1.0,
            "manual": True,
        }
        if n["tick"] != prev.get("tick") or n["ticks"] != prev.get("ticks"):
            n.update(time=line.seconds(n["tick"]), end=line.seconds(n["tick"] + n["ticks"]))
            if n["time"] >= line.song["duration"] or n["end"] <= n["time"]:
                raise ValueError("Place notes within the recording.")
            last = line.anchors[-1]
            limit = last[1] + (line.song["duration"] - last[0]) * line.speed
            if n["tick"] + n["ticks"] > max(line.bar * line.bars, limit + 120):
                raise ValueError("This note extends beyond the last bar.")
            n.pop("sourceTick", None)
            n.pop("sourceTicks", None)
        if kind == "drums" and not 35 <= n["midi"] <= 81:
            raise ValueError("Use drum keys 35–81.")
        if kind == "keys":
            n["hand"] = change.hand if change.hand is not None else int(n["midi"] < 60)
            if change.velocity != prev.get("velocity", 88):
                n.pop("dynamic", None)
        if track["tuning"]:
            s, f = change.string, change.fret
            capo = track["capo"]
            nut = next((v for a, b, v in track.get("neckZones", []) if a <= n["time"] < b), capo)
            if (
                not s
                or s > len(track["tuning"])
                or f is None
                or not nut <= capo + f <= track.get("maxFret", 24)
                or track["tuning"][s - 1] + capo + f != n["midi"]
            ):
                raise ValueError("Choose a playable string and fret for this pitch.")
            if change.technique == "bend" and f + capo <= nut:
                raise ValueError("A bend requires a fretted note.")
            if change.technique == "palmMute" and change.letRing:
                raise ValueError("Choose either palm mute or let ring.")
            for k in ("technique", "bend", "letRing", "vibrato", "neckCapo"):
                n.pop(k, None)
            n.update(string=s, fret=f)
            if nut != capo:
                n["neckCapo"] = nut
            for k in ("technique", "bend", "letRing", "vibrato"):
                if getattr(change, k):
                    n[k] = getattr(change, k)
        if i is None:
            result.append(n)
        else:
            result[i] = n
    track["notes"] = sorted((n for n in result if n is not None), key=lambda n: (n["tick"], n["midi"]))
    next_note = {}
    for n in reversed(track["notes"]):
        lane = n.get("string", n["midi"])
        nxt = next_note.get(lane)
        if nxt and (n.get("manual") or nxt.get("manual")):
            if n["tick"] == nxt["tick"]:
                raise ValueError("Two notes occupy the same lane. Move or remove one first.")
            if track["tuning"] and n["tick"] + n["ticks"] > nxt["tick"]:
                raise ValueError("Shorten the note overlapping the next attack on this string.")
        tech = n.get("technique")
        if tech in ("hammer", "pull", "slide") and (not nxt or not valid_link(n, nxt, tech)):
            if n.get("manual"):
                raise ValueError("Connect the technique to the next fret on the same string.")
            n.pop("technique", None)
        next_note[lane] = n
    track.pop("pianoPages", None)
    track.pop("pianoScore", None)


def publish(song, folder, report):
    if song.get("midiSource"):
        midi.synthesize(song, folder, report)
    song["editorVersion"] = True
    export_scores(song, folder, report)
    report(0.96, "Finalizing the score and MIDI")
    (folder / "score.mid").write_bytes(midi.midi_bytes(song))
    if song.get("midiSource"):
        song["videos"] = {}
        song["secondVideo"] = False
    tmp = folder / "song.tmp"
    tmp.write_text(json.dumps(song, ensure_ascii=False, allow_nan=False), encoding="utf8")
    tmp.replace(folder / "song.json")


def import_midi(src, folder, title, report):
    report(0.02, "Reading MIDI events")
    publish(midi.parse_midi(src, title), folder, report)


def save_version(source, folder, data, report):
    report(0.01, "Checking the score")
    song = json.loads((source / "song.json").read_text("utf8"))
    line = Timeline(song)
    tracks = {t.get("id", "guitar1"): t for t in song.get("tracks", [song])}
    for name, program in data.programs.items():
        if name not in tracks:
            raise ValueError("This part no longer exists.")
        tracks[name]["program"] = program
    for name, edits in data.parts.items():
        if name not in tracks:
            raise ValueError("This part no longer exists.")
        _update(tracks[name], edits, line)
    if not any(t["notes"] for t in tracks.values()):
        raise ValueError("Keep at least one note in the project.")
    song["notes"] = next(iter(tracks.values()))["notes"]
    song.pop("extras", None)
    song.update(
        parent=source.name,
        family=song.get("family", source.name),
        edited=True,
        version=song.get("version", 0) + 1,
        notationKey=data.key,
    )
    title = "".join(c for c in data.title if c.isprintable()).strip()
    song["title"] = title or re.sub(r" · v\d+$", "", song["title"]) + " · v" + str(song["version"] + 1)
    if not song.get("midiSource"):
        for name in ["source.mp4", "bus.wav", *(k + ".wav" for k in tracks)]:
            if (source / name).is_file():
                try:
                    os.link(source / name, folder / name)
                except OSError:
                    shutil.copyfile(source / name, folder / name)
    publish(song, folder, report)
    try:
        store(folder.parent, source, Revision(parts={}, revision=data.revision))
    except ValueError:
        pass  # A newer draft must survive a concurrent save.
