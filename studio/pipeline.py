"""A project is a self-contained local recording, timed score and exports."""
import csv
import json
import logging
import os
from pathlib import Path
import shutil
import time
from zipfile import ZipFile, ZIP_DEFLATED

from . import media
from .render import render_video, guitar_view
from .score import write_native_score, write_score, write_band_scores
from .chords import detect_chords
from .timeline import Timeline, anchors
from .transcribe import transcribe

ROOT = Path(__file__).resolve().parents[1]
TUNINGS = {
    'Standard': [64, 59, 55, 50, 45, 40],
    'Drop D': [64, 59, 55, 50, 45, 38],
    'Half step down': [63, 58, 54, 49, 44, 39],
    'Whole step down': [62, 57, 53, 48, 43, 38],
    'DADGAD': [62, 57, 55, 50, 45, 38],
    'Open G': [62, 59, 55, 50, 43, 38],
    'Open D': [62, 57, 54, 50, 45, 38],
}


def stage(report, start, end):
    return lambda fraction, text: report(start + (end-start)*float(fraction), text)


def bundle_scores(folder):
    with ZipFile(folder/'parts.zip', 'w', ZIP_DEFLATED) as archive:
        for path in sorted(folder.glob('*.gp')) + [folder/'score.gp5', folder/'chords.csv']:
            archive.write(path, path.name)


def export_timings(song, folder):
    with (folder / 'notes.csv').open('w', newline='', encoding='utf-8-sig') as out:
        writer = csv.writer(out)
        writer.writerow(['Part', 'Start (s)', 'Release (s)', 'Duration (s)', 'Bar', 'Beat',
                         'Written beats', 'MIDI', 'String', 'Tab fret', 'Physical fret',
                         'Hand center', 'Position source', 'Player evidence', 'Technique', 'Let ring',
                         'Capo at attack', 'Harmonic contrast (dB)', 'Vibrato',
                         'Bend peak (semitones)', 'Bend points (0-60, semitones)'])
        for track in song.get('tracks', [song]):
            for n in track['notes']:
                bar, beat = divmod(n['tick'], song['meter']*480)
                writer.writerow([track.get('name', 'Guitar'), n['time'], n['end'],
                                 round(n['end']-n['time'], 5), bar+1, 1+beat/480,
                                 n['ticks']/480, n['midi'], n.get('string'), n.get('fret'),
                                 n['fret']+track['capo'] if 'fret' in n else None,
                                 n.get('handCenter'),
                                 'manual' if n.get('manualPosition') else 'camera' if 'handCenter' in n else '',
                                 n.get('assignment'), n.get('technique'),
                                 'yes' if n.get('letRing') else '',
                                 n.get('neckCapo',track.get('capo')) if 'fret' in n else None,
                                 n.get('separationDb'),
                                 'yes' if n.get('vibrato') or n.get('technique') == 'vibrato' else '',
                                 max((p[1] for p in n.get('bend',[])),default=''),
                                 json.dumps(n['bend']) if n.get('bend') else ''])
    song['noteExport'] = True


def optimize_keyboards(song):
    """Engrave keyboard parts from live attacks before exporting any score."""
    from .piano import arrange_piano, engrave_edits
    from .score import _pickup_start, _parts
    pianos = [t for t in song.get('tracks', []) if t['kind']=='keys' and t['notes']]
    if not pianos:
        return
    count = max(song.get("bars",0), Timeline(song).bars)
    start = _pickup_start(song, _parts(song))
    for track in pianos:
        if song.get("editorVersion"):
            engrave_edits(song, track, start, count)
        elif not track.get('pianoScore') or len(track['pianoScore']['bars']) != count:
            arrange_piano(song, track, start, count)
    song['bars'] = count


def export_scores(song, folder, report):
    optimize_keyboards(song)
    if not song.get('editorVersion'):
        song['anchors'] = anchors(song)
    song['bars'] = max(Timeline(song).bars, song.get('bars',0))
    song['created'] = time.time()
    report(.56, 'Writing the Guitar Pro score and parts')
    if song.get('tracks'):
        write_band_scores(song, folder)
        song['native'] = True
    else:
        write_score(song, str(folder / 'score.gp5'))
        song['native'] = False
        try:
            write_native_score(song, str(folder / 'score.gp5'), str(folder / 'score.gp'))
            song['native'] = True
        except ValueError:
            (folder / 'score.gp').unlink(missing_ok=True)
            logging.exception('Native score unavailable, using GP5')
    with (folder / 'chords.csv').open('w', newline='', encoding='utf-8-sig') as out:
        writer = csv.writer(out)
        writer.writerow(['Start (s)', 'End (s)', 'Bar', 'Beat', 'Chord', 'Fit'])
        for c in song.get('chords', []):
            bar, beat = divmod(c['tick'], song['meter']*480)
            writer.writerow([c['time'], c['end'], bar+1, 1+beat/480, c['name'], c['confidence']])
    export_timings(song, folder)
    if song.get('tracks'):
        bundle_scores(folder)
    views = {'guitar1':'practice.mp4'}
    for track in song.get('tracks', []):
        if track['id'] in ('guitar2','guitar3') and track['notes']:
            views[track['id']] = 'practice'+track['id'][-1]+'.mp4'
    song['secondVideo'] = 'guitar2' in views
    song['videos'] = views
    return views


def export(song, folder, report):
    views = export_scores(song, folder, report)
    report(.59, 'Rendering the practice video')
    for i,(key,name) in enumerate(views.items()):
        view = guitar_view(song,key) if song.get('tracks') else song
        render_video(view, folder/'source.mp4', folder/name,
                     stage(report, .59+.40*i/len(views), .59+.40*(i+1)/len(views)))
    # Publish only after all exports have been successfully written.
    (folder / 'song.tmp').write_text(json.dumps(song, ensure_ascii=False, allow_nan=False))
    (folder / 'song.tmp').replace(folder / 'song.json')


def band_analysis(target, folder, tuning, capo, bpm, meter, report, *, lineup='band', hints=()):
    from .separate import separate, resolve_guitar_audio
    from .band import transcribe_band
    stems, pan = separate(target, folder, stage(report, .20, .39), lineup=lineup)
    if lineup == 'three':
        from .multiguitar import arrange, extract, reconcile
        raw = extract(stems, TUNINGS[tuning], capo, stage(report, .39, .49))
        if pan:
            report(.49, 'Checking for duplicated notes across guitars')
            reconcile(raw, stems)
        names = ({'guitar1':'Left', 'guitar2':'Center','guitar3':'Right'} if pan
                 else {'guitar1':'Guitars'})
        song = arrange(raw, TUNINGS[tuning], capo, bpm, meter, names=names)
        song.update(pan=pan, guitarSplit='spatial' if pan else 'combined')
        return song, stems
    # The band preset requests two guitars. A narrow image is one combined
    # instrument. Never try to recover player identity by sorting pitches.
    fallback = lineup == 'band' and 'guitar2' not in stems
    song = transcribe_band(stems, target, tuning=TUNINGS[tuning], capo=capo, bpm=bpm,
                           meter=meter, progress=stage(report, .39, .51), hints=hints,
                           lineup='quartet' if fallback else lineup)
    if song['guitarSplit'] == 'combined':
        from scipy.io import wavfile
        import numpy as np
        # The stereo mask found two positions, but their actual attacks
        # coincide. Restore the original signal by summing complementary masks.
        rate, left = wavfile.read(stems['guitar1'])
        right = wavfile.read(stems.pop('guitar2'))[1]
        wavfile.write(stems['guitar1'], rate,
                      np.clip(left.astype('i4')+right, -32768, 32767).astype('<i2'))
        (folder/'guitar2.wav').unlink()
        pan = None
        fallback = True
    resolve_guitar_audio(song, stems, pan)
    if fallback:
        song['guitarSplit'] = 'combined'
        song['tracks'][0]['name'] = 'Guitars'
    return song, stems


def annotate_guitars(song, source, stems, hints=(), *, continuous=True):
    from .durations import refine
    from .positions import refine_positions
    from .techniques import annotate
    # In a reduction, a change in pitch can be a different player altogether.
    # Show durations but leave the choice of articulations to the editor.
    for track in song.get('tracks', [song]):
        if track.get('kind', 'guitar') == 'guitar' and track['notes']:
            path = stems[track['id']] if stems else source
            if hints and song.get('guitarSplit', 'single') == 'single':
                refine_positions(track['notes'], track['tuning'], track['capo'], hints,
                                 manual=song.get('hand') is not None)
            refine(track['notes'], path, song['bpm'], song['offset'], song.get('beats'))
            if song.get('guitarSplit') != 'combined':
                annotate(track['notes'], str(path), song['bpm'], continuous=continuous)


def analyze(src, folder, *, title, report, tuning='Standard', capo=0, meter=4, bpm=None,
            demo=False, hand=None, mode='solo', start=0., end=None, strict=False, source_offset=0.):
    from .vision import inspect_video
    info = media.probe(src, start=start, end=end)
    report(.01, 'Reading the recording')
    target = folder / 'source.mp4'
    audio_only = info['video'] is None
    if strict and audio_only and mode not in ('band','three'):
        raise ValueError('There is no video to check. Turn off “Require a visible fretboard” to use the audio.')
    if demo:
        shutil.copyfile(src, target)
    else:
        media.normalize(src, target, info, stage(report, .01, .15))
    seconds = media.probe(target)['duration']
    vision = dict(samples=0, detected=0, hints=[])
    reason = ''
    stems = None
    if not audio_only and mode not in ('band','three'):
        report(.15, 'Looking for hand positions')
        try:
            vision = inspect_video(str(target), progress=stage(report, .15, .20),
                                   allow_partial=not strict)
        except ValueError as exc:
            if strict:
                raise
            reason = str(exc)
    hints = vision.get('hints') or []
    if hand is not None:
        hints = [(i, hand+capo) for i in range(int(seconds)+2)]
    if mode != 'solo':
        song, stems = band_analysis(target, folder, tuning, capo, bpm, meter, report,
                                    lineup=mode, hints=hints)
    else:
        # Preserve original PCM when processing a whole recording.
        audio = target if start or end is not None else src
        song = transcribe(str(audio), tuning=TUNINGS[tuning], capo=capo, bpm=bpm,
                          meter=meter, hints=hints, progress=stage(report, .28, .51))
    song.update(title=title, tuning=TUNINGS[tuning], capo=capo, tuningName=tuning,
                mode=mode, audioOnly=audio_only, clipStart=source_offset+start, duration=seconds,
                waveform=media.waveform(target), demo=demo, hand=hand, visionReason=reason,
                visibility={k:int(vision[k]) for k in ('detected','samples')},
                hintCount=len(vision.get('hints') or []))
    if hints and song.get('guitarSplit', 'single') == 'single':
        from .positions import _guide
        position = _guide(hints, capo, hand is not None)
        for n in song['notes']:
            if position and (center := position(n['time'])) is not None:
                n['handCenter'] = center + capo
                if hand is not None:
                    n['manualPosition'] = True
    report(.515, 'Checking guitar attacks and sustained notes')
    annotate_guitars(song, target, stems, hints)
    report(.52, 'Listening for chord changes')
    song['chords'] = detect_chords(song, target, stems)
    export(song, folder, report)


def remake(original, folder, changes, report, part='guitar1', *, position=None):
    """Fingering corrections never mutate the source project or user's file."""
    song = json.loads((original / 'song.json').read_text())
    track = next((t for t in song.get('tracks', []) if t['id'] == part), None) if 'tracks' in song else song
    if not track or not track['tuning']:
        raise ValueError('Choose a guitar or bass part to edit.')
    notes = track['notes']
    original_count = len(notes)
    line = Timeline(song)
    if position is not None:
        from .positions import refine_positions
        if not (1 <= position.first <= position.last <= line.bars and position.fret > track['capo']):
            raise ValueError('Choose bars in this recording and a physical fret above the capo.')
        phrase = [n for n in notes if position.first <= n['tick']//line.bar+1 <= position.last]
        if not phrase:
            raise ValueError('No notes on this part in the chosen bars.')
        from itertools import groupby
        for nut, run in groupby(phrase, key=lambda n: n.get('neckCapo',track['capo'])):
            if not nut < position.fret <= track.get('maxFret',24):
                raise ValueError('Choose a position above the capo and within the instrument’s frets.')
            group = list(run)
            for n in group:
                n['fret'] -= nut-track['capo']
            refine_positions(group, track['tuning'], nut, [(0., position.fret)], manual=True,
                             max_fret=track.get('maxFret',24))
            for n in group:
                n['fret'] += nut-track['capo']
        for n in phrase:
            n['handCenter'] = position.fret
            n['manualPosition'] = True
    requested_links = set()
    for change in changes:
        if change.index is None:
            tick = change.tick
            if tick is None or tick >= line.bars*line.bar or line.seconds(tick) >= song['duration']:
                raise ValueError('Choose a beat within the recording.')
            n = dict(tick=tick, ticks=120, time=line.seconds(tick), end=line.seconds(tick+120))
            notes.append(n)
        elif change.index < original_count:
            n = notes[change.index]
        else:
            raise ValueError('That note is no longer in this tab. Reopen the project.')
        if change.remove:
            n['remove'] = True
            continue
        if not 1 <= change.string <= len(track['tuning']):
            raise ValueError('That string is outside this instrument’s tuning.')
        zone = next((f for a,b,f in track.get('neckZones',[]) if a <= n['time'] < b), track['capo'])
        nut = n.get('neckCapo',zone)
        if not nut <= change.fret + track['capo'] <= track.get('maxFret',24):
            raise ValueError('Choose a playable fret between the capo and the end of the neck.')
        if nut != track['capo']:
            n['neckCapo'] = nut
        n.update(string=change.string, fret=change.fret, confidence=1.,
                 midi=track['tuning'][change.string-1]+track['capo']+change.fret)
        if change.ticks is not None and change.ticks != n['ticks']:
            n['ticks'] = change.ticks
            n['end'] = line.seconds(n['tick'] + n['ticks'])
        if change.technique is not None:
            n.pop('technique', None)
            n.pop('bend', None)
            n.pop('vibrato', None)
            if change.technique == 'bend':
                if n['fret'] + track['capo'] <= nut:
                    raise ValueError('Choose a fretted note for a bend.')
                n['bend'] = [list(p) for p in change.bend]
                if change.vibrato:
                    n['vibrato'] = True
            if change.technique:
                n['technique'] = change.technique
                requested_links.add(id(n))
        if change.letRing is not None:
            n.pop('letRing', None)
            if change.letRing:
                n['letRing'] = True
        if n.get('letRing') and n.get('technique') == 'palmMute':
            raise ValueError('Choose either palm mute or let ring on this note.')
    track['notes'] = sorted((n for n in notes if not n.get('remove')), key=lambda n: n['time'])
    if not track['notes']:
        raise ValueError('Keep at least one note in the score.')
    from .techniques import valid_link
    upcoming = {}
    for n in sorted(track['notes'], key=lambda n: n['tick'], reverse=True):
        if nxt := upcoming.get(n['string']):
            if nxt['tick'] == n['tick']:
                raise ValueError('Two notes occupy the same string at this beat. Choose another string.')
            n['end'] = min(n['end'], nxt['time'])
            n['ticks'] = min(n['ticks'], nxt['tick']-n['tick'])
        if n.get('bend') and n['fret'] + track['capo'] <= n.get('neckCapo',track['capo']):
            raise ValueError('A bend needs a fretted note. Choose another position or clear the bend.')
        if n.get('technique') in ('hammer','pull','slide'):
            if not nxt or not valid_link(n, nxt, n['technique']):
                if id(n) in requested_links:
                    raise ValueError('Connect to the next fret on the same string. Check the duration and direction.')
                n.pop('technique')
        upcoming[n['string']] = n
    song.update(title=song['title'].removesuffix(' · Edit') + ' · Edit', edited=True)
    os.link(original / 'source.mp4', folder / 'source.mp4')
    stems = {}
    if 'tracks' in song:
        if (original/'bus.wav').exists():
            os.link(original/'bus.wav', folder/'bus.wav')
        song['notes'] = song['tracks'][0]['notes']
        for t in song['tracks']:
            name = t['id']+'.wav'
            os.link(original / name,folder / name)
            stems[t['id']] = folder / name
    if not song.get('reviewedHarmony'):
        song['chords'] = detect_chords(song, folder / 'source.mp4', stems)
    export(song, folder, report)
