"""Real Qt decoding and QML start/stop/seek; fake only KDE's mode helper."""

import os, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QObject, QEvent, QUrl, QTimer, Qt, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtMultimedia import QMediaPlayer, QAudioBufferOutput
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from app.main import Backend
from app.refresh_rate import rate


class Recorder:
    def __init__(self, outcome):
        self.stdin = self
        self.actions = []
        self.closed = False
        self.outcome = outcome
        self.acked = 0
        r, w = os.pipe()
        os.set_blocking(r, False)
        self.stdout = os.fdopen(r, 'rb')
        self.writer = os.fdopen(w, 'wb', buffering=0)

    def write(self, data):
        token, fps, deadline = data.decode().split()
        assert time.monotonic() < float(deadline)
        self.actions.append(rate(fps))

        def emit(s):
            if not self.closed:
                self.writer.write((token + ' ' + s + '\n').encode())
                if s in ('changed', 'same'):
                    self.acked = time.monotonic()

        if self.outcome == 'changed':
            emit('changing')
            QTimer.singleShot(90, lambda: emit('changed'))
        elif self.outcome == 'same':
            emit('same')
        elif self.outcome == 'stale':
            self.writer.write(b'99999 changed\n')

    def flush(self):
        pass

    def poll(self):
        return 0 if self.closed else None

    def close(self):
        if not self.closed:
            self.actions.append('restore')
            self.closed = True
            self.writer.close()


class Evidence(Backend):
    def __init__(self):
        super().__init__()
        self.events = []
        self.on_close = None

    def report(self, event, ms, paused):
        self.events.append((event, ms, paused, time.monotonic()))

    @Slot(bool)
    def mediaScreen(self, active):
        if not active and self.on_close:
            self.on_close()
        super().mediaScreen(active)


def wait(fn, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if fn():
            return
        QTest.qWait(15)
    raise AssertionError('timeout')


with tempfile.TemporaryDirectory() as temp:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=temp, XDG_CACHE_HOME=temp
    )
    clip = Path(temp) / 'fractional.mp4'
    subprocess.run(
        [
            'ffmpeg',
            '-loglevel',
            'error',
            '-f',
            'lavfi',
            '-i',
            'color=blue:s=160x90:r=24000/1001',
            '-f',
            'lavfi',
            '-i',
            'sine=frequency=550',
            '-t',
            '8',
            '-c:v',
            'mpeg4',
            '-threads',
            '1',
            '-c:a',
            'aac',
            str(clip),
        ],
        check=True,
    )
    app = QGuiApplication([])
    b = Evidence()
    engine = QQmlApplicationEngine()
    ctx = engine.rootContext()
    ctx.setContextProperty('hub', b)
    ctx.setContextProperty('windowed', True)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
    w = engine.rootObjects()[0]
    player = w.findChild(QMediaPlayer, 'mediaEngine')
    released = []
    b.on_close = lambda: released.append(
        (player.source().isEmpty(), player.playbackState() == QMediaPlayer.StoppedState)
    )
    audio = QAudioBufferOutput()
    player.setAudioBufferOutput(audio)
    pcm = []
    frames = []
    starts = []
    audio.audioBufferReceived.connect(lambda buf: pcm.append(buf.startTime()) if buf.isValid() else None)
    player.videoSink().videoFrameChanged.connect(lambda f: frames.append(f.startTime()) if f.isValid() else None)
    player.playbackStateChanged.connect(
        lambda st: starts.append(player.position()) if st == QMediaPlayer.PlayingState else None
    )
    url = QUrl.fromLocalFile(str(clip)).toString()
    # Do not access any real display or a real user's library.
    fake = None

    def start(outcome, ms=0):
        global fake
        b.events.clear()
        fake = Recorder(outcome)
        b.cadence.allowed = True

        def open_fake():
            b.cadence.proc = fake
            return True

        b.cadence._open = open_fake
        when = time.monotonic()
        b.playReady.emit(url, 'Testserie', ms)
        return when

    try:
        start('changed', 1200)
        wait(lambda: fake.acked and w.property('syncingDisplay'))
        assert fake.actions == [rate(23.976)]
        assert w.property('startupHold') and player.playbackState() == QMediaPlayer.StoppedState
        # Play/seek while preparing must not leak the opening seconds or a report.
        QTest.keyClick(w, Qt.Key_Enter)
        QTest.keyClick(w, Qt.Key_Right)
        QTest.qWait(700)
        assert not b.events and not pcm and not starts and player.position() == 0 and player.audioOutput().isMuted()
        wait(lambda: bool(b.events))
        event, pos, paused, when = b.events[0]
        assert event == '' and 1150 <= pos <= 1500 and when - fake.acked >= 2.95, (b.events, fake.acked)
        assert not w.property('startupHold') and not player.audioOutput().isMuted()
        wait(lambda: 1200 <= player.position() < 3500)
        wait(lambda: pcm and frames)
        assert starts[0] >= 1150 and pcm[0] >= 1100000 and frames[0] >= 1100000, (starts[:1], pcm[:1], frames[:1])
        player.pause()
        QTest.qWait(200)
        assert not fake.closed
        player.play()
        QTest.qWait(250)
        assert len(fake.actions) == 1
        w.stopPlay()
        wait(lambda: fake.closed)

        # Normal unchanged mode does not pay any guard once last sync has settled.
        start('same')
        wait(lambda: bool(b.events))
        assert b.events[0][3] - fake.acked < 0.55
        w.stopPlay()

        # Repeat title while a verified switch is still settling: only retain the
        # remaining interval; do not make a second switch or play immediately.
        start('changed')
        wait(lambda: fake.acked and b.cadence.phase == 'settle')
        before = fake.acked
        b.episodeTransition()
        w.stopPlay()
        b.events.clear()
        b.playReady.emit(url, 'Volgende aflevering', 0)
        wait(lambda: bool(b.events))
        assert 2.95 <= b.events[0][3] - before < 3.6
        assert fake.actions == [rate(23.976)]
        w.stopPlay()

        # An immediately preceding *actual restore* counts too, unlike a no-op.
        b.cadence.lastSync = time.monotonic() - 0.9
        when = start('same')
        wait(lambda: bool(b.events))
        assert 1.9 < b.events[0][3] - when < 2.8
        w.stopPlay()

        start('changed')
        wait(lambda: w.property('syncingDisplay'))
        QTest.keyClick(w, Qt.Key_Escape)
        QTest.qWait(170)
        assert not b.events and not w.property('playback') and fake.closed

        when = start('stale')
        wait(lambda: bool(b.events))
        assert 4.3 <= b.events[0][3] - when < 5.2 and fake.closed, (when, b.events)
        w.stopPlay()

        b.changePreference('matchRefresh')
        assert not b.matchRefresh
        when = start('same')
        wait(lambda: bool(b.events))
        assert not fake.actions and b.events[0][3] - when < 1.0
        w.stopPlay()
        fake.close()
        # With a known-flapping link, cancellation and repeated 23.976-fps
        # episodes must not open even a read/write helper or a post-restore timer.
        for cancel_early in (True, False, True):
            when = start('changed')
            if not cancel_early:
                wait(lambda: bool(b.events))
            w.stopPlay()
            QTest.qWait(120)
            assert not fake.actions and not b.cadence.probe.isActive()
            fake.close()
        assert len(released) >= 8 and all(state == (True, True) for state in released), released
        print('OK release only after stopping and clearing the real Qt decoder')
        print(
            'OK native preflight 23.976/PCM, zero clock and reports until confirmed + 3s, resume 1.2s, no-delay unchanged, cancel, stale reply bounded, opt-out'
        )
    finally:
        w.close()
        engine.deleteLater()
        app.sendPostedEvents(engine, QEvent.DeferredDelete)
        b.close()
