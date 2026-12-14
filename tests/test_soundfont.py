"""The local sampler should also work on machines without the optional bank."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

import mido
from pydantic import ValidationError

from studio import editor, midi, soundfont


class InstrumentTests(unittest.TestCase):
    def test_only_serve_a_verified_bank(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "bank.sf2"
            with patch.object(soundfont, "BANK", file):
                self.assertEqual(soundfont.instrument_bank(), (soundfont.LITE, "Sonivox"))
                file.write_bytes(b"Unverified bank")
                self.assertEqual(soundfont.instrument_bank(), (soundfont.LITE, "Sonivox"))
        with self.assertRaises(soundfont.HTTPException):
            soundfont.module("../package.json")

    def test_sound_only_revision_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, dest = root / "v1", root / "v2"
            src.mkdir()
            dest.mkdir()
            f = mido.MidiFile()
            f.tracks.append(mido.MidiTrack([
                mido.Message("program_change", program=25),
                mido.Message("note_on", note=61, velocity=90),
                mido.Message("note_off", note=61, time=480),
            ]))
            f.save(root / "test.mid")
            song = midi.parse_midi(root / "test.mid", "Test")
            (src / "song.json").write_text(json.dumps(song))
            revision = editor.Revision(parts={}, programs={"midi1": 0})
            revision.revision = editor.store(root, src, revision)
            self.assertEqual(editor.draft(root, src)["programs"], {"midi1": 0})
            with patch.object(soundfont, "BANK", root / "missing.sf2"), patch.object(editor, "export_scores"):
                editor.save_version(src, dest, revision, lambda *_: None)
            self.assertEqual((src / "song.json").read_text(), json.dumps(song))
            self.assertEqual(json.loads((dest / "song.json").read_text())["soundfont"], "Sonivox")
            f = mido.MidiFile(file=io.BytesIO((dest / "score.mid").read_bytes()))
            self.assertEqual(next(e for e in f.tracks[1] if e.type == "program_change").program, 0)
            for name in ("input.wav", "midi1.wav"):
                with wave.open(str(dest / name)) as w:
                    self.assertEqual(w.getnchannels(), 2)
                    self.assertEqual(w.getframerate(), 44100)
                    self.assertEqual(w.getnframes(), 44100 * 2)
                    self.assertTrue(any(w.readframes(16000)))
            self.assertFalse(editor.draft(root, src)["revision"])

    def test_reject_unsafe_programs(self):
        for programs in ({"guitar1": 128}, {"midi1": -1}, {"../sample": 12}):
            with self.assertRaises(ValidationError):
                editor.Revision(parts={}, programs=programs)
