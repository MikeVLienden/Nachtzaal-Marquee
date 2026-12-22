"""Synthetic keyboard consumer remote events against the stock and Film-OS players."""

import os, re, sys, tempfile, threading, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import av
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QTimer, QUrl, Qt, Slot
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from PySide6.QtMultimedia import QMediaPlayer
from app.main import Backend
from app.remote_keys import RemoteKeys


def fixture(path):
    with av.open(str(path), 'w') as container:
        stream = container.add_stream('mpeg4', rate=20)
        stream.codec_context.width, stream.codec_context.height, stream.codec_context.pix_fmt = 96, 64, 'yuv420p'
        for i in range(160):
            frame = av.VideoFrame(96, 64, 'yuv420p')
            for j, plane in enumerate(frame.planes):
                plane.update(bytes([30 + i % 160 if not j else 128]) * plane.buffer_size)
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)


def serve_media(data):
    class Source(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def serve(self, head=False):
            if self.path != '/test.mkv':
                self.send_error(404)
                return
            rng = re.fullmatch(r'bytes=(\d+)-(\d*)', self.headers.get('Range', ''))
            start = int(rng[1]) if rng else 0
            end = min(len(data) - 1, int(rng[2])) if rng and rng[2] else len(data) - 1
            if start > end:
                self.send_error(416)
                return
            self.send_response(206 if rng else 200)
            self.send_header('Content-Type', 'video/x-matroska')
            self.send_header('Accept-Ranges', 'bytes')
            if rng:
                self.send_header('Content-Range', f'bytes {start}-{end}/{len(data)}')
            self.send_header('Content-Length', str(end - start + 1))
            self.end_headers()
            if not head:
                try:
                    self.wfile.write(data[start : end + 1])
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def do_GET(self):
            self.serve()

        def do_HEAD(self):
            self.serve(True)

    return ThreadingHTTPServer(('127.0.0.1', 0), Source)


with tempfile.TemporaryDirectory() as work:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen',
        QT_QUICK_BACKEND='software',
        XDG_CONFIG_HOME=work,
        XDG_CACHE_HOME=work,
        XDG_RUNTIME_DIR=work,
        PULSE_SERVER='unix:/nonexistent-test-pulse',
    )
    movie = dict(id='p_301', type='Movie', title='Remote fixture', sub='2026 · 8 s', copies=['p_301'])
    fixtures = [dict(key='films', title='Films', items=[movie])]
    f = Path(work) / 'test.mkv'
    fixture(f)
    origin = serve_media(f.read_bytes())
    thread = threading.Thread(target=origin.serve_forever, daemon=True)
    thread.start()

    class Demo(Backend):
        @Slot()
        def home(self):
            QTimer.singleShot(0, lambda: self.homeLoaded.emit(fixtures))

        @Slot(str, 'QVariantList')
        def preparePlayWithCopies(self, ident, copies):
            assert (ident, list(copies)) == ('p_301', ['p_301'])
            if not self.defer:
                QTimer.singleShot(
                    0,
                    lambda: self.playReady.emit(f'http://127.0.0.1:{origin.server_port}/test.mkv', 'Remote fixture', 0),
                )

    app = QGuiApplication([])
    backend = Demo(allow_display=False)
    backend.defer = False
    backend.catalogs = {'fixture': None}
    external = None
    engine = QQmlApplicationEngine()
    if '--film-os-sdr' in sys.argv:
        from app.film_os_sdr import SDRPlayer

        external = SDRPlayer(app, capture_only=True)
        external.installFrameProvider(engine)
    for k, v in [('hub', backend), ('windowed', True), ('filmOSPlayer', external), ('airPlayReceiver', None)]:
        engine.rootContext().setContextProperty(k, v)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
    window = engine.rootObjects()[0]
    router = RemoteKeys(window)
    K = Qt.Key
    M = Qt.KeyboardModifier

    def key(k, mod=M.NoModifier):
        QTest.keyClick(window, k, mod)
        QTest.qWait(20)

    def until(f, message):
        deadline = time.monotonic() + 7
        while not f() and time.monotonic() < deadline:
            QTest.qWait(20)
        assert f(), message

    try:
        until(lambda: not window.property('busy'), 'Home fixture')
        key(K.Key_Right)
        key(K.Key_Return)
        assert window.property('mode') == 'detail'
        key(K.Key_Left, M.AltModifier)
        assert window.property('mode') == 'home'
        key(K.Key_Return)
        assert window.property('mode') == 'detail'
        key(K.Key_Back)
        assert window.property('mode') == 'home'
        key(K.Key_Return)
        assert window.property('mode') == 'detail'
        QTest.mouseClick(window, Qt.MouseButton.BackButton, M.NoModifier, QPoint(640, 360))
        assert window.property('mode') == 'home'
        key(K.Key_Return)
        assert window.property('mode') == 'detail'
        backend.defer = True
        key(K.Key_MediaPlay)
        assert window.property('playerLoading')
        key(K.Key_MediaStop)
        assert not window.property('playerLoading') and window.property('mode') == 'detail'
        backend.defer = False
        key(K.Key_MediaPlay)
        until(
            lambda: window.property('started') and window.property('nativeVideoPlaying'),
            'Media Play opens and plays selected title',
        )
        hud = window.findChild(QObject, 'tvPlayer')
        hud.openSheet('subtitle')
        assert hud.property('sheet') == 'subtitle'
        key(K.Key_Back)
        assert not hud.property('sheet') and window.property('playback')
        key(K.Key_MediaPause)
        until(lambda: not window.property('nativeVideoPlaying'), 'Pause')
        key(K.Key_MediaTogglePlayPause)
        until(lambda: window.property('nativeVideoPlaying'), 'Play/Pause')
        QCoreApplication.sendEvent(
            window, QKeyEvent(QEvent.Type.KeyPress, int(K.Key_MediaTogglePlayPause), M.NoModifier, '', True)
        )
        assert window.property('nativeVideoPlaying'), 'Held button should not toggle twice'
        key(K.Key_MediaStop)
        until(lambda: not window.property('playback'), 'Stop')
        assert window.property('mode') == 'detail'
        key(K.Key_MediaTogglePlayPause)
        until(lambda: window.property('started'), 'play again')
        key(K.Key_Back)
        assert window.property('playback'), 'First Back hides playback controls'
        key(K.Key_Back)
        until(lambda: not window.property('playback'), 'Second Back returns to film details')
        assert window.property('mode') == 'detail'
        print(
            'PASS: Back and Alt-Left; media Play, Pause, Toggle, Stop, held button and return to detail',
            'Film-OS SDR' if external else 'Qt player',
        )
    finally:
        if external:
            external.shutdown()
        backend.catalogs.clear()
        backend.close()
        engine.deleteLater()
        app.sendPostedEvents(engine, QEvent.Type.DeferredDelete)
        origin.shutdown()
        origin.server_close()
        thread.join(2)
