"""Regression: real frames + PCM through Marquee QML, using a local test fixture."""

import os, re, sys, tempfile, threading, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
media = Path(sys.argv[1]).read_bytes()
ranges = []


class Origin(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        value = re.fullmatch(r'bytes=(\d+)-(\d+)', self.headers.get('Range', ''))
        if self.path != '/fixture' or not value:
            self.send_error(404)
            return
        first, last = map(int, value.groups())
        last = min(last, len(media) - 1)
        if first > last:
            self.send_error(416)
            return
        ranges.append((first, last))
        self.send_response(206)
        self.send_header('Content-Range', f'bytes {first}-{last}/{len(media)}')
        self.send_header('Content-Length', str(last - first + 1))
        self.end_headers()
        self.wfile.write(media[first : last + 1])


with tempfile.TemporaryDirectory() as work, ThreadingHTTPServer(('127.0.0.1', 0), Origin) as origin:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen',
        QT_QUICK_BACKEND='software',
        XDG_CONFIG_HOME=work,
        XDG_CACHE_HOME=work,
        XDG_RUNTIME_DIR=work,
        PULSE_SERVER='unix:/nonexistent-test-pulse',
    )
    from PySide6.QtCore import QEvent, Qt, QUrl, Slot
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtTest import QTest
    from app.main import Backend
    from app.film_os_sdr import SDRPlayer

    class TestBackend(Backend):
        @Slot(result='QVariantMap')
        def playbackSubtitleChoice(self):
            return {'kind': 'off', 'ix': -1}

    app = QGuiApplication([])
    backend = TestBackend(allow_display=False)
    player = SDRPlayer(app, capture_only=True)
    engine = QQmlApplicationEngine()
    player.installFrameProvider(engine)
    for k, v in [('hub', backend), ('windowed', True), ('filmOSPlayer', player), ('airPlayReceiver', None)]:
        engine.rootContext().setContextProperty(k, v)
    engine.load(QUrl.fromLocalFile(str(root / 'app/qml/Main.qml')))
    w = engine.rootObjects()[0]
    assert w.property('externalPlayback')
    worker = threading.Thread(target=origin.serve_forever, daemon=True)
    worker.start()
    frames = []
    audio = []
    errors = []

    def received(token, op, body):
        if op == 'video' and len(frames) < 30:
            stamp, image = body
            frames.append((stamp, image.pixelColor(image.width() // 2, image.height() // 2).name(), image.size()))
        if op == 'audio' and len(audio) < 1000:
            audio.append(body)
        if op == 'error':
            errors.append(body)

    player.event.connect(received)

    def wait(pred, why, seconds=8):
        stop = time.monotonic() + seconds
        while not pred() and time.monotonic() < stop and not errors:
            QTest.qWait(15)
            app.processEvents()
        assert pred() and not errors, (why, errors, player.position, player.duration)

    try:
        backend.playReady.emit(f'http://127.0.0.1:{origin.server_port}/fixture', 'SDR fixture', 0)
        wait(lambda: len(frames) >= 8 and len(audio) >= 4 and w.property('started'), 'decode and present')
        assert ranges and frames[0][2].width() > 0 and 7900 <= player.duration <= 8150
        tv = w.findChild(QQuickItem, 'tvPlayer')

        def options():
            value = tv.property('subtitleOptions')
            return value.toVariant() if hasattr(value, 'toVariant') else value

        wait(lambda: len(options()) == 2, 'subtitle menu shows embedded track')
        assert options()[0]['kind'] == 'off' and options()[1]['kind'] == 'internal'
        tv.openSheet('subtitle')
        QTest.qWait(120)
        assert tv.property('sheet') == 'subtitle'
        QTest.keyClick(w, Qt.Key_Down)
        QTest.keyClick(w, Qt.Key_Return)
        wait(lambda: 'Film-OS SDR test subtitles' in player.subtitleText, 'show menu-selected text subtitle')
        assert 'Film-OS SDR test subtitles' in w.findChild(QQuickItem, 'externalCaption').property('text')
        surface = w.findChild(QQuickItem, 'sdrImageSurface')
        assert surface.isVisible() and surface.implicitWidth() > 0
        shown = w.grabWindow()
        pixels = [
            shown.pixelColor(int(shown.width() * x), int(shown.height() * y)).name()
            for x in (0.23, 0.35, 0.47, 0.59, 0.71)
            for y in (0.25, 0.35, 0.45, 0.55)
        ]
        print('Visible frame colors:', pixels, flush=True)
        assert len(set(pixels)) >= 4, 'decoded frame never reached the visible viewport'
        assert w.findChild(QQuickItem, 'tvPlayer').isVisible()
        assert any(any(byte for byte in pcm) for pcm in audio)
        assert len(player.track_labels('audio')) == 2
        player.activeSubtitleTrack = -1
        wait(lambda: player.subtitleText == '' and player.activeSubtitleTrack == -1, 'disable subtitles')
        player.pause()
        at = player.position
        QTest.qWait(240)
        assert player.position == at
        player.activeAudioTrack = 1
        player.setPosition(4000)
        player.play()
        wait(lambda: player.position > 4100 and player.activeAudioTrack == 1, 'seek, switch audio, advance')
        for _ in range(3):
            if not w.property('playback'):
                break
            QTest.keyClick(w, Qt.Key_Escape)
            QTest.qWait(40)
        wait(lambda: not w.property('playback') and player.source.isEmpty(), 'back to Marquee')
        print(
            "PASS: SDR picture visible through Marquee's software renderer, overlay, PCM, pause, seek, audio selection and Esc; no real media or speakers"
        )
    finally:
        player.shutdown()
        backend.close()
        engine.deleteLater()
        app.sendPostedEvents(engine, QEvent.Type.DeferredDelete)
        origin.shutdown()
        worker.join(timeout=3)
