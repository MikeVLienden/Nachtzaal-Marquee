"""Marquee QML → transport contract → fake engine → Marquee UI; no GPU or live media."""

import json
import os
from pathlib import Path
import sys
import subprocess
from contextlib import contextmanager
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QEvent, QObject, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest

from app.film_os_player import FilmOSPlayer, relay_url
from app.main import Backend

assert relay_url('http://127.0.0.1:8898/local/part/id')
for bad in (
    'http://localhost:8898/id',
    'https://example.test/a',
    'file:///tmp/x',
    'http://127.0.0.1:8898/id?X-Plex-Token=x',
    'http://x@127.0.0.1:8898/id',
):
    assert not relay_url(bad)


@contextmanager
def fixture_process(path):
    proc = subprocess.Popen(
        [sys.executable, str(Path(__file__).with_name('film_os_socket_fixture.py')), path],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        until = time.monotonic() + 3
        while not Path(path).exists():
            if proc.poll() is not None or time.monotonic() >= until:
                raise RuntimeError('Unix-socket fixture did not start')
            time.sleep(0.01)
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=3)
        proc.stdout.close()


from contextlib import ExitStack

with ExitStack() as stack:
    work = stack.enter_context(tempfile.TemporaryDirectory())
    loc = Path(work)
    for name in ('config', 'cache', 'runtime'):
        (loc / name).mkdir(mode=0o700)
    os.environ.update(
        XDG_CONFIG_HOME=str(loc / 'config'),
        XDG_CACHE_HOME=str(loc / 'cache'),
        XDG_RUNTIME_DIR=str(loc / 'runtime'),
        QT_QPA_PLATFORM='offscreen',
        QT_QUICK_BACKEND='software',
    )
    app = QGuiApplication([])
    backend = Backend(allow_display=False)
    path = str(loc / 'play.sock')
    fixture = stack.enter_context(fixture_process(path))
    player = FilmOSPlayer(path, app)
    qml = QQmlApplicationEngine()
    for name, value in (('hub', backend), ('windowed', True), ('filmOSPlayer', player), ('airPlayReceiver', None)):
        qml.rootContext().setContextProperty(name, value)
    qml.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
    assert qml.rootObjects()
    window = qml.rootObjects()[0]
    assert window.property('externalPlayback')

    def wait(check, why, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            app.processEvents()
            if check():
                return
            QTest.qWait(8)
        raise AssertionError(why)

    url = 'http://127.0.0.1:8898/local/part/id'
    backend.playReady.emit(url, 'Synthetic film', 0)
    wait(lambda: window.property('started'), 'UI did not start external playback')
    wait(lambda: player.playbackState == 1 and player.duration == 120000, 'Open/play not accepted')
    player.pause()
    wait(lambda: player.playbackState == 2, 'Pause not delivered')
    player.setPosition(42000)
    wait(lambda: player.position == 42000, 'Seek not delivered')
    player.activeAudioTrack = 1
    wait(lambda: player.activeAudioTrack == 1, 'Audio track not delivered')
    # Back via the real window's key handler must close just this engine session.
    # The first Back is allowed to dismiss the visible transport controls.
    for _ in range(3):
        if not window.property('playback'):
            break
        QTest.keyClick(window, Qt.Key_Escape)
        app.processEvents()
    wait(lambda: not window.property('playback'), 'Back did not restore Marquee')
    import select

    assert select.select([fixture.stdout], [], [], 3)[0] and fixture.stdout.readline().strip() == 'STOP'
    assert player.source.isEmpty()
    # Test the disconnect route: never restart the embedded renderer silently.
    backend.playReady.emit(url, 'Second clip', 0)
    wait(lambda: window.property('started') and player.playbackState == 1, 'Second playback did not start')
    fixture.kill()
    fixture.wait(timeout=3)
    wait(lambda: not window.property('playback'), 'Recovery from player exit failed')
    assert window.property('externalPlayback')
    backend.close()
    player.shutdown()
    qml.deleteLater()
    app.sendPostedEvents(qml, QEvent.Type.DeferredDelete)
    print(
        'PASS Marquee GUI: real Unix socket and separate process: open/play, pause, seek, track change, Esc/stop and disconnect recovery'
    )
