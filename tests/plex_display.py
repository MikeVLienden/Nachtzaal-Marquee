"""No-cache/no-validator versioned Plex covers, real native QML image pixels, HTTP and tab selection."""

import os, sys, threading, json, collections, tempfile, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from PySide6.QtGui import QGuiApplication, QImage, QColor
from PySide6.QtCore import QBuffer, QIODevice, QTimer, QUrl, Qt, QObject
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from app.core import save_session, config_path
from app.main import Backend


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        p = urlsplit(self.path).path
        ct = 'application/json'
        if p == '/library/sections':
            data = {'MediaContainer': {'Directory': [{'type': 'movie', 'key': '42'}]}}
        elif p == '/library/onDeck':
            data = {'MediaContainer': {'Metadata': []}}
        elif p == '/library/sections/42/all':
            data = {'MediaContainer': {'Metadata': records}}
        elif p.startswith('/library/metadata/'):
            i = int(p.split('/')[3])
            ct = 'image/png'
            data = red if i % 2 == 0 else blue
            self.server.hits[p] += 1
        else:
            self.send_error(404)
            return
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Content-Type', ct)
        if ct == 'image/png':
            self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        self.wfile.write(data)


def pic(color):
    q = QImage(470, 600, QImage.Format_RGB32)
    q.fill(QColor(color))
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    assert q.save(buf, 'PNG')
    return bytes(buf.data())


def drawn(window, colour):
    im = window.grabWindow()
    target = QColor(colour).rgb()
    for cy in range(im.height() // 4, im.height() - 50, 15):
        for cx in range(10, im.width() // 2, 13):
            if im.pixel(cx, cy) == target:
                return True
    return False


def run(root):
    h = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
    h.hits = collections.Counter()
    threading.Thread(target=h.serve_forever, daemon=True).start()
    c = config_path()
    c.parent.mkdir(parents=True, exist_ok=True)
    save_session(c.parent / 'plex.json', dict(server=f'http://127.0.0.1:{h.server_port}', token='test-plex'))
    b = Backend()
    eng = QQmlApplicationEngine()
    eng.rootContext().setContextProperty('hub', b)
    eng.rootContext().setContextProperty('windowed', True)
    eng.load(QUrl.fromLocalFile(str(root / 'app/qml/Main.qml')))
    w = eng.rootObjects()[0]
    model = w.findChild(QObject, 'retainedPlexPixmaps')
    assert model is not None, 'authenticated in-memory display cache missing'
    errors = []
    seq = [(1, Qt.Key_Down, '#11b73b'), (2, Qt.Key_Down, '#1a4fc2'), (1, Qt.Key_Up, '#11b73b')] + [
        (2, Qt.Key_Down, '#1a4fc2'),
        (1, Qt.Key_Up, '#11b73b'),
    ] * 8
    phase = -1
    stable = 0
    warm = None
    last = None
    deadline = time.monotonic() + 15

    def step():
        nonlocal phase, stable, warm, last, deadline
        try:
            if time.monotonic() > deadline:
                raise AssertionError(
                    (
                        'render deadline',
                        phase,
                        w.property('zone'),
                        len(b.catalogs['plex'].live_art),
                        len(h.hits),
                        model.property('count') if model else None,
                    )
                )
            if phase < 0:
                if not w.property('shelves') or w.property('busy') or not getattr(b.catalogs['plex'], 'live_art', True):
                    return
            elif w.property('busy') or w.property('tab') != seq[phase][0] or not drawn(w, seq[phase][2]):
                return
            # Give all visible delegates time to paint and enqueue no additional upstream GETs.
            cur = sum(h.hits.values())
            if last != cur:
                stable = 0
                last = cur
            stable += 1
            if stable < 5:
                return
            if phase == 2:
                warm = h.hits.copy()
            if phase == len(seq) - 1:
                assert warm is not None
                if model:
                    assert 2 <= model.property('count') <= 96, (model.property('count'), h.hits)
                print(
                    'Plex actual Films/Series switches:',
                    len(seq),
                    'upstream initial through first full round:',
                    sum(warm.values()),
                    'during next 16:',
                    sum(h.hits.values()) - sum(warm.values()),
                    'retained pixmaps:',
                    model.property('count') if model else 0,
                    flush=True,
                )
                if model:
                    assert warm == h.hits, (
                        'unexpected additional provider GET count',
                        sum(h.hits.values()) - sum(warm.values()),
                    )
                app.quit()
                return
            phase += 1
            stable = 0
            deadline = time.monotonic() + 15
            if w.property('zone') != 'header':
                QTest.keyClick(w, Qt.Key_Left)
            QTest.keyClick(w, seq[phase][1])
        except Exception as e:
            errors.append(e)
            app.quit()

    t = QTimer()
    t.timeout.connect(step)
    t.start(45)
    app.exec()
    t.stop()
    import shiboken6

    shiboken6.delete(eng)
    b.close()
    h.shutdown()
    h.server_close()
    if errors:
        raise errors[0]


with tempfile.TemporaryDirectory() as d:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen',
        QT_QUICK_BACKEND='software',
        XDG_CONFIG_HOME=d + '/config',
        XDG_CACHE_HOME=d + '/cache',
    )
    app = QGuiApplication([])
    red = pic('#11b73b')
    blue = pic('#1a4fc2')
    records = [
        dict(
            ratingKey=str(i),
            title=f'Fixture {i:03d}',
            addedAt=i,
            type='show' if i % 2 else 'movie',
            thumb=f'/library/metadata/{i}/thumb/1245678',
        )
        for i in range(10, 82)
    ]
    run(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
