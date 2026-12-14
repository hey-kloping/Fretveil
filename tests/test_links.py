"""Exercise the public link importer without network access or real recordings."""
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from studio import links


class LinkInput(TestCase):
    def test_single_video_and_sharing_text(self):
        expected = 'https://www.youtube.com/watch?v=aaaaaaaaaaa'
        for raw in [
            expected + '&list=x&index=4',
            'youtu.be/aaaaaaaaaaa?t=2',
            'https://m.youtube.com/shorts/aaaaaaaaaaa?si=x',
            'https://www.youtube.com/live/aaaaaaaaaaa',
        ]:
            self.assertEqual(links.parse_link(raw).url, expected)
        raw = '【吉他练习】 https://m.bilibili.com/video/BV1ab411c7De/?p=2&share=1 复制链接'
        self.assertEqual(links.parse_link(raw).url, 'https://www.bilibili.com/video/BV1ab411c7De?p=2')
        self.assertEqual(links.parse_link('【演奏】https://b23.tv/abc123').site, 'B23')

    def test_unsupported_and_ambiguous_links(self):
        for raw in [
            Path('take.mp4').resolve().as_uri(),
            'ftp://music.example/demo.wav',
            'http://localhost/test.wav',
            'https://u@music.example/file.mp3',
            'https://example.org:9000/track.wav',
            'https://www.youtube.com/playlist?list=xx',
            'https://bilibili.com/space/123',
            'https://vimeo.com/123456 https://youtu.be/aaaaaaaaaaa',
            'not a link',
        ]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                links.parse_link(raw)

    def test_direct_file_keeps_signature_only_for_request(self):
        source = 'https://audio.example/demo.mp3?signature=test'
        self.assertEqual(links.parse_link(source).url, source)
        with TemporaryDirectory() as tmp, patch.object(links, '_public_get') as get:
            res = get.return_value.__enter__.return_value
            res.headers = {'Content-Length': '4'}
            res.status = 200
            res.stream.return_value = [b'ab', b'cd']
            path, title, trimmed = links.fetch(links.parse_link(source), Path(tmp), 2, 5, lambda *_: None)
            self.assertEqual((title, trimmed, path.read_bytes()), ('demo', False, b'abcd'))
            self.assertEqual(path.name, 'input.mp3')

    def test_dns_and_redirects(self):
        for ip in ['127.0.0.1', '::1', '192.168.1.10', '169.254.169.254', '::ffff:127.0.0.1']:
            answers = [(socket.AF_INET, 1, 0, '', (ip, 443))]
            with patch.object(socket, 'getaddrinfo', return_value=answers), self.assertRaisesRegex(
                ValueError, 'public'
            ):
                links._public_get('https://audio.example/a.wav')
        with TemporaryDirectory() as tmp, patch.object(links, '_public_get') as get:
            res = get.return_value.__enter__.return_value
            res.status, res.headers = 302, {'Location': 'https://other.example/track.mp3'}
            with self.assertRaises(ValueError):
                links.fetch(links.parse_link('https://b23.tv/abc123'), Path(tmp), 0, None, lambda *_: None)
            self.assertEqual(get.call_count, 1)

    def test_proxy_keeps_arbitrary_origins_pinned(self):
        answers = [(socket.AF_INET, 1, 0, '', ('1.1.1.1', 443))]
        with patch.object(socket, 'getaddrinfo', return_value=answers), patch.object(
            links, 'getproxies', return_value={'https': 'http://proxy.example'}
        ), patch.object(links, 'proxy_bypass', return_value=False), patch('urllib3.ProxyManager') as proxy:
            links._public_get('https://audio.example/take.wav')
            connect = proxy.return_value.connection_from_host
            connect.assert_called_once_with('1.1.1.1', 443, scheme='https')
            self.assertEqual(proxy.call_args.kwargs['assert_hostname'], 'audio.example')
            links._public_get('https://github.com/artist/music/releases/download/demo/take.wav')
            connect.assert_called_with('github.com', 443, scheme='https')

    def test_cut_downloader(self):
        with TemporaryDirectory() as tmp, patch.object(links.subprocess, 'Popen') as launch:
            folder = Path(tmp).resolve()
            work = folder / 'attempt'
            work.mkdir()
            child = patch.object(links.tempfile, 'mkdtemp', return_value=str(work))
            child.start()
            self.addCleanup(child.stop)
            source = work / 'input.webm'
            source.write_bytes(b'download')
            (work / 'info.json').write_text(json.dumps(dict(title='Test', duration=3600)))
            (work / 'done.json').write_text(json.dumps(str(source)))
            proc = launch.return_value
            proc.returncode = proc.poll.return_value = 0
            link = links.parse_link('https://youtu.be/aaaaaaaaaaa')
            self.assertEqual(links.fetch(link, folder, 77, 82, lambda *_: None), (source, 'Test', True))
            args = launch.call_args.args[0]
            self.assertIn('--no-playlist', args)
            self.assertIn('--ignore-config', args)
            self.assertIn('*77-82', args)
            self.assertNotIn(link.url, args)
            self.assertFalse(launch.call_args.kwargs.get('shell'))
            with self.assertRaisesRegex(ValueError, '20 minutes'):
                links.fetch(link, folder, 0, None, lambda *_: None)

    def test_stalled_stream_retries_once(self):
        with TemporaryDirectory() as tmp, patch.object(links.subprocess, 'Popen') as launch, patch.object(
            links, '_stop'
        ) as stop, patch.object(links.time, 'sleep'), patch.object(links.time, 'monotonic') as clock:
            clock.side_effect = range(0, 3000, 50)
            launch.return_value.poll.return_value = None
            with self.assertRaisesRegex(ValueError, 'timed out'):
                links.fetch(
                    links.parse_link('https://youtu.be/aaaaaaaaaaa'), Path(tmp), 0, 6, lambda *_: None
                )
            self.assertEqual(launch.call_count, 2)
            self.assertEqual(stop.call_count, 2)
            args = launch.call_args.args[0]
            self.assertIn('height<=720', args[args.index('-f') + 1])
            self.assertIn('*0-6', args)

    def test_cancel_terminates_download(self):
        with TemporaryDirectory() as tmp, patch.object(links.subprocess, 'Popen') as launch, patch.object(
            links, '_stop'
        ) as stop:
            launch.return_value.poll.return_value = None

            def cancel(amount, _message):
                if amount > 0.03:
                    raise InterruptedError

            with self.assertRaises(InterruptedError):
                links.fetch(links.parse_link('https://youtu.be/aaaaaaaaaaa'), Path(tmp), 0, 6, cancel)
            stop.assert_called_once_with(launch.return_value)

    def test_clip_limits(self):
        for a, b, length in [
            (0, 1201, None),
            (0, None, 2500),
            (2, 1, 40),
            (-1, 4, 50),
            (9, 12, 10),
            (8, 8.3, 20),
            (float('inf'), None, None),
            (0, float('nan'), None),
        ]:
            with self.assertRaises(ValueError):
                links.check_range(a, b, length)
        links.check_range(1250, 1300, 1800)
