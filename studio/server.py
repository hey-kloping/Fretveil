"""Loopback-only application server. No recordings leave this computer."""
from concurrent.futures import ThreadPoolExecutor
import json
import logging
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import tempfile
from urllib.parse import quote, urlparse
from uuid import uuid4
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import links, editor, midi, soundfont, musicxml
from .media import MAX_BYTES, SUFFIXES
from .pipeline import ROOT, TUNINGS, analyze, remake
from .separate import band_available

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(soundfont.router)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost','127.0.0.1','testserver'])
PROJECTS = ROOT / 'projects'
DEMO = ROOT / 'samples' / 'demo'
BUNDLED = {'demo': DEMO}
PART_NAMES = {'guitar1':'Guitar 1','guitar2':'Guitar 2','guitar3':'Guitar 3','bass':'Bass','drums':'Drums','keys':'Keys',
              'keys2':'Keys 2','female':'Female','male':'Male','harmony':'Harmony'}
PART_NAMES.update(midi.MIDI_IDS)
PROJECTS.mkdir(exist_ok=True, mode=0o700)
FILES = {'source.mp4','compare.mp4','score.gp','score.gp5','practice.mp4','practice2.mp4','practice3.mp4','chords.csv','notes.csv','parts.zip'}
FILES.update({'piano.pdf','guitar.pdf','bends.csv','vocals.pdf','band.pdf','rehearsal.m4a','band.mid','voice-pitch.csv'})
FILES.update(name+ext for name in PART_NAMES for ext in ('.gp','.wav'))
worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='studio')
tasks = {}
lock = threading.Lock()


@app.middleware('http')
async def local_only(request: Request, call_next):
    origin = request.headers.get('origin')
    if (origin and urlparse(origin).netloc != request.headers.get('host')) or (
            request.method != 'GET' and request.headers.get('sec-fetch-site') == 'cross-site'):
        return JSONResponse({'detail': 'Open the studio locally to continue.'}, status_code=403)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Content-Security-Policy'] = ("default-src 'self'; media-src 'self' blob:; "
        "img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'")
    if request.url.path == "/sampler-worker.mjs":
        # The sampler dependency initializes its bundled Vorbis decoder in this worker.
        response.headers['Content-Security-Policy'] += "; script-src 'self' 'wasm-unsafe-eval'"
    response.headers['Cache-Control'] = 'no-cache'
    return response


def project(key):
    if key in BUNDLED:
        path = BUNDLED[key]
    elif re.fullmatch('[a-f0-9]{32}', key):
        path = PROJECTS / key
    else:
        raise HTTPException(404, 'Project not found.')
    if not (path / 'song.json').is_file():
        raise HTTPException(404, 'This project is no longer available.')
    return path


def read(folder):
    return json.loads((folder / 'song.json').read_text())


class Cancelled(Exception):
    pass


def submit(folder, operation):
    key = folder.name
    task = {'state':'working', 'progress':0, 'message':'Waiting for the studio'}
    with lock:
        tasks[key] = task

    def report(amount, message):
        with lock:
            if task['state'] == 'cancelling':
                raise Cancelled()
            task.update(progress=round(amount, 4), message=message)

    def run():
        try:
            operation(report)
            state, message = 'done', 'Ready to play'
        except Cancelled:
            state, message = 'cancelled', 'Transcription cancelled.'
        except ValueError as e:
            state, message = 'error', str(e)
        except Exception:
            logging.exception('Processing failed for %s', key)
            state, message = 'error', 'Processing stopped. Check disk space and the project format.'
        with lock:
            if task['state'] == 'cancelling':
                state, message = 'cancelled', 'Transcription cancelled.'
            if state != 'done':
                shutil.rmtree(folder, ignore_errors=True)
            else:
                for src in folder.glob('input.*'):
                    src.unlink(missing_ok=True)
            task.update(state=state, message=message, progress=1)
            finished = [k for k, v in tasks.items() if v['state'] not in ('working','cancelling')]
            for k in finished[:-64]:
                del tasks[k]

    worker.submit(run)
    return {'id': key}


@app.get('/api/studio')
def catalogue():
    items = []
    for folder in [*BUNDLED.values(), *PROJECTS.iterdir()]:
        if (folder / 'song.json').is_file():
            song = read(folder)
            items.append(dict(id=folder.name, title=song['title'], duration=song['duration'],
                              created=song['created'], band=bool(song.get('tracks')),
                              bundled=folder.name in BUNDLED, family=song.get('family',folder.name),
                              parent=song.get('parent'), draft=editor.draft_path(PROJECTS,folder).exists(),
                              notes=sum(len(t['notes']) for t in song.get('tracks',[song]))))
    items.sort(key=lambda item: (item['id']!='demo', item['created']), reverse=True)
    return {'projects':items, 'tunings':TUNINGS, 'mac':sys.platform=='darwin',
            'bandAvailable':band_available(), 'app':'Fretveil'}


@app.post('/api/projects')
def upload(file: UploadFile | None = File(None), url: str = Form(''),
           tuning: str = Form('Standard'), capo: int = Form(0),
           meter: int = Form(4), bpm: int | None = Form(None), hand: int | None = Form(None),
           mode: str = Form('solo'), strict: bool = Form(False),
           start: float = Form(0.), end: float | None = Form(None)):
    if (file is None and not url.strip()) or (file is not None and url.strip()):
        raise HTTPException(400, 'Choose either a file or one link.')
    is_midi = False
    link = None
    if file is None:
        try:
            link = links.parse_link(url)
            links.check_range(start, end)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
    else:
        filename = Path((file.filename or 'Performance').replace('\\','/')).name
        suffix = Path(filename).suffix.lower()
        is_midi = suffix in ('.mid','.midi')
        if is_midi and (file.size or 0)>midi.LIMIT:
            raise HTTPException(413, 'Choose a MIDI file up to 4 MB.')
        if not is_midi and suffix not in SUFFIXES:
            raise HTTPException(400, 'Choose video or audio such as MP4, MOV, WAV, MP3 or FLAC.')
    if not (mode in ("solo", "trio", "quartet", "band", "three") and tuning in TUNINGS and 0 <= capo <= 12 and 2 <= meter <= 12
            and (bpm is None or 35 <= bpm <= 240) and (hand is None or 1 <= hand <= 24-capo)):
        raise HTTPException(400, 'Check the tuning, capo, tempo, hand position and time signature.')
    if file is not None and (file.size or 0) > MAX_BYTES:
        raise HTTPException(413, 'This file is over 4 GB. Trim your video or export a smaller copy.')
    if not is_midi and mode != 'solo' and not band_available():
        raise HTTPException(400, 'Band mode needs the full installation. Run deploy.py install and restart.')

    def clean_title(value):
        return ''.join(c for c in value if c.isprintable()).strip()[:100] or 'Performance'

    settings = dict(tuning=tuning, capo=capo, meter=meter, bpm=bpm,
                    hand=hand if mode not in ('band','three') else None, mode=mode, strict=strict)
    folder = PROJECTS / uuid4().hex
    folder.mkdir(mode=0o700)
    if link:
        def import_link(report):
            with tempfile.TemporaryDirectory(dir=folder) as work:
                src, title, trimmed = links.fetch(link, Path(work), start, end,
                    lambda amount, msg: report(.2 * amount, msg))
                report(.2, 'Reading the downloaded recording')
                # A remote section starts at zero on disk. Preserve the source time for edits.
                analyze(src, folder, title=clean_title(title), start=0 if trimmed else start,
                        end=None if trimmed else end, source_offset=start if trimmed else 0,
                        report=lambda amount, msg: report(.2 + .8 * amount, msg), **settings)
        return submit(folder, import_link)

    title = clean_title(Path(filename).stem)
    src = folder / ('input' + suffix)
    try:
        with src.open('wb') as out:
            shutil.copyfileobj(file.file, out, length=1024**2)
    except OSError as e:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(507, 'Check available disk space and try again.') from e
    if is_midi:
        return submit(folder, lambda report: editor.import_midi(src,folder,title,report))
    return submit(folder, lambda report: analyze(src, folder, title=title, start=start,
                                                  end=end, report=report, **settings))


@app.get('/api/status/{key}')
def status(key: str):
    with lock:
        if key in tasks:
            return dict(tasks[key])
    project(key)
    return {'state':'done', 'progress':1, 'message':'Ready'}


@app.delete('/api/status/{key}')
def cancel(key: str):
    with lock:
        if key in tasks and tasks[key]['state'] == 'working':
            tasks[key]['state'] = 'cancelling'
    return {'id':key}


@app.get('/api/projects/{key}')
def details(key: str):
    return read(project(key))


class Change(BaseModel):
    index: int | None = Field(None, ge=0)
    tick: int | None = Field(None, ge=0, multiple_of=120)
    string: int = Field(ge=1, le=6)
    fret: int = Field(ge=0, le=24)
    remove: bool = False
    ticks: int | None = Field(None, ge=120, le=480*48, multiple_of=120)
    technique: Literal['', 'hammer', 'pull', 'slide', 'vibrato', 'palmMute', 'bend'] | None = None
    letRing: bool | None = None
    vibrato: bool | None = None
    bend: list[tuple[int, float]] | None = Field(None, min_length=2, max_length=61)

    @model_validator(mode='after')
    def valid_curve(self):
        if self.technique == 'bend':
            points = self.bend
            if (not points or points[0][0] != 0 or points[-1][0] != 60
                    or any(b[0] <= a[0] for a,b in zip(points,points[1:]))
                    or any(not 0 <= y <= 4 or not (2*y).is_integer() for _,y in points)
                    or not any(y > 0 for _,y in points)):
                raise ValueError('Use increasing positions from 0 to 60 and a positive bend up to four semitones in half-semitone steps.')
        elif self.bend is not None:
            raise ValueError('Select Bend to use a pitch curve.')
        return self


class Marker(BaseModel):
    time: float = Field(ge=0)
    end: float | None = Field(None, gt=0)
    x: float | None = Field(None, ge=0, le=1)
    y: float | None = Field(None, ge=0, le=1)
    activity: float | None = Field(None, ge=0, le=1)
    activityConfidence: float | None = Field(None, ge=0, le=1)
    fret: float | None = Field(None, ge=0, le=24)
    fretConfidence: float | None = Field(None, ge=0, le=1)


@app.post('/api/projects/{key}/guide')
def guide_copy(key: str, players: list[list[Marker]]):
    from .fusion import guide
    source = project(key)
    song = read(source)
    if len(players) != 2 or not 1 <= sum(map(len, players)) <= 800:
        raise HTTPException(400, 'Choose camera markers for two players.')
    if song.get('guitarSplit') not in ('combined', 'stereo', 'pitch', 'guided'):
        raise HTTPException(400, 'Choose a two-guitar recording.')
    for group in players:
        for m in group:
            if (m.time >= song['duration'] or
                    m.end is not None and not m.time < m.end <= song['duration']+.001 or
                    (m.x is None) != (m.y is None) or
                    m.x is None and m.activity is None and m.fret is None):
                raise HTTPException(400, 'Check the time, interval and hand marker in this recording.')
    anchors = {i:[m.model_dump(exclude_none=True) for m in group] for i,group in enumerate(players)}
    folder = PROJECTS / uuid4().hex
    folder.mkdir(mode=0o700)
    return submit(folder, lambda report: guide(source, folder, anchors, report))


class Position(BaseModel):
    first: int = Field(ge=1)
    last: int = Field(ge=1)
    fret: int = Field(ge=1, le=24)


@app.post('/api/projects/{key}/position')
def position_copy(key: str, position: Position, part: str='guitar1'):
    source = project(key)
    folder = PROJECTS / uuid4().hex
    folder.mkdir(mode=0o700)
    return submit(folder, lambda report: remake(source, folder, [], report, part, position=position))


@app.post('/api/projects/{key}/edit')
def edit(key: str, changes: list[Change], part: str='guitar1'):
    source = project(key)
    if not changes or len(changes) > 100000:
        raise HTTPException(400, 'Choose notes to edit.')
    folder = PROJECTS / uuid4().hex
    folder.mkdir(mode=0o700)
    return submit(folder, lambda report: remake(source, folder, changes, report, part))


@app.delete('/api/projects/{key}')
def remove(key: str):
    if key in BUNDLED:
        raise HTTPException(400, 'This example is bundled with Fretveil.')
    with lock:
        editor.draft_path(PROJECTS,project(key)).unlink(missing_ok=True)
        shutil.rmtree(project(key))
        tasks.pop(key, None)
    return {'id':key}


@app.post('/api/projects/{key}/open')
def open_score(key: str, part: str=''):
    p = project(key)
    path = p / ('score.gp' if (p / 'score.gp').exists() else 'score.gp5')
    if part:
        if part not in PART_NAMES or not (p / (part+'.gp')).is_file():
            raise HTTPException(404,'Instrument part not available.')
        path = p / (part+'.gp')
    if sys.platform != 'darwin' or subprocess.call(['open','-a','Guitar Pro 8',str(path)]) != 0:
        raise HTTPException(400, 'Could not launch Guitar Pro 8. Download the score and open it manually.')
    return {'ok':True}


@app.get('/api/projects/{key}/jianpu/{part}/{tonic}.pdf')
def number_score(key: str, part: str, tonic: int):
    if not 0 <= tonic <= 11:
        raise HTTPException(400, 'Choose the pitch of 1.')
    song = read(project(key))
    if song.get('tracks'):
        track = next((t for t in song.pop('tracks') if t['id'] == part), None)
        if not track or track.get('kind') == 'drums':
            raise HTTPException(404, 'Choose a pitched instrument or voice.')
        song.update(track)
    elif part != 'guitar1':
        raise HTTPException(404, 'Unknown instrument.')
    if not song.get('notes'):
        raise HTTPException(404, 'No notes in this part.')
    pdf = render_jianpu(song, tonic)
    title = re.sub(r'[/\\:*?"<>|]', '-', song['title'])
    name = title + ' - ' + song.get('name', 'Guitar') + ' - Jianpu.pdf'
    return Response(pdf, media_type='application/pdf', headers={
        'Content-Disposition': "attachment; filename*=UTF-8''" + quote(name, safe=''),
        'Cache-Control': 'no-store',
    })


def render_jianpu(song, tonic):
    data = {k: song[k] for k in ('title', 'name', 'kind', 'meter', 'bpm', 'bars', 'notes', 'chords') if k in song}
    try:
        pdf = subprocess.run(['node', str(Path(__file__).with_name('jianpu_pdf.mjs'))],
                             input=json.dumps(dict(song=data, key=tonic)).encode(),
                             capture_output=True, check=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(500, 'Could not render the numbered score. Run deploy.py install and restart.') from None
    return pdf


@app.get('/api/projects/{key}/draft')
def get_draft(key: str):
    return editor.draft(PROJECTS, project(key))


@app.put('/api/projects/{key}/draft')
def put_draft(key: str, data: editor.Revision):
    try:
        return {'revision':editor.store(PROJECTS, project(key), data)}
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from None


@app.post('/api/projects/{key}/versions')
def save_version(key: str, data: editor.Revision):
    source=project(key)
    folder=PROJECTS / uuid4().hex
    folder.mkdir(mode=0o700)
    return submit(folder, lambda report: editor.save_version(source,folder,data,report))


@app.get('/api/projects/{key}/score/{part}.musicxml')
def xml_file(key: str, part: str):
    song = read(project(key))
    if part != 'all' and not any(t['id'] == part for t in song.get('tracks', [])):
        raise HTTPException(404, 'No such part.')
    try:
        data = musicxml.musicxml_bytes(song, part)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise HTTPException(500, 'Could not prepare the MusicXML score. Check the notation and Node.js installation.') from exc
    label = next((p['name'] for p in song.get('tracks', []) if p['id'] == part), part)
    return attachment(song, label, 'musicxml', 'application/vnd.recordare.musicxml+xml', data)


@app.get('/api/projects/{key}/score/musicxml.zip')
def xml_bundle(key: str):
    song = read(project(key))
    try:
        data = musicxml.musicxml_bundle(song)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise HTTPException(500, 'Could not prepare the MusicXML parts.') from exc
    return attachment(song, 'MusicXML', 'zip', 'application/zip', data)


@app.get('/api/projects/{key}/score/{part}.mid')
def midi_file(key: str, part: str):
    song=read(project(key))
    try:
        data=midi.midi_bytes(song,None if part=='all' else part)
    except ValueError as exc:
        raise HTTPException(404,str(exc)) from None
    return attachment(song,part,'mid','audio/midi',data)


def attachment(song, part, ext, mime, data):
    title=re.sub(r'[/\\:*?"<>|]', '-',song['title'])
    label=re.sub(r'[/\\:*?"<>|]', '-',part)
    name=title+('' if part=='all' else ' - '+label)+'.'+ext
    return Response(data,media_type=mime,headers={
        'Content-Disposition': "attachment; filename*=UTF-8''"+quote(name,safe=''),
        'Cache-Control':'no-store'})


@app.get('/api/projects/{key}/score/{part}.pdf')
def pdf_file(key: str, part: str):
    folder=project(key)
    song=read(folder)
    if part!='all' and not any(p['id']==part for p in song.get('tracks',[])):
        raise HTTPException(404,'No such part.')
    tracks = song.get('tracks', [])
    selected = tracks if part == 'all' else [p for p in tracks if p['id'] == part]
    if len(selected) == 1 and selected[0]['kind'] == 'drums':
        try:
            data = musicxml.drum_score(song, selected[0])
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(500, 'Could not typeset the drum score. Check the PDF dependencies.') from exc
        return attachment(song, selected[0]['name'], 'pdf', 'application/pdf', data)
    gp=folder/(part+'.gp' if part!='all' else 'score.gp')
    if not gp.exists() and part=='all':
        gp=folder/'score.gp5'
    try:
        result=subprocess.run(['node',str(Path(__file__).with_name('score_pdf.mjs')),str(gp)],
                              check=True,capture_output=True,timeout=180)
    except (OSError,subprocess.SubprocessError) as exc:
        raise HTTPException(500,'Could not typeset the score. Check the Guitar Pro export and PDF dependencies.') from exc
    return attachment(song,part,'pdf','application/pdf',result.stdout)


@app.get('/api/music-font')
def music_font():
    return FileResponse(ROOT/'node_modules/@coderline/alphatab/dist/font/Bravura.woff2',media_type='font/woff2')


# Saving a correction should not block on re-encoding a long rehearsal.
movie_lock=threading.Lock()


def practice_copy(folder,song,name):
    from .render import guitar_view,render_video
    part=next((k for k,v in song.get('videos',{}).items() if v==name),None)
    if not part or not song.get('editorVersion') or song.get('midiSource'):
        raise HTTPException(404,'No video for this part.')
    with movie_lock:
        if (folder/name).is_file():
            return
        tmp=folder/('render-'+name)
        try:
            view=guitar_view(song,part) if song.get('tracks') else song
            render_video(view,folder/'source.mp4',tmp,lambda *_:None)
            tmp.replace(folder/name)
        finally:
            tmp.unlink(missing_ok=True)


@app.get('/api/projects/{key}/{name}')
def serve_file(key: str, name: str, save: bool = False):
    folder = project(key)
    if name in ('practice.mp4','practice2.mp4','practice3.mp4') and not (folder/name).exists():
        practice_copy(folder,read(folder),name)
    if name not in FILES or not (folder / name).exists():
        raise HTTPException(404, 'File not found.')
    song = read(folder)
    title = re.sub(r'[/\\:*?"<>|]', '-', song['title'])
    titles = {t['id']:t['name'] for t in song.get('tracks', [])}
    label = {**PART_NAMES,**titles,'practice':'Practice','parts':'Scores','chords':'Chords',
             'compare':'Compare guitars','notes':'Note timings','band':'Band',
             'piano':'Piano score','guitar':'Electric guitar tab','bends':'Bends','vocals':'Vocal score','rehearsal':'Rehearsal guide','voice-pitch':'Vocal pitch'}.get(Path(name).stem)
    if name in song.get('videos',{}).values() and len(song['videos'])>1:
        key = next(k for k,v in song['videos'].items() if v==name)
        label = titles[key]+' practice'
    elif name in ('practice.mp4','practice2.mp4') and song.get('secondVideo'):
        label = titles['guitar2' if name == 'practice2.mp4' else 'guitar1']+' practice'
    out = title + (' - '+label if label else '') + Path(name).suffix
    mime = {'.mp4':'video/mp4','.wav':'audio/wav','.csv':'text/csv','.zip':'application/zip',
            '.mid':'audio/midi','.pdf':'application/pdf','.m4a':'audio/mp4'}
    return FileResponse(folder / name, filename=out if save else None,
                        media_type=mime.get(Path(name).suffix,'application/octet-stream'))


app.mount('/', StaticFiles(directory=ROOT / 'static', html=True), name='ui')
