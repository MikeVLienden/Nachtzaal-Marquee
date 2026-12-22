"""Use the production UI to pick Plex's 4K HDR fixture over Jellyfin's 1080p."""

import json
import os
import re
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PySide6.QtCore import QEvent, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest

from app.core import config_path, save_session
from app.main import Backend
from app.remote import Receiver


tmp = tempfile.TemporaryDirectory()
os.environ.update(
    QT_QPA_PLATFORM='offscreen',
    QT_QUICK_BACKEND='software',
    XDG_CONFIG_HOME=tmp.name,
    XDG_CACHE_HOME=tmp.name + '/cache',
)
Receiver.register = lambda self: None
sample = Path(tmp.name) / 'sample.mkv'
subprocess.run(
    [
        'ffmpeg',
        '-hide_banner',
        '-loglevel',
        'error',
        '-f',
        'lavfi',
        '-i',
        'color=c=coral:s=320x180:r=15',
        '-t',
        '5',
        '-threads',
        '2',
        '-c:v',
        'mpeg4',
        str(sample),
    ],
    check=True,
)
media = sample.read_bytes()
events = []
movie = {
    'Id': '1',
    'Type': 'Movie',
    'Name': 'Een film',
    'ProviderIds': {'Imdb': 'tt1234567'},
    'RunTimeTicks': 50_000_000,
}
plex = {
    'type': 'movie',
    'ratingKey': '7',
    'title': 'Een film',
    'Guid': [{'id': 'imdb://tt1234567'}],
    'duration': 5000,
    'Media': [
        {
            'width': 1920,
            'height': 1080,
            'videoCodec': 'hevc',
            'Part': [{'key': '/library/parts/7/hd.mkv', 'Stream': []}],
        },
        {
            'width': 3840,
            'height': 2160,
            'videoCodec': 'hevc',
            'bitrate': 40000,
            'Part': [
                {
                    'key': '/library/parts/7/uhd.mkv',
                    'Stream': [{'streamType': 1, 'codec': 'hevc', 'colorTrc': 'smpte2084', 'bitDepth': 10}],
                }
            ],
        },
    ],
}


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def response(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        req = urlsplit(self.path)
        q = parse_qs(req.query)
        events.append(('GET', req.path, q))
        if req.path == '/Items':
            return self.response({'Items': [movie], 'TotalRecordCount': 1})
        if req.path == '/Items/1':
            return self.response(movie)
        if req.path == '/UserItems/Resume':
            return self.response({'Items': []})
        if req.path == '/library/sections':
            return self.response({'MediaContainer': {'Directory': [{'key': '1', 'type': 'movie'}]}})
        if req.path in ('/library/sections/1/all', '/library/metadata/7'):
            return self.response({'MediaContainer': {'Metadata': [plex], 'totalSize': 1}})
        if req.path == '/library/onDeck':
            return self.response({'MediaContainer': {'Metadata': [], 'totalSize': 0}})
        if req.path == '/:/timeline':
            return self.response({})
        if req.path == '/library/parts/7/uhd.mkv':
            m = re.fullmatch(r'bytes=(\d+)-(\d*)', self.headers.get('Range', ''))
            start = int(m[1]) if m else 0
            end = min(len(media) - 1, int(m[2])) if m and m[2] else len(media) - 1
            if start > end:
                return self.send_error(416)
            self.send_response(206 if m else 200)
            self.send_header('Content-Type', 'video/x-matroska')
            self.send_header('Content-Length', str(end - start + 1))
            if m:
                self.send_header('Content-Range', f'bytes {start}-{end}/{len(media)}')
            self.end_headers()
            self.wfile.write(media[start : end + 1])
            return
        self.send_error(404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        path = urlsplit(self.path).path
        events.append(('POST', path, body))
        if path == '/Items/1/PlaybackInfo':
            return self.response(
                {
                    'PlaySessionId': 'session',
                    'MediaSources': [
                        {
                            'Id': '1',
                            'Protocol': 'File',
                            'MediaStreams': [
                                {
                                    'Type': 'Video',
                                    'Codec': 'hevc',
                                    'Width': 1920,
                                    'Height': 1080,
                                    'VideoRangeType': 'SDR',
                                    'BitRate': 10000000,
                                }
                            ],
                        }
                    ],
                }
            )
        self.send_error(404)


srv = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{srv.server_port}'
save_session(config_path(), {'server': base, 'uid': 'tester', 'token': 'dummy-jellyfin'})
save_session(config_path().parent / 'plex.json', {'server': base, 'token': 'dummy-plex'})
app = QGuiApplication([])
b = Backend()
engine = QQmlApplicationEngine()
engine.rootContext().setContextProperty('hub', b)
engine.rootContext().setContextProperty('windowed', True)
engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
w = engine.rootObjects()[0]
player = w.findChild(QMediaPlayer, 'mediaEngine')
frames = []
player.videoSink().videoFrameChanged.connect(lambda f: frames.append(f.size()) if f.isValid() else None)


def poll(fn):
    end = time.monotonic() + 8
    while time.monotonic() < end:
        app.processEvents()
        if fn():
            return
        QTest.qWait(20)
    assert fn(), (w.property('mode'), w.property('message'), w.property('playerLoading'), events[-10:])


def key(k):
    QTest.keyClick(w, k)
    app.processEvents()


try:
    poll(lambda: not w.property('busy') and bool(w.property('shelves')))
    key(Qt.Key_Right)
    key(Qt.Key_Return)
    poll(lambda: w.property('mode') == 'detail')
    key(Qt.Key_Return)
    poll(lambda: w.property('playback') and len(frames) >= 6)
    assert b.playbackQuality == 'Plex · 4K · HDR10 · 10-bit · 40,0 Mbit/s', b.playbackQuality
    from PySide6.QtCore import QObject

    label = w.findChild(QObject, 'playbackQualityLabel')
    assert label.property('visible') and label.property('text') == b.playbackQuality
    assert all(f.width() == 320 for f in frames)  # small synthetic fixture; server metadata drives ranking
    assert any(p == '/library/parts/7/uhd.mkv' for _, p, _ in events)
    assert not any(p in ('/library/parts/7/hd.mkv', '/Videos/1/stream') for _, p, _ in events)
    assert all(e.get('EnableTranscoding') is False for m, p, e in events if m == 'POST' and p.endswith('PlaybackInfo'))
    poll(
        lambda: any(
            p == '/:/timeline' and q.get('ratingKey') == ['7'] and q.get('state') == ['playing'] for _, p, q in events
        )
    )
    for _ in range(3):
        if not w.property('playback'):
            break
        key(Qt.Key_Escape)
    poll(
        lambda: any(
            p == '/:/timeline' and q.get('ratingKey') == ['7'] and q.get('state') == ['stopped'] for _, p, q in events
        )
    )
    assert not any(p.startswith('/Sessions/Playing') for _, p, _ in events)
    print('PASS echte Qt-speler: betere Plex-versie ondanks Jellyfin-voorkeur, bronlabel en alleen Plex-rapportage')
finally:
    player.stop()
    player.setSource(QUrl())
    w.close()
    engine.deleteLater()
    app.sendPostedEvents(engine, QEvent.DeferredDelete)
    b.close()
    srv.shutdown()
    srv.server_close()
    tmp.cleanup()
