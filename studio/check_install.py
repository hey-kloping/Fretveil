"""Offline smoke test using a short, synthetic arpeggio. Never load user recordings."""
import argparse
import json
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import guitarpro
import numpy as np
from scipy.io import wavfile

from .media import probe
from .midi import midi_bytes, parse_midi, synthesize
from .musicxml import musicxml_bytes
from .pipeline import analyze
from .server import DEMO, app, render_jianpu


def arpeggio():
    rate = 44100
    pitches = [45, 52, 57, 60, 64, 60, 57, 52, 41, 48, 53, 57, 60, 57, 53, 48]
    samples = np.zeros(round(4.8 * rate), dtype=np.float32)
    t = np.arange(round(.66 * rate)) / rate
    envelope = np.exp(-5 * t) * (1 - np.exp(-900 * t))
    for i, midi in enumerate(pitches):
        phase = 2 * np.pi * 440 * 2 ** ((midi - 69) / 12) * t
        start = round((.08 + i * .25) * rate)
        tone = sum(np.sin(h * phase) / h**1.4 for h in range(1, 7))
        samples[start:start + len(t)] += envelope * tone
    return samples / np.max(np.abs(samples))


def check(solo):
    signal = arpeggio()
    if not solo:
        from .separate import _demix
        print('Testing Demucs on synthetic audio...', flush=True)
        stems = _demix(np.stack([signal, signal]), lambda *_: None)
        if 'guitar' not in stems or not all(np.isfinite(v).all() for v in stems.values()):
            raise ValueError('Invalid band output')
    print('Testing transcription, Guitar Pro export and video rendering...', flush=True)
    DEMO.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DEMO.parent) as tmp:
        wav = Path(tmp) / 'input.wav'
        wavfile.write(wav, 44100, (signal * 30000).astype(np.int16))
        folder = Path(tmp) / 'demo'
        folder.mkdir()
        analyze(wav, folder, title='Fretveil · Arpeggio', bpm=120, report=lambda *_: None)
        song = json.loads((folder / 'song.json').read_text(encoding='utf-8'))
        if len(song['notes']) < 4 or not song['native']:
            raise ValueError('Missing notes or native Guitar Pro export')
        if not guitarpro.parse(str(folder / 'score.gp5')).tracks:
            raise ValueError('No GP5 tracks')
        with ZipFile(folder / 'score.gp') as gp:
            if not ET.fromstring(gp.read('Content/score.gpif')).findall('Tracks/Track'):
                raise ValueError('No GP tracks')
        if not ET.fromstring(musicxml_bytes(song)).findall('part/measure/note/pitch'):
            raise ValueError('Missing MusicXML notes')
        if not render_jianpu(song, 0).startswith(b'%PDF-'):
            raise ValueError('Missing numbered notation export')
        score_midi = Path(tmp) / 'roundtrip.mid'
        score_midi.write_bytes(midi_bytes(song))
        replay = parse_midi(score_midi, 'Test')
        if len(replay['notes']) != len(song['notes']):
            raise ValueError('MIDI did not retain the demo notes')
        synthesize(replay, Path(tmp), lambda *_: None)
        rate, rendered = wavfile.read(Path(tmp) / 'input.wav')
        if rate != 44100 or rendered.shape[1] != 2 or not rendered.any():
            raise ValueError('Missing stereo MIDI playback')
        print(f"Instrument playback OK ({replay['soundfont']})", flush=True)
        movie = probe(folder / 'practice.mp4')
        if movie['video'] is None or abs(movie['duration'] - song['duration']) > .15:
            raise ValueError('Practice video did not match the input duration')
        for name in ('notes.csv', 'chords.csv'):
            if not (folder / name).stat().st_size:
                raise ValueError(f'Empty {name}')
        if not DEMO.exists():
            folder.rename(DEMO)
    print(f"Fretveil OK ({'solo' if solo else 'band + solo'}) | {len(song['notes'])} notes | GP, GP5, MP4, CSV, Jianpu PDF, MIDI, MusicXML")


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--solo', action='store_true')
    check(parser.parse_args().solo)
