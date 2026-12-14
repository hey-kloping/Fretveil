"""Local media normalization, stream checks and waveform extraction."""
import json
import math
import subprocess
from pathlib import Path

import numpy as np

MAX_BYTES = 4 * 1024**3
MAX_SECONDS = 1200
SUFFIXES = ('.mov', '.mp4', '.mkv', '.m4v', '.webm', '.avi', '.mpeg', '.mpg', '.mts', '.m2ts',
            '.mp3', '.wav', '.flac', '.m4a', '.aac', '.aiff', '.aif', '.opus', '.ogg')
INVALID = 'This file could not be read as video or audio. Try an MP4 with sound, a WAV or an MP3.'


def probe(path: Path, *, start=0., end=None) -> dict:
    try:
        data = json.loads(subprocess.check_output(
            ['ffprobe', '-v', 'error', '-protocol_whitelist', 'file', '-show_streams',
             '-show_format', '-of', 'json', str(path)], stderr=subprocess.DEVNULL, timeout=30))
        video = next((s for s in data['streams'] if s['codec_type'] == 'video'
                      and not s.get('disposition', {}).get('attached_pic')), None)
        audio = next((s for s in data['streams'] if s['codec_type'] == 'audio'), None)
        seconds = float(data['format'].get('duration', (video or {}).get('duration', '0')))
    except (ValueError, KeyError, subprocess.SubprocessError) as exc:
        raise ValueError(INVALID) from exc
    if not audio:
        raise ValueError('There is no audio track. Choose a recording with audible music.')
    formats = set(data['format']['format_name'].split(','))
    if not formats.intersection({'mov','mp4','matroska','webm','avi','mpeg','mpegts','wav','mp3','flac','aac','aiff','ogg'}):
        raise ValueError(INVALID)
    if not math.isfinite(seconds) or not math.isfinite(start) or start < 0:
        raise ValueError('Choose a valid start time within the recording.')
    if end is not None and (not math.isfinite(end) or end < start or end > seconds + .5):
        raise ValueError('Choose an end time after the start and within the recording.')
    duration = min(seconds, end if end is not None else seconds)-start
    if duration < 1:
        raise ValueError('Select at least one second of music within the recording.')
    if duration > MAX_SECONDS:
        raise ValueError('Select up to 20 minutes of this recording using Start and End.')
    return dict(duration=duration, start=start, width=video['width'] if video else 960,
                height=video['height'] if video else 540, video=video['index'] if video else None,
                audio=audio['index'])


def normalize(src: Path, dst: Path, info: dict, progress) -> None:
    """Align the requested excerpt. For a sound file, draw a stereo spectrum."""
    args = ['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-y',
            '-protocol_whitelist', 'file', '-ss', str(info.get('start',0)), '-i', str(src),
            '-t', str(info['duration'])]
    if info['video'] is None:
        graph = (f"[0:{info['audio']}]aformat=channel_layouts=stereo,"
                 'showfreqs=s=800x200:r=30:mode=bar:ascale=cbrt:fscale=log:'
                 'colors=0xff8951|0xffc196:averaging=3:win_size=4096,'
                 'split=2[a][b];[b]vflip,colorchannelmixer=rr=.45:gg=.45:bb=.45[c];'
                 '[a][c]vstack,pad=960:540:(ow-iw)/2:(oh-ih)/2,'
                 'lutrgb=r=val+14:g=val+15:b=val+17,setsar=1[v]')
        args += ['-filter_complex', graph, '-map', '[v]']
    else:
        args += ['-map', f"0:{info['video']}", '-vf',
                 'fps=30:start_time=0,scale=1920:1920:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1'
                 if max(info['width'],info['height']) > 1920 else
                 'fps=30:start_time=0,scale=trunc(iw*sar/2)*2:trunc(ih/2)*2,setsar=1']
    args += ['-map', f"0:{info['audio']}", '-map_metadata', '-1', '-map_chapters', '-1',
            '-af', 'aresample=48000:async=1:first_pts=0', '-ac', '2',
            '-c:a', 'aac', '-b:a', '192k', '-c:v', 'libx264', '-threads', '5', '-crf', '17',
            '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
            '-progress', 'pipe:1', str(dst)]
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as p:
        try:
            for line in p.stdout:
                if line.startswith('out_time_us=') and 'N/A' not in line:
                    progress(min(1, int(line.split('=')[1]) / (info['duration'] * 1e6)),
                             'Preparing the performance')
        except BaseException:
            p.kill()
            raise
        if p.wait() != 0:
            raise ValueError(INVALID)
    if probe(dst)['duration'] < info['duration'] - 1:
        raise ValueError('The recording ends unexpectedly. Try an earlier end time or a complete file.')


def waveform(path: Path, count: int = 900) -> list[int]:
    samples = subprocess.check_output(['ffmpeg', '-v', 'error', '-nostdin', '-i', str(path),
                                       '-ac', '1', '-ar', '8000', '-f', 'f32le', 'pipe:1'])
    signal = np.abs(np.frombuffer(samples, dtype='<f4'))
    peaks = np.maximum.reduceat(signal, np.linspace(0, len(signal), count, endpoint=False, dtype=int))
    return np.round(np.sqrt(np.clip(peaks / max(.0001, np.percentile(peaks, 99.5)), 0, 1)) * 100).astype(int).tolist()
