"""MusicXML interchange, including legacy projects without generated XML files."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from studio.musicxml import musicxml_bundle, musicxml_bytes


def band():
    def note(at, pitch, length=120, **other):
        return dict(tick=at, ticks=length, midi=pitch, **other)

    def part(key, kind, name, notes):
        return dict(id=key, kind=kind, name=name, notes=notes)

    return dict(
        title='试奏 & <Trio>', meter=3, midiMeter=[6, 8], bpm=90, bars=3, fifths=-2,
        midiTempos=[[0, 666667], [480, 500000]],
        sections=[dict(bar=2, name="B")], chords=[dict(tick=480, name="Dm7/A")],
        tracks=[
            part('guitar1', 'guitar', 'Electric', [
                note(0, 58, 1920, string=2, fret=1, bend=[[0, 0], [60, 2]]),
                note(480, 64, 240, string=1, fret=0),
            ]),
            part('bass', 'bass', 'Bass', [note(120, 28, 720)]),
            part('keys', 'keys', '钢琴', [note(0, 45, 1440), note(0, 62, 160),
                                          note(160, 65, 160), note(320, 69, 160)]),
            part('midi4', 'drums', 'Kit / 1', [
                note(0, 36, 960), note(0, 42), note(240, 46), note(480, 38),
                note(480, 49), note(480, 44), note(1440, 50), note(1680, 47), note(1800, 45)
            ]),
            part('harmony', 'vocal', 'Harmony', []),
        ],
    )


class InterchangeTest(unittest.TestCase):
    def check_clock(self, root, sizes):
        self.assertEqual(root.tag, 'score-partwise')
        self.assertEqual(root.get('version'), '3.0')
        self.assertEqual(root.findtext('work/work-title'), '试奏 & <Trio>')
        self.assertEqual([p.get('id') for p in root.find('part-list')],
                         [p.get('id') for p in root.findall('part')])
        for p in root.findall('part'):
            self.assertEqual(p.findtext('measure/attributes/divisions'), '480')
            self.assertEqual(p.findtext('measure/attributes/time/beats'), '6')
            self.assertEqual(p.findtext('measure/attributes/time/beat-type'), '8')
            for bar, size in zip(p.findall('measure'), sizes, strict=True):
                time = 0
                for el in bar:
                    if el.tag == 'note' and el.find('chord') is None:
                        time += int(el.findtext('duration'))
                    if el.tag == 'backup':
                        self.assertEqual(time, size)
                        time -= int(el.findtext('duration'))
                        self.assertEqual(time, 0)
                self.assertEqual(time, size)

    def test_all_parts_align_without_mutating_the_timeline(self):
        song = band()
        before = deepcopy(song)
        with ZipFile(BytesIO(musicxml_bundle(song))) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(len(archive.namelist()), 6)
            for item in archive.namelist():
                self.assertNotIn('/', item)
                data = archive.read(item)
                self.assertIn(b'DTD MusicXML 3.0 Partwise', data)
                doc = ET.fromstring(data)
                self.assertEqual(len(doc.findall('part')), 5 if item=='Full score.musicxml' else 1)
                self.check_clock(doc, [1440]*3)
                self.assertEqual(doc.findtext('.//direction-type/words'), 'Dm7/A')
                self.assertEqual(doc.findtext('.//rehearsal'), 'B')
                self.assertEqual(doc.findall('.//sound')[1].findtext('offset'), '480')
        self.assertEqual(before, song)

    def test_written_transposition_ties_and_triplets(self):
        doc = ET.fromstring(musicxml_bytes(band()))
        guitar, bass, piano, _, empty = doc.findall('part')
        for fret in (guitar, bass):
            self.assertEqual(fret.findtext('.//transpose/octave-change'), '-1')
        self.assertEqual(guitar.findtext('.//pitch/step'), 'B')
        self.assertEqual(guitar.findtext('.//pitch/alter'), '-1')
        self.assertEqual(guitar.findtext('.//pitch/octave'), '4')
        self.assertEqual(guitar.findtext('.//bend-alter'), '2')
        self.assertEqual(bass.findtext('.//pitch/octave'), '2')
        self.assertEqual(bass.findtext('.//clef/sign'), 'F')
        self.assertEqual(guitar.find('measure[2]/note/tie').get('type'), 'stop')
        self.assertEqual(len(guitar.findall('.//tie')), len(guitar.findall('.//tied')))
        self.assertEqual(piano.findtext('.//staves'), '2')
        self.assertEqual([x.text for x in piano.findall('.//clef/sign')], ['G', 'F'])
        self.assertEqual(len(piano.findall('.//time-modification')), 3)
        self.assertEqual([x.get('type') for x in piano.findall('.//tuplet')], ['start', 'stop'])
        self.assertEqual(len(empty.findall('.//rest[@measure="yes"]')), 3)

    def test_standard_kit_mapping_and_independent_voices(self):
        doc = ET.fromstring(musicxml_bytes(band(), 'midi4'))
        self.assertEqual(doc.findtext('.//clef/sign'), 'percussion')
        self.assertEqual(doc.findtext('.//staff-lines'), '5')
        self.assertFalse(doc.findall('.//pitch') or doc.findall('.//tie'))
        mapping = {}
        for sound in doc.findall('.//midi-instrument'):
            self.assertEqual(sound.findtext('midi-channel'), '10')
            mapping[sound.get('id')] = int(sound.findtext('midi-unpitched')) - 1
        events = {}
        for n in doc.findall('.//note[unpitched]'):
            m = mapping[n.find('instrument').get('id')]
            where = n.findtext('unpitched/display-step') + n.findtext('unpitched/display-octave')
            events[m] = where, n.findtext('notehead'), n.findtext('stem')
        self.assertEqual(len(events), 9)
        self.assertEqual(events[36], ('F4', 'normal', 'down'))
        self.assertEqual(events[38], ('C5', 'normal', 'up'))
        self.assertEqual(events[42], ('G5', 'x', 'up'))
        self.assertEqual(events[46], ('G5', 'circle-x', 'up'))
        self.assertEqual(events[44], ('D4', 'x', 'down'))
        self.assertEqual(events[49], ('A5', 'x', 'up'))
        self.assertIsNotNone(doc.find('.//note/chord'))
        self.assertIsNotNone(doc.find('.//beam'))
        self.check_clock(doc, [1440]*3)

    def test_pickup_and_non_grid_midi(self):
        song = band()
        song.update(duration=5, beats=[-1, -.5, 0, .5, 1, 1.5], chords=[])
        for part in song['tracks']:
            for n in part['notes']:
                n['tick'] += 960
        song['tracks'][1]['notes'].append(dict(tick=1439, ticks=1, midi=35))
        for key in ['all', 'keys', 'harmony', 'midi4']:
            doc = ET.fromstring(musicxml_bytes(song, key))
            self.assertEqual(doc.find('part/measure').get('implicit'), 'yes')
            self.assertEqual([m.get('number') for m in doc.findall('part[1]/measure')], ['0', '1', '2'])
            self.check_clock(doc, [480, 1440, 1440])

    def test_fine_midi_timing_survives_at_tie_endpoints(self):
        song = band()
        song['tracks'][1]['notes'] = [dict(tick=17, ticks=1703, midi=35)]
        doc = ET.fromstring(musicxml_bytes(song, 'bass'))
        notes = doc.findall('.//note[pitch]')
        self.assertEqual(notes[0].get('attack'), '-13')
        self.assertEqual(notes[-1].get('release'), '10')
        self.assertEqual(sum(int(n.findtext('duration')) for n in notes)+10+13, 1703)

    def test_existing_project_downloads_without_reanalysis(self):
        from fastapi import HTTPException
        from studio import server

        with TemporaryDirectory() as tmp, patch.dict(server.BUNDLED, {"example": Path(tmp)}):
            path = Path(tmp)/'song.json'
            path.write_text(json.dumps(band()))
            before = path.read_bytes()
            full = server.xml_file("example", "all")
            self.assertEqual(full.media_type, "application/vnd.recordare.musicxml+xml")
            self.assertIn(".musicxml", full.headers["content-disposition"])
            solo = server.xml_file("example", "midi4")
            self.assertNotIn("/", solo.headers["content-disposition"])
            pdf = server.pdf_file("example", "midi4")
            self.assertTrue(pdf.body.startswith(b"%PDF-"))
            with ZipFile(BytesIO(server.xml_bundle("example").body)) as archive:
                self.assertEqual(archive.read("Full score.musicxml"), full.body)
                self.assertEqual(archive.read("04 - Kit - 1.musicxml"), solo.body)
            with self.assertRaises(HTTPException) as missing:
                server.xml_file("example", "other")
            self.assertEqual(missing.exception.status_code, 404)
            self.assertEqual(before, path.read_bytes())
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_solo_and_missing_part(self):
        solo = dict(title="Solo", meter=4, bpm=116, notes=[dict(tick=0, ticks=480, midi=64)])
        self.assertEqual(ET.fromstring(musicxml_bytes(solo)).findtext('.//part-name'), 'Guitar')
        with self.assertRaises(ValueError):
            musicxml_bytes(solo, 'unknown')
