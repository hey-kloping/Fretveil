"""Import a single public recording. Keep URLs and downloader logs out of projects."""
from dataclasses import dataclass
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import parse_qs, unquote, urljoin, urlsplit
from urllib.request import getproxies, proxy_bypass

from .media import MAX_BYTES, MAX_SECONDS, SUFFIXES

INVALID = 'Paste a public YouTube, Bilibili, Vimeo or SoundCloud track link, or an HTTPS media file URL.'
TOO_BIG = 'The download exceeds 4 GB. Select a shorter clip or import a smaller local file.'
TOO_LONG = 'Select up to 20 minutes using Start and End, then try again.'
TIMEOUT = 'The download timed out. Check the connection or import a local copy.'
DOWNLOAD_FAILED = (
    'Could not download this recording. Check that the link is public and playable, or import a local copy.'
)
NO_FORMAT = 'No accessible media stream was found. Try another link or a local file.'


class _RetryDownload(ValueError):
    """A transient error for which another media format may work."""


@dataclass(frozen=True)
class Link:
    site: str
    url: str


def parse_link(text):
    """Strip sharing text and tracking parameters. Never import a playlist."""
    if len(text) > 4096 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', text):
        raise ValueError(INVALID)
    text = text.strip()
    if re.match(
        r'^(?:www\.|m\.)?(?:youtube\.com|youtu\.be|bilibili\.com|b23\.tv|vimeo\.com|soundcloud\.com)/',
        text,
        re.I,
    ):
        text = 'https://' + text
    urls = re.findall(r'https?://[^\s<>【】"]+', text, re.I)
    if len(urls) != 1:
        raise ValueError(INVALID)
    raw = urls[0].rstrip('。，！、）】」』')
    try:
        u = urlsplit(raw)
        if not u.hostname or u.username is not None or u.port is not None or '\\' in raw:
            raise ValueError
        host = u.hostname.encode('idna').decode('ascii')
    except (ValueError, UnicodeError):
        raise ValueError(INVALID) from None
    q = parse_qs(u.query)
    path = u.path.rstrip('/')
    if host in (
        'youtube.com',
        'www.youtube.com',
        'm.youtube.com',
        'music.youtube.com',
        'youtu.be',
        'www.youtu.be',
        'www.youtube-nocookie.com',
    ):
        if host.endswith('youtu.be'):
            video = path.lstrip('/')
        elif path == '/watch':
            video = q.get('v', [''])[0]
        else:
            video = re.sub(r'^/(shorts|embed|live)/', '', path)
        if not re.fullmatch(r'[A-Za-z0-9_-]{11}', video):
            raise ValueError('Choose one YouTube video, not a playlist or channel.')
        return Link('YouTube', 'https://www.youtube.com/watch?v=' + video)
    if host in ('bilibili.com', 'www.bilibili.com', 'm.bilibili.com'):
        m = re.fullmatch(r'/video/(BV[A-Za-z0-9]{10}|av[0-9]{1,16})', path, re.I)
        page = q.get('p', ['1'])[0]
        if not m or not re.fullmatch('[1-9][0-9]{0,4}', page):
            raise ValueError('Choose a single Bilibili video or a specific part.')
        return Link('Bilibili', 'https://www.bilibili.com/video/' + m[1] + '?p=' + page)
    if host in ('b23.tv', 'bili2233.cn') and re.fullmatch('/[A-Za-z0-9_-]{3,32}', path):
        return Link('B23', 'https://' + host + path)
    if host in ('www.vimeo.com', 'vimeo.com', 'player.vimeo.com') and re.fullmatch(
        r'/(?:video/)?[0-9]{4,15}', path
    ):
        return Link('Vimeo', 'https://vimeo.com/' + path.split('/')[-1])
    if host in ('soundcloud.com', 'www.soundcloud.com', 'm.soundcloud.com') and re.fullmatch(
        r'/[\w-]+/[\w-]+', path
    ):
        return Link('SoundCloud', 'https://soundcloud.com' + path)
    if (
        u.scheme == 'https'
        and Path(u.path).suffix.lower() in SUFFIXES
        and '.' in host
        and not host.endswith(('.local', '.internal', '.localhost'))
        and re.fullmatch(r'[\w.-]+', host, flags=re.ASCII)
    ):
        return Link('HTTPS', raw.split('#', 1)[0])
    raise ValueError(INVALID)


def check_range(start, end, duration=None):
    if not math.isfinite(start) or start < 0 or (duration and start >= duration):
        raise ValueError('Choose a start time within the recording.')
    if end is not None and (
        not math.isfinite(end) or end - start < 1 or (duration and end > duration + 0.5)
    ):
        raise ValueError('Choose an end within the recording, at least one second after the start.')
    stop = end if end is not None else duration
    if stop and stop - start > MAX_SECONDS:
        raise ValueError(TOO_LONG)


def _public_get(url):
    """Check every redirect and pin user-supplied origins to public addresses."""
    import urllib3
    import certifi

    u = urlsplit(url)
    host = u.hostname
    if u.scheme != 'https' or not host or u.username is not None or u.port is not None or '\\' in url:
        raise ValueError(INVALID)
    host = host.encode('idna').decode('ascii')
    addresses = {row[4][0] for row in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    ips = [ipaddress.ip_address(value) for value in addresses]
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        raise ValueError('Links must point to a public site. For local files, choose Local file.')
    target = (u.path or '/') + ('?' + u.query if u.query else '')
    settings = dict(
        server_hostname=host,
        assert_hostname=host,
        cert_reqs='CERT_REQUIRED',
        ca_certs=certifi.where(),
        timeout=urllib3.Timeout(connect=6, read=12),
    )
    targets = sorted(addresses, key=lambda a: ':' in a)
    proxy = getproxies().get('https', '')
    manager = None
    if proxy.startswith(('http://', 'https://')) and not proxy_bypass(host):
        manager = urllib3.ProxyManager(proxy, **settings)
        # Some proxies route by CONNECT name. Keep arbitrary hosts pinned, even behind a proxy.
        if host in (
            'github.com',
            'release-assets.githubusercontent.com',
            'objects.githubusercontent.com',
            'raw.githubusercontent.com',
            'b23.tv',
            'bili2233.cn',
        ):
            targets = [host]
    for addr in targets:
        pool = (
            manager.connection_from_host(addr, 443, scheme='https')
            if manager
            else urllib3.HTTPSConnectionPool(addr, 443, **settings)
        )
        try:
            return pool.urlopen(
                'GET',
                target,
                headers={
                    'Host': host,
                    'User-Agent': 'Mozilla/5.0 Fretveil/1.1',
                    'Accept-Encoding': 'identity',
                },
                redirect=False,
                preload_content=False,
                retries=False,
            )
        except urllib3.exceptions.HTTPError:
            pool.close()
    raise ValueError('Could not reach the public media server. Check the link or choose a local file.')


def _public_file(link, folder, report):
    import urllib3

    url = link.url
    deadline = time.monotonic() + 1200
    try:
        for _ in range(6):
            report(0.02, 'Checking the public link')
            with _public_get(url) as response:
                if response.status in (301, 302, 303, 307, 308) and response.headers.get('Location'):
                    url = urljoin(url, response.headers['Location'])
                    if link.site == 'B23':
                        dest = parse_link(url)
                        if dest.site != 'Bilibili':
                            raise ValueError(
                                'Use the full bilibili.com video link instead of this short link.'
                            )
                        return dest
                    continue
                if response.status != 200 or link.site == 'B23':
                    raise ValueError(
                        'This link is unavailable. Try the full public URL or import a local file.'
                    )
                if response.headers.get('Content-Type', '').lower().startswith('text/'):
                    raise ValueError('This is a web page. Use a direct media link or choose a local file.')
                size = int(response.headers.get('Content-Length') or 0)
                if size > MAX_BYTES:
                    raise ValueError(TOO_BIG)
                name = Path(unquote(urlsplit(link.url).path)).name
                path = folder / ('input' + Path(urlsplit(link.url).path).suffix.lower())
                total = 0
                with path.open('wb') as stream:
                    for block in response.stream(128 * 1024, decode_content=False):
                        total += len(block)
                        if total > MAX_BYTES:
                            raise ValueError(TOO_BIG)
                        if time.monotonic() > deadline:
                            raise ValueError(TIMEOUT)
                        report(
                            min(0.96, total / size) if size else 0.1,
                            f'Downloading media · {total/1048576:.1f} MB',
                        )
                        stream.write(block)
                return path, Path(name).stem
    except (urllib3.exceptions.HTTPError, OSError, UnicodeError):
        raise ValueError(
            'The media download stopped. Check the connection or import a local file.'
        ) from None
    raise ValueError('Too many redirects. Paste the final media link.')


def _error(text):
    text = text.lower()
    if 'no module named yt_dlp' in text:
        return 'Link import needs yt-dlp. Run deploy.py install and restart Fretveil.'
    if any(
        x in text
        for x in (
            'sign in',
            'login',
            'cookie',
            'members-only',
            'private video',
            'premium',
            '403',
            '429',
            'bot',
        )
    ):
        return 'The site requires sign-in or blocked this request. Try another public link or import a local copy.'
    if any(x in text for x in ('region', 'country', 'geo restricted')):
        return 'This video is unavailable in your region. Choose another recording.'
    if 'larger than' in text or 'max-filesize' in text:
        return TOO_BIG
    if 'timed out' in text or 'network is unreachable' in text:
        return TIMEOUT
    if 'requested format' in text or 'no video formats' in text:
        return NO_FORMAT
    return DOWNLOAD_FAILED


def _stop(proc):
    if proc.poll() is not None:
        return
    if os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True, check=False)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.wait()


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8').strip().splitlines()[0])
    except (ValueError, IndexError, FileNotFoundError):
        return None


def _download(link, folder, start, end, report, *, fallback=False):
    # Fixed output names and isolated configuration. Neither cookies nor browser profiles are imported.
    cmd = [
        sys.executable,
        '-I',
        '-m',
        'yt_dlp',
        '--ignore-config',
        '--no-plugin-dirs',
        '--no-cache-dir',
        '--no-playlist',
        '--playlist-items',
        '1',
        '--js-runtimes',
        'node',
        '--socket-timeout',
        '18',
        '--retries',
        '2',
        '--fragment-retries',
        '2',
        '--extractor-retries',
        '1',
        '--max-filesize',
        str(MAX_BYTES),
        '--no-simulate',
        '--no-progress',
        '--no-colors',
        '--print-to-file',
        'before_dl:%(.{title,duration,is_live,live_status})j',
        'info.json',
        '--print-to-file',
        'after_move:%(filepath)j',
        'done.json',
        '--output',
        'input.%(ext)s',
        '-f',
        'b[height<=720][protocol^=http]/bv[height<=720][protocol^=http][ext=mp4]+ba[ext=m4a]/b[height<=720]/ba/b'
        if fallback
        else 'bv[height<=1080][protocol^=http]+ba[protocol^=http]/b[height<=1080]/ba/b',
        '--batch-file',
        '-',
    ]
    if start or end is not None:
        cmd.extend(
            [
                '--download-sections',
                f"*{start}-{end if end is not None else 'inf'}",
                '--force-keyframes-at-cuts',
                '--downloader-args',
                'ffmpeg_i:-rw_timeout 25000000',
            ]
        )
    report(0.03, f'Reading {link.site} recording')
    deadline = time.monotonic() + 1200
    last_change = time.monotonic()
    previous = None
    info = None
    with tempfile.TemporaryFile() as log:
        proc = subprocess.Popen(
            cmd,
            cwd=folder,
            stdin=subprocess.PIPE,
            stdout=log,
            stderr=log,
            start_new_session=os.name != 'nt',
            env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
        )
        try:
            proc.stdin.write((link.url + '\n').encode())
            proc.stdin.close()
            while True:
                done = proc.poll() is not None
                if info is None:
                    info = _read_json(folder / 'info.json')
                    if info:
                        if info.get('is_live') or info.get('live_status') in ('is_live', 'is_upcoming'):
                            raise ValueError('Live streams are not supported. Use a finished recording.')
                        check_range(start, end, info.get('duration'))
                sizes = []
                for partial in folder.glob('input.*'):
                    try:
                        sizes.append(partial.stat().st_size)
                    except FileNotFoundError:
                        pass  # The downloader can merge or rename files during polling.
                size = sum(sizes)
                if size > MAX_BYTES * 2 or max(sizes, default=0) > MAX_BYTES:
                    raise ValueError(TOO_BIG)
                if time.monotonic() > deadline:
                    raise ValueError(TIMEOUT)
                # The FFmpeg subprocess can stall while seeking a remote clip, even with rw_timeout.
                state = (bool(info), size)
                if previous != state:
                    previous, last_change = state, time.monotonic()
                elif not done and time.monotonic() - last_change > 75:
                    raise _RetryDownload(TIMEOUT)
                if info:
                    label = (
                        f'Downloading {link.site} · {size/1048576:.1f} MB'
                        if size
                        else 'Preparing media streams'
                    )
                    report(0.25 if not size else 0.58, label)
                else:
                    report(0.04, f'Connecting to {link.site}')
                if done:
                    break
                time.sleep(0.25)
        finally:
            _stop(proc)
        result = _read_json(folder / 'done.json')
        if proc.returncode or not result or not info:
            log.seek(0)
            message = _error(log.read(262144).decode(errors='replace'))
            if message in (TIMEOUT, NO_FORMAT) or (info and message == DOWNLOAD_FAILED):
                raise _RetryDownload(message)
            raise ValueError(message)
    path = Path(result).resolve()
    if path.parent != folder.resolve() or not path.name.startswith('input.') or not path.is_file():
        raise ValueError('The download did not produce a playable file.')
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(TOO_BIG)
    return path, info.get('title') or link.site


def fetch(link, folder, start, end, report):
    """Return a local file and its timing origin. Web clips were trimmed by FFmpeg already."""
    check_range(start, end)
    if link.site in ('B23', 'HTTPS'):
        result = _public_file(link, folder, report)
        if link.site == 'HTTPS':
            return result[0], result[1], False
        link = result
    # Give a stalled video stream one more try using a smaller, preferably combined format.
    trimmed = bool(start or end is not None)
    for fallback in (False, True):
        attempt = Path(tempfile.mkdtemp(dir=folder))
        try:
            progress = (
                (lambda amount, msg: report(amount, f'Retrying at lower quality · {msg}'))
                if fallback
                else report
            )
            source, title = _download(link, attempt, start, end, progress, fallback=fallback)
            return source, title, trimmed
        except _RetryDownload:
            if fallback or link.site == 'SoundCloud':
                raise
            shutil.rmtree(attempt)
