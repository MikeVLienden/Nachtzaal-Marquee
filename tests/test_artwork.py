"""Loopback HTTP integration: count the actual provider requests, not UI cache hits."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import urlopen, Request
from app.artwork import ArtworkCache, MAX_IMAGE
from app.core import Client, Relay, rows
from app.plex import Plex

UNDECODABLE_PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l2cAAAAASUVORK5CYII='
)

# Two actual 1x1 PNGs; the old nominal PNG above has a bad IDAT CRC.
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGMQ3G4NAAHgAQQUaoo8AAAAAElFTkSuQmCC')
PNG2 = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGOQ8j8EAAGyASxm4xv4AAAAAElFTkSuQmCC')


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        srv = self.server
        path = urlsplit(self.path).path
        with srv.lock:
            srv.calls.append(
                (
                    self.path,
                    self.headers.get('If-None-Match'),
                    self.headers.get('Range'),
                    self.headers.get('Accept', ''),
                )
            )
        if srv.delay:
            time.sleep(srv.delay)
        if getattr(srv, 'status', 200) in (401, 403, 404, 410):
            self.send_error(srv.status)
            return
        if path.startswith('/library/parts/') or path.startswith('/Videos/'):
            data = b'abc'
            code = 200
            if self.headers.get('Range'):
                data = b'bc'
                code = 206
            self.send_response(code)
            self.send_header('Content-Type', 'video/mp4')
            if code == 206:
                self.send_header('Content-Range', 'bytes 1-2/3')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.headers.get('If-None-Match') == srv.etag and srv.etag:
            self.send_response(304)
            self.send_header('Cache-Control', srv.cc)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Content-Length', str(srv.length if srv.length is not None else len(srv.data)))
        self.send_header('Cache-Control', srv.cc)
        self.send_header('Content-Type', srv.mime)
        self.send_header('ETag', srv.etag)
        self.end_headers()
        self.wfile.write(srv.data)


class ArtworkCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'pictures'
        self.h = ThreadingHTTPServer(('127.0.0.1', 0), Upstream)
        self.h.daemon_threads = True
        self.h.cc = 'private, max-age=60'
        self.h.etag = '"v1"'
        self.h.delay = 0
        self.h.mime = 'image/png'
        self.h.calls = []
        self.h.lock = threading.Lock()
        self.h.data = PNG
        self.h.length = None
        threading.Thread(target=self.h.serve_forever, daemon=True).start()
        self.addCleanup(self.h.server_close)
        self.addCleanup(self.h.shutdown)
        self.url = f'http://127.0.0.1:{self.h.server_port}'
        self.sentinel = 'secret-not-to-be-persisted'
        self.client = Client(self.url, 'unique-user-name', self.sentinel)
        self.now = 1000
        self.cache = ArtworkCache(self.root, clock=lambda: self.now)
        self.relays = []
        self.addCleanup(self.closeall)

    def closeall(self):
        for r in self.relays:
            r.close()

    def relay(self, client=None, cache=None):
        r = Relay(client or self.client, cache or self.cache)
        self.relays.append(r)
        return r

    def fetch(self, url):
        with urlopen(url, timeout=4) as r:
            return r.read()

    def test_episode_artwork_is_wide_primary_and_jellyfin_only(self):
        r = self.relay()
        self.assertEqual(self.fetch(r.url('episode', 'episode1', 'tag1')), PNG)
        self.assertIn('/Items/episode1/Images/Primary?', self.h.calls[-1][0])
        self.assertIn('maxWidth=960', self.h.calls[-1][0])
        self.assertIn('tag=tag1', self.h.calls[-1][0])
        self.assertEqual(self.fetch(r.url('episode', 'episode1', 'tag1')), PNG)
        self.assertEqual(len(self.h.calls), 1)
        self.assertEqual(self.fetch(r.url('poster', 'episode1', 'tag1')), PNG)
        self.assertIn('maxWidth=380', self.h.calls[-1][0])
        self.assertEqual(len(self.h.calls), 2)
        self.assertEqual(self.fetch(r.url('episode', 'episode1', 'tag1')), PNG)
        self.assertEqual(len(self.h.calls), 2)
        p = self.relay(Plex(self.url, 'unique-user-name', self.sentinel))
        with self.assertRaises(HTTPError) as e:
            self.fetch(p.url('episode', 'episode1', 'tag1'))
        self.assertEqual(e.exception.code, 404)
        self.assertEqual(len(self.h.calls), 2)

    def test_tab_switch_concurrent_and_cold_process(self):
        r = self.relay()
        self.h.delay = 0.1
        movie = r.url('poster', 'movie', 'tag1')
        series = r.url('poster', 'series', 'tag1')
        with ThreadPoolExecutor(max_workers=8) as ex:
            self.assertEqual(list(ex.map(self.fetch, [movie] * 8)), [PNG] * 8)
        self.assertEqual(len(self.h.calls), 1)
        self.assertEqual(self.fetch(series), PNG)
        self.assertEqual(self.fetch(movie), PNG)
        self.assertEqual(len(self.h.calls), 2)
        r2 = self.relay(cache=ArtworkCache(self.root, clock=lambda: self.now))
        self.assertNotEqual(r2.url('poster', 'movie', 'tag1'), movie)
        self.fetch(r2.url('poster', 'movie', 'tag1'))
        self.assertEqual(len(self.h.calls), 2)
        self.fetch(r2.url('poster', 'movie', 'tag2'))
        self.assertEqual(len(self.h.calls), 3)
        self.assertIn('tag=tag2', self.h.calls[-1][0])
        self.assertEqual(0o700, self.root.stat().st_mode & 0o777)
        for f in self.root.iterdir():
            self.assertEqual(0o600, f.stat().st_mode & 0o777)
            raw = f.read_bytes() + f.name.encode()
            for word in (self.sentinel, 'unique-user-name', 'http://', 'movie', 'tag1', 'Authorization'):
                self.assertNotIn(word.encode(), raw)

    def test_revalidation_mutation_and_no_store(self):
        r = self.relay()
        u = r.url('poster', '123')
        self.fetch(u)
        self.now += 61
        self.assertEqual(self.fetch(u), PNG)
        self.assertEqual(len(self.h.calls), 2)
        self.assertEqual(self.h.calls[-1][1], '"v1"')
        self.now += 61
        self.h.etag = '"v2"'
        self.h.data = PNG2
        self.assertEqual(self.fetch(u), self.h.data)
        self.assertEqual(self.h.calls[-1][1], '"v1"')
        self.now += 61
        self.h.cc = 'no-store'
        self.fetch(u)
        self.fetch(u)
        self.assertEqual(len(self.h.calls), 5)
        self.assertIsNone(self.h.calls[-1][1])
        self.assertFalse(any(self.root.glob('*.art')))

    def test_identity_new_provider_account_credential_and_origin(self):
        self.fetch(self.relay().url('poster', '123'))
        self.fetch(self.relay(Client(self.url, 'other', self.sentinel)).url('poster', '123'))
        self.fetch(self.relay(Client(self.url, 'unique-user-name', 'othersecret')).url('poster', '123'))
        self.fetch(self.relay(Plex(self.url, 'unique-user-name', self.sentinel)).url('poster', '123'))
        self.fetch(
            self.relay(Client(self.url.replace('127.0.0.1', 'localhost'), 'unique-user-name', self.sentinel)).url(
                'poster', '123'
            )
        )
        self.assertEqual(len(self.h.calls), 5)

    def test_plex_open_screen_only_current_catalog_and_response_policy(self):
        from app.main import Backend
        from app.catalog import Catalog
        from types import SimpleNamespace

        self.h.cc = 'no-cache'
        self.h.etag = ''
        r = self.relay(Plex(self.url, 'plex', 'p_token'))
        path = '/library/metadata/11/thumb/1749999'
        u = r.asset(path)
        # Disk-only/restored catalog has no authority. The stream and unversioned paths can never enter.
        c = Catalog('plex', r.client, Path(self.temp.name))
        b = SimpleNamespace(relays={'plex': r}, catalogs={'plex': c})
        self.assertFalse(Backend.mayRetainArtwork(b, u))
        self.fetch(u)
        self.assertEqual(r.presented_asset(u), path)
        self.assertFalse(Backend.mayRetainArtwork(b, u))
        c.c.all = lambda _previous: [{'posterPath': path}]
        c.c.resume_all = lambda: []
        c.refresh()
        self.assertTrue(Backend.mayRetainArtwork(b, u))
        self.fetch(u)
        self.assertEqual(len(self.h.calls), 2)  # HTTP no-cache NOT overridden
        self.assertTrue(all(call[1] is None for call in self.h.calls))
        old = Catalog('plex', r.client, Path(self.temp.name))
        self.assertFalse(old.live_art)
        other = self.relay(Plex(self.url, 'plex', 'different-token'))
        self.assertFalse(other.presented_asset(u))
        plain = r.asset('/library/metadata/11/thumb')
        self.fetch(plain)
        self.assertFalse(r.presented_asset(plain))
        self.h.cc = 'no-store'
        self.fetch(u)
        self.assertFalse(Backend.mayRetainArtwork(b, u))
        self.h.cc = 'no-cache'
        self.fetch(u)
        self.assertTrue(Backend.mayRetainArtwork(b, u))
        self.h.status = 403
        with self.assertRaises(HTTPError):
            self.fetch(u)
        self.assertFalse(Backend.mayRetainArtwork(b, u))
        # The next successful or failed catalog check also prunes removed authorizations.
        c.c.all = lambda _previous: []
        c.refresh()
        self.assertFalse(c.live_art)

    def test_lru_caps(self):
        cache = ArtworkCache(self.root, ram=len(PNG) + 1, disk=512, disk_count=2, clock=lambda: self.now)
        r = self.relay(cache=cache)
        for i in ('a', 'b', 'a', 'c', 'a'):
            self.fetch(r.url('poster', i))
            time.sleep(0.015)
        self.assertEqual(len(self.h.calls), 3)
        self.fetch(r.url('poster', 'b'))
        self.assertEqual(len(self.h.calls), 4)
        self.assertLessEqual(cache._size, cache.ram)
        files = list(self.root.glob('*.art'))
        self.assertLessEqual(len(files), 2)
        self.assertLessEqual(sum(f.stat().st_size for f in files), 512)

    def test_bad_image_not_stored(self):
        r = self.relay()
        u = r.url('poster', 'odd')
        for mime, data, length in [
            ('text/html', b'<html/>', None),
            ('image/png', b'not an image', None),
            ('image/png', PNG, MAX_IMAGE + 1),
        ]:
            self.h.mime, self.h.data, self.h.length = mime, data, length
            with self.assertRaises(HTTPError) as err:
                self.fetch(u)
            self.assertEqual(err.exception.code, 502)
        self.assertFalse(any(self.root.glob('*.art')))

    def test_parts_and_ranges_outside_cache(self):
        r = self.relay(Plex(self.url, 'plex', 'p_token'))
        art = r.asset('/library/metadata/1/art/123')
        self.fetch(art)
        self.fetch(art)
        self.assertEqual(len(self.h.calls), 1)
        for bad in ('/library/parts/1/x.mp4', '//foreign.invalid/test', '/library/metadata/1/art?token=wow'):
            self.assertFalse(r.asset(bad))
        part = r.asset('/library/parts/1/file.mp4', 'part')
        for _ in range(2):
            with urlopen(Request(part, headers={'Range': 'bytes=1-2'})) as f:
                self.assertEqual((f.status, f.read()), (206, b'bc'))
        with self.assertRaises(HTTPError):
            self.fetch(part.replace('/part/', '/asset/'))
        self.assertEqual(len(self.h.calls), 3)
        r2 = self.relay()
        stream = r2.stream('123', '123')
        self.fetch(stream)
        self.fetch(stream)
        self.assertEqual(len(self.h.calls), 5)
        self.assertEqual(len(list(self.root.glob('*.art'))), 1)

    def test_absence_dampened_retry_but_authentication_never_cached(self):
        r = self.relay()
        u = r.url('poster', 'missing')
        self.h.status = 404
        for _ in range(2):
            with self.assertRaises(HTTPError) as err:
                self.fetch(u)
            self.assertEqual(err.exception.code, 404)
        self.assertEqual(len(self.h.calls), 1)
        self.now += 121
        self.h.status = 401
        for _ in range(2):
            with self.assertRaises(HTTPError) as err:
                self.fetch(u)
            self.assertEqual(err.exception.code, 401)
        self.assertEqual(len(self.h.calls), 3)
        self.assertFalse(any(self.root.glob('*.art')))

    def test_source_response_must_render_before_storing(self):
        from PySide6.QtGui import QImage

        self.assertTrue(QImage.fromData(UNDECODABLE_PNG).isNull())
        self.h.data = UNDECODABLE_PNG
        url = self.relay().url('poster', 'source-corrupt')
        with self.assertRaises(HTTPError) as err:
            self.fetch(url)
        self.assertEqual(err.exception.code, 502)
        self.assertFalse(any(self.root.glob('*.art')))
        self.h.data = PNG
        self.assertEqual(self.fetch(url), PNG)
        self.assertFalse(QImage.fromData(self.fetch(url)).isNull())
        self.assertEqual(len(self.h.calls), 2)

    def test_request_only_advertises_decodable_image_codecs(self):
        from PySide6.QtGui import QImageReader

        self.fetch(self.relay().url('poster', 'negotiated'))
        codecs = {bytes(f).decode() for f in QImageReader.supportedImageFormats()}
        accepts = self.h.calls[-1][3].split(',')
        self.assertTrue({'image/jpeg', 'image/png'} <= set(accepts))
        self.assertTrue(all(x.removeprefix('image/') in codecs for x in accepts), accepts)
        self.assertEqual('image/avif' in accepts, 'avif' in codecs)

    def test_equal_length_cold_disk_damage_replaced(self):
        self.fetch(self.relay().url('poster', 'cold-corrupt'))
        path = next(self.root.glob('*.art'))
        before = path.read_bytes()
        header, body = before.split(b'\n', 1)
        # Flip a payload byte, keeping magic, file length, cache metadata unchanged.
        bad = bytearray(body)
        bad[44] ^= 0xFF
        path.write_bytes(header + b'\n' + bad)
        url = self.relay(cache=ArtworkCache(self.root, clock=lambda: self.now)).url('poster', 'cold-corrupt')
        self.assertEqual(self.fetch(url), PNG)
        self.assertEqual(len(self.h.calls), 2)
        self.assertIsNone(self.h.calls[-1][1])  # wrong local bytes must not pass revalidation

    def test_legacy_cache_entry_lazily_reused_when_good_replaced_when_bad(self):
        import json

        self.fetch(self.relay().url('poster', 'legacy'))
        path = next(self.root.glob('*.art'))
        for body, expected_calls in ((PNG, 1), (UNDECODABLE_PNG, 2)):
            head = json.dumps(['image/png', '"v1"', self.now + 60, 60, len(body)]).encode() + b'\n'
            path.write_bytes(head + body)
            url = self.relay(cache=ArtworkCache(self.root, clock=lambda: self.now)).url('poster', 'legacy')
            self.assertEqual(self.fetch(url), PNG)
            self.assertEqual(len(self.h.calls), expected_calls)

    def test_shared_xdg_cache_across_independent_processes(self):
        import subprocess, sys

        # Both separate interpreter processes create their own Relay/capability/port.
        runner = (
            'import sys;from app.core import Client,Relay;from urllib.request import urlopen;'
            "r=Relay(Client(sys.argv[1],'viewer','fake'));"
            "data=urlopen(r.url('poster','persistent','tag'),timeout=4).read();"
            'print(len(data));r.close()'
        )
        env = dict(os.environ, XDG_CACHE_HOME=str(Path(self.temp.name) / 'xdg'))
        for _ in range(2):
            out = subprocess.check_output([sys.executable, '-c', runner, self.url], env=env, text=True, timeout=10)
            self.assertEqual(int(out), len(PNG))
        self.assertEqual(len(self.h.calls), 1)
        self.assertEqual(len(list((Path(env['XDG_CACHE_HOME']) / 'marquee-beelink' / 'art-v1').glob('*.art'))), 1)

    def test_jellyfin_tag_inheritance(self):
        a, b = rows(
            [
                dict(Id='1', Type='Movie', ImageTags={'Primary': 'abc'}, BackdropImageTags=['def']),
                dict(
                    Id='2',
                    Type='Episode',
                    SeriesId='3',
                    SeriesPrimaryImageTag='g',
                    ParentBackdropItemId='4',
                    ParentBackdropImageTags=['h'],
                ),
            ]
        )
        self.assertEqual((a['imgId'], a['posterVersion'], a['backdropVersion']), ('1', 'abc', 'def'))
        self.assertEqual((b['imgId'], b['posterVersion'], b['backdropId'], b['backdropVersion']), ('3', 'g', '4', 'h'))


def native_tabs():
    """Run separately with a Qt runtime: real QML delegates, keys and pixel readback.

    Using two colored PNGs, not just request counts, proves both network replies were
    decoded, displayed and associated with the right collection at the end of each switch.
    """
    import struct, zlib, sys, json
    from PySide6.QtCore import Qt, QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickWindow  # register concrete QQuickWindow wrapper for pixel readback
    from PySide6.QtTest import QTest
    from app.main import Backend
    from app.core import config_path, save_session

    def png(rgb):
        def chunk(name, data):
            return struct.pack('>I', len(data)) + name + data + struct.pack('>I', zlib.crc32(name + data) & 0xFFFFFFFF)

        line = b'\0' + bytes(rgb) * 16
        return (
            b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', 16, 16, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(line * 16))
            + chunk(b'IEND', b'')
        )

    colors = {'1': (17, 183, 59), '2': (26, 79, 194)}
    pics = {k: png(rgb) for k, rgb in colors.items()}

    class Fixtures(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == '/Items':
                v = {
                    'TotalRecordCount': 2,
                    'Items': [
                        dict(
                            Id=k,
                            Name='Fixture ' + k,
                            Type='Movie' if k == '1' else 'Series',
                            ImageTags={'Primary': 'abc'},
                        )
                        for k in colors
                    ],
                }
                ct = 'application/json'
            elif path == '/UserItems/Resume':
                v = {'Items': []}
                ct = 'application/json'
            elif '/Images/' in path:
                ident = path.split('/')[2]
                v = pics[ident]
                ct = 'image/png'
                if path.endswith('/Primary'):
                    self.server.hits.append(ident)
            else:
                self.send_error(404)
                return
            data = v if isinstance(v, bytes) else json.dumps(v).encode()
            self.send_response(200)
            self.send_header('Content-Type', ct)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with tempfile.TemporaryDirectory() as d:
        os.environ.update(
            QT_QPA_PLATFORM='offscreen',
            QT_QUICK_BACKEND='software',
            XDG_CONFIG_HOME=d + '/config',
            XDG_CACHE_HOME=d + '/cache',
        )
        app = QGuiApplication([])
        h = ThreadingHTTPServer(('127.0.0.1', 0), Fixtures)
        h.hits = []
        threading.Thread(target=h.serve_forever, daemon=True).start()
        b = None
        try:
            save_session(
                config_path(), dict(server='http://127.0.0.1:' + str(h.server_port), uid='fixture', token='test')
            )
            b = Backend()
            eng = QQmlApplicationEngine()
            eng.rootContext().setContextProperty('hub', b)
            eng.rootContext().setContextProperty('windowed', True)
            eng.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
            w = eng.rootObjects()[0]

            def wait(fn):
                end = time.monotonic() + 5
                while time.monotonic() < end:
                    app.processEvents()
                    if fn():
                        return
                    QTest.qWait(20)
                raise AssertionError((w.property('tab'), w.property('zone'), h.hits))

            def rendered(rgb):
                image = w.grabWindow()
                target = 0xFF000000 | (rgb[0] << 16) | (rgb[1] << 8) | rgb[2]
                # Sample the entire native view, not a Test/JS-supplied state variable.
                count = 0
                for y in range(image.height() // 4, image.height(), 9):
                    for x in range(0, image.width() // 2, 9):
                        if image.pixel(x, y) == target:
                            count += 1
                            if count > 25:
                                return True
                return False

            wait(lambda: not w.property('busy') and bool(w.property('shelves')))
            if w.property('zone') != 'header':
                QTest.keyClick(w, Qt.Key_Left)
            sequence = [(Qt.Key_Down, 1, '1')] + [(Qt.Key_Down, 2, '2'), (Qt.Key_Up, 1, '1')] * 10
            for k, tab, ident in sequence:
                QTest.keyClick(w, k)
                wait(lambda: w.property('tab') == tab and not w.property('busy') and rendered(colors[ident]))
            assert sorted(h.hits) == ['1', '2'], h.hits
            print(
                'Native QML: 21 Films/Series tab transitions with verified poster pixels; only 2 upstream poster requests:',
                h.hits,
            )
        finally:
            if b:
                if 'eng' in locals():
                    import shiboken6

                    shiboken6.delete(eng)  # destroy QML bindings before Python releases its backend
                b.close()
            h.shutdown()
            h.server_close()


if __name__ == '__main__' and os.environ.get('MARQUEE_ART_UI') == '1':
    native_tabs()
