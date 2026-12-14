"""The editor round-trips written events while leaving the source immutable."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import mido
from pydantic import ValidationError
from studio import editor, midi


def example():
    f = mido.MidiFile(ticks_per_beat=960)
    f.tracks.append(
        mido.MidiTrack(
            [
                mido.MetaMessage("time_signature", numerator=3, denominator=4),
                mido.MetaMessage("set_tempo", tempo=500000),
                mido.MetaMessage("set_tempo", tempo=750000, time=960),
            ]
        )
    )
    for ch, program, pitch in [(0, 0, 67), (1, 27, 55), (2, 33, 36), (3, 53, 64), (9, 0, 36)]:
        track = mido.MidiTrack()
        f.tracks.append(track)
        track.append(mido.Message("program_change", channel=ch, program=program))
        track.append(mido.Message("note_on", channel=ch, note=pitch, velocity=95, time=480))
        track.append(mido.Message("note_on", channel=ch, note=pitch, velocity=0, time=960))
    return f


class EditorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mid = self.root / "keys.mid"
        example().save(self.mid)
        self.song = midi.parse_midi(self.mid, "Quartet")

    def test_tempo_and_instrument_roundtrip(self):
        song = self.song
        self.assertEqual(
            [p["kind"] for p in song["tracks"]], ["keys", "guitar", "bass", "vocal", "drums"]
        )
        self.assertEqual(song["meter"], 3)
        self.assertEqual(song["notes"][0]["time"], 0.25)
        self.assertEqual(song["notes"][0]["end"], 0.875)
        self.mid.write_bytes(midi.midi_bytes(song))
        other = midi.parse_midi(self.mid, "Copy")
        self.assertEqual(other["tracks"], song["tracks"])
        self.assertEqual(other["anchors"], song["anchors"])
        part = mido.MidiFile(file=io.BytesIO(midi.midi_bytes(song, "midi5")))
        self.assertEqual(len(part.tracks), 2)
        self.assertEqual(next(e for e in part.tracks[1] if e.type == "note_on").channel, 9)

    def test_reject_invalid_or_unsupported_midi(self):
        self.mid.write_bytes(b"not a midi file")
        with self.assertRaisesRegex(ValueError, "read"):
            midi.parse_midi(self.mid, "Bad")
        f = example()
        f.tracks[0].append(mido.MetaMessage("time_signature", numerator=5, denominator=4, time=1))
        f.save(self.mid)
        with self.assertRaisesRegex(ValueError, "meter"):
            midi.parse_midi(self.mid, "Changing")

    def test_pedal_and_pitch_controls_in_imported_midi(self):
        f = example()
        track = f.tracks[1]
        track.insert(1, mido.Message("control_change", channel=0, control=64, value=127))
        track.append(mido.Message("pitchwheel", channel=0, pitch=700))
        track.append(mido.Message("control_change", channel=0, control=64, value=0))
        f.save(self.mid)
        song = midi.parse_midi(self.mid, "Controllers")
        result = mido.MidiFile(file=io.BytesIO(midi.midi_bytes(song)))
        self.assertEqual([m.value for m in result.tracks[1] if m.type == "control_change"], [127, 0])
        self.assertEqual([m.pitch for m in result.tracks[1] if m.type == "pitchwheel"], [700])

    def test_type_zero_keeps_channels_apart(self):
        f = example()
        f.tracks = [mido.merge_tracks(f.tracks)]
        f.type = 0
        f.save(self.mid)
        song = midi.parse_midi(self.mid, "Merged")
        self.assertEqual(len(song["tracks"]), 5)

    def test_drafts_detect_concurrent_edits(self):
        source = self.root / "source"
        first = editor.Revision(parts={"midi1": [{"index": 0, "tick": 0, "midi": 64}]})
        token = editor.store(self.root, source, first)
        self.assertTrue(token)
        with self.assertRaisesRegex(ValueError, "another window"):
            editor.store(self.root, source, first)
        self.assertEqual(editor.draft(self.root, source)["revision"], token)
        editor.store(self.root, source, editor.Revision(parts={}, revision=token))
        self.assertFalse(editor.draft_path(self.root, source).exists())

    def test_multi_part_revision_is_non_destructive(self):
        source = self.root / "base"
        folder = self.root / "copy"
        source.mkdir()
        folder.mkdir()
        before = json.dumps(self.song)
        (source / "song.json").write_text(before)
        data = editor.Revision(
            parts={
                "midi1": [
                    dict(index=0, tick=120, ticks=360, midi=66, hand=0, velocity=101),
                    dict(tick=480, ticks=480, midi=43, hand=1),
                ],
                "midi4": [dict(index=0, remove=True)],
                "midi5": [dict(index=0, tick=480, ticks=120, midi=38)],
            }
        )
        with patch("studio.midi.synthesize"):
            editor.save_version(source, folder, data, lambda *_: None)
        self.assertEqual((source / "song.json").read_text(), before)
        song = json.loads((folder / "song.json").read_text())
        self.assertEqual(song["family"], "base")
        self.assertEqual(song["tracks"][3]["notes"], [])
        self.assertEqual(song["tracks"][4]["notes"][0]["midi"], 38)
        self.assertEqual(song["notes"][0]["ticks"], 360)
        self.assertGreater((folder / "score.gp").stat().st_size, 500)
        result = midi.parse_midi(folder / "score.mid", "Reopened")
        self.assertEqual(
            [(n["midi"], n["tick"], n["ticks"], n["velocity"]) for n in result["notes"]],
            [(66, 120, 360, 101), (43, 480, 480, 88)],
        )

    def test_invalid_edits_never_publish(self):
        with self.assertRaises(ValidationError):
            editor.Edit(midi=123)
        with self.assertRaises(ValidationError):
            editor.Edit(technique="bend", bend=[[0, 0], [12, 1]])
        with self.assertRaises(ValidationError):
            editor.Revision(parts={"../x": []})
        for i, n in [
            (0, dict(tick=240, midi=67)),
            (1, dict(tick=240, midi=65, string=1, fret=3)),
            (3, dict(tick=10000, midi=65)),
            (4, dict(tick=240, midi=21)),
        ]:
            with self.assertRaises(ValueError):
                editor._update(self.song["tracks"][i], [editor.Edit(**n)], editor.Timeline(self.song))

    def test_bend_and_pitchwheel(self):
        p = self.song["tracks"][1]
        editor._update(
            p,
            [
                editor.Edit(
                    index=0,
                    tick=240,
                    ticks=480,
                    midi=57,
                    string=3,
                    fret=2,
                    technique="bend",
                    bend=[[0, 0], [30, 2], [60, 0]],
                )
            ],
            editor.Timeline(self.song),
        )
        poly = mido.MidiFile(file=io.BytesIO(midi.midi_bytes(self.song, p["id"])))
        points = [m.pitch for m in poly.tracks[1] if m.type == "pitchwheel"]
        self.assertEqual(max(points), 4096)
        self.assertEqual(points[-1], 0)
