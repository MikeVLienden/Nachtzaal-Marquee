import unittest, tempfile, os, json, threading, urllib.request as rq, urllib.error, shutil
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from app.core import *
from app.plex import Plex, safe
from app.catalog import Catalog, jf_rows, filtered, merge
from app.launch import resolve, focus_command


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        path = ur.urlsplit(self.path)
        q = ur.parse_qs(path.query)
        auth = self.headers.get('Authorization', '')
        self.server.calls.append((path.path, auth, self.headers.get('X-Plex-Token')))
        if self.server.fail:
            self.send_error(503)
            return
        if path.path == '/redirect':
            self.send_response(301)
            self.send_header('Location', 'http://example.invalid/')
            self.end_headers()
            return
        if path.path.startswith('/Videos/') or path.path.startswith('/library/parts/'):
            if self.headers.get('Range'):
                data = b'bc'
                self.send_response(206)
                self.send_header('Content-Range', 'bytes 1-2/3')
            else:
                data = b'abc'
                self.send_response(200)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path.path == '/Items':
            v = {
                'Items': [
                    {
                        'Id': '1',
                        'Name': 'Alien',
                        'Type': 'Movie',
                        'DateCreated': '2020-01-01T00:00:00Z',
                        'Genres': ['Science Fiction'],
                        'ProviderIds': {'Imdb': 'tt0078748'},
                        'CommunityRating': 8.5,
                    }
                ],
                'TotalRecordCount': 1,
            }
        elif path.path == '/UserItems/Resume':
            v = {'Items': []}
        elif path.path == '/library/sections':
            v = {'MediaContainer': {'Directory': [{'key': '1', 'type': 'movie'}]}}
        elif path.path == '/library/sections/1/all':
            v = {
                'MediaContainer': {
                    'Metadata': [
                        {
                            'type': 'movie',
                            'ratingKey': '123',
                            'title': 'Alien',
                            'rating': 8.6,
                            'Guid': [{'id': 'imdb://tt0078748'}],
                            'Rating': [
                                {'image': 'imdb://image.rating', 'value': 8.5},
                                {'image': 'rottentomatoes://image.rating.ripe', 'type': 'critic', 'value': 9.3},
                            ],
                        }
                    ]
                }
            }
        elif path.path == '/library/onDeck':
            v = {'MediaContainer': {'Metadata': []}}
        elif path.path.startswith('/Items/') and '/Images/' in path.path:
            self.send_error(404)
            return
        else:
            self.send_error(404)
            return
        data = json.dumps(v).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def server():
    h = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    h.calls = []
    h.fail = False
    threading.Thread(target=h.serve_forever, daemon=True).start()
    return h, 'http://127.0.0.1:' + str(h.server_port)


class Cases(unittest.TestCase):
    def test_focus_hook_protected_and_off_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / 'apps.json'
            self.assertIsNone(focus_command(f))
            save_session(f, {})
            self.assertIsNone(focus_command(f))
            save_session(f, {'focusCommand': ['/bin/true']})
            self.assertEqual(focus_command(f), ['/bin/true'])
            f.chmod(0o644)
            with self.assertRaises(ValueError):
                focus_command(f)
            f.chmod(0o600)
            symlink = Path(d) / 'link'
            symlink.symlink_to(f)
            with self.assertRaises(OSError):
                focus_command(symlink)
            save_session(f, {'focusCommand': ['true']})
            with self.assertRaises(ValueError):
                focus_command(f)
            save_session(f, {'focusCommand': '/bin/true'})
            with self.assertRaises(ValueError):
                focus_command(f)

    def test_gateway(self):
        h, url = server()
        self.addCleanup(h.server_close)
        self.addCleanup(h.shutdown)
        c = Client(url, 'me', 'mock')
        r = Relay(c)
        self.addCleanup(r.close)
        with self.assertRaises(urllib.error.HTTPError):
            c.request('/redirect')
        stream = r.stream('1', '1')
        with rq.urlopen(rq.Request(stream, headers={'Range': 'bytes=1-2'})) as f:
            self.assertEqual((f.status, f.read(), f.headers['Content-Range']), (206, b'bc', 'bytes 1-2/3'))
        self.assertNotIn('mock', stream)
        self.assertIn('Token="mock"', h.calls[-1][1])
        with self.assertRaises(urllib.error.HTTPError):
            rq.urlopen(stream.replace(r.cap, 'invalid'))
        with self.assertRaises(urllib.error.HTTPError):
            rq.urlopen(r.url('play', 'bad'))
        p = Plex(url, 'plex', 'psecret')
        pr = Relay(p)
        self.addCleanup(pr.close)
        self.assertEqual(rq.urlopen(pr.asset('/library/parts/100/a/movie.mkv', 'part')).read(), b'abc')
        self.assertEqual(h.calls[-1][2], 'psecret')

    def test_catalogue(self):
        h, url = server()
        self.addCleanup(h.server_close)
        self.addCleanup(h.shutdown)
        with tempfile.TemporaryDirectory() as d:
            j = Catalog('jellyfin', Client(url, 'user', 'tok'), Path(d))
            p = Catalog('plex', Plex(url, 'plex', 'plexTok'), Path(d))
            j.refresh()
            p.refresh()
            merged = merge(j.snap['library'] + p.snap['library'])
            self.assertEqual(len(merged), 1)
            self.assertEqual(merged[0]['copies'], ['j_1', 'p_123'])
            self.assertEqual(merged[0]['scores']['IMDb'], '8.5')
            self.assertEqual(merged[0]['scores']['RT critici'], '93%')
            self.assertEqual(len(filtered(merged, 'films', genre='science fiction')), 1)
            self.assertEqual(merge(j.snap['library'] + p.snap['library'], 'plex')[0]['id'], 'p_123')
            before = p.snap.copy()
            h.fail = True
            with self.assertRaises(urllib.error.HTTPError):
                p.refresh()
            self.assertEqual(p.snap, before)
            self.assertEqual(Catalog('plex', p.c, Path(d)).snap, before)

    def test_no_fake_ratings(self):
        item = {
            'type': 'episode',
            'ratingKey': '3',
            'title': 'Episode',
            'grandparentTitle': 'Show',
            'grandparentRating': 9.9,
        }
        self.assertNotIn('IMDb', Plex('https://foo.invalid', 'p', 'x').convert([item])[0]['scores'])

    def test_topics(self):
        for s in ('file:///usr', 'https://user:pass@server', 'abc', 'https://srv/path?q=foo'):
            with self.assertRaises(ValueError):
                base_url(s)
        self.assertEqual(safe('http://bad.invalid/foo'), '')
        self.assertEqual(safe('/library/metadata/4/../5'), '')
        eph = jf_rows(
            [{'Type': 'Episode', 'Id': 'a', 'Name': 'Hi', 'SeriesName': 'S', 'ParentIndexNumber': 1, 'IndexNumber': 2}]
        )[0]
        self.assertEqual(eph['sub'], 'S1 · E2   S')

    def test_auth_permissions(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / 'app' / 'session.json'
            save_session(f, {'token': 'testing'})
            self.assertEqual(f.stat().st_mode & 0o777, 0o600)
            self.assertEqual(load_session(f)['token'], 'testing')
            f.chmod(0o644)
            with self.assertRaises(ValueError):
                load_session(f)

    def test_argv_only(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / 'apps.json'
            f.write_text(json.dumps({'commands': {'plex': ['/bin/echo', '; false']}}))
            self.assertEqual(resolve('plex', f), ['/bin/echo', '; false'])
            with self.assertRaises(ValueError):
                resolve('xx', f)
            with self.assertRaises(ValueError):
                resolve('retro', f)


if __name__ == '__main__':
    unittest.main()
