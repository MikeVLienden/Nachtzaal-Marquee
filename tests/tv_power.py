"""Remote, pointer and explicit standalone Film-OS shutdown. No path in this test calls the real power service."""

import os, sys, tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
tmp = tempfile.TemporaryDirectory()
os.environ.update(
    QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=tmp.name, XDG_CACHE_HOME=tmp.name
)
from PySide6.QtCore import QEvent, QObject, QPointF, QProcess, QUrl, Signal, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from app.main import Backend
from app import power
from app.power import FilmOSPower

calls = []


class FakeProcess(QObject):
    finished = Signal(int, object)
    errorOccurred = Signal(object)
    outcome = 'success'

    def setProcessEnvironment(self, env):
        assert sorted(env.keys()) == ['LANG', 'PATH']

    def start(self, program, args):
        calls.append((program, tuple(args)))
        if self.outcome == 'success':
            self.finished.emit(0, QProcess.ExitStatus.NormalExit)
        if self.outcome == 'failure':
            self.finished.emit(1, QProcess.ExitStatus.NormalExit)


app = QGuiApplication([])
# The real command is never invoked; both the platform and process are injected.
with patch(
    'app.main.FilmOSPower',
    lambda parent: FilmOSPower(parent, get_command=lambda: '/usr/bin/systemctl', process_factory=FakeProcess),
):
    hub = Backend()
engine = QQmlApplicationEngine()
warnings = []
engine.warnings.connect(lambda lines: warnings.extend(x.toString() for x in lines))
engine.rootContext().setContextProperty('hub', hub)
engine.rootContext().setContextProperty('windowed', True)
engine.load(QUrl.fromLocalFile(str(ROOT / 'app/qml/Main.qml')))
w = engine.rootObjects()[0]
k = Qt.Key
ok = k.Key_Return
dialog = w.findChild(QQuickItem, 'powerDialog')


def key(which):
    QTest.keyClick(w, which)
    app.processEvents()


def long_ok():
    e = QKeyEvent(QEvent.KeyPress, ok, Qt.NoModifier, '', True, 1)
    QGuiApplication.sendEvent(w, e)
    app.processEvents()


def power_header():
    assert w.property('nav') == 6 and w.property('zone') == 'header'
    assert w.activeFocusItem() and w.activeFocusItem().objectName() == 'canvas'


def walk(item):
    yield item
    for ch in item.childItems():
        yield from walk(ch)


try:
    QTest.qWait(80)
    for _ in range(6):
        key(k.Key_Down)
    power_header()
    assert w.property('tab') == 5 and not dialog.isVisible()
    key(k.Key_Down)
    key(k.Key_Right)
    power_header()
    assert not calls
    key(ok)
    assert dialog.isVisible() and dialog.property('choice') == 0
    long_ok()
    assert dialog.isVisible() and not calls
    key(ok)
    power_header()
    assert not dialog.isVisible() and not calls
    key(ok)
    key(k.Key_Right)
    key(k.Key_Back)
    power_header()
    assert not calls
    # Power icon fits the same screen at all sizes and mouse opens the very same modal.
    for width, height in ((720, 405), (1280, 720), (3840, 2160)):
        w.resize(width, height)
        QTest.qWait(20)
        action = next(c for c in walk(w.contentItem()) if c.property('modelData') == 'Aan-uit')
        assert action.mapToScene(QPointF(action.width(), action.height())).x() <= width - 5
        center = action.mapToScene(QPointF(action.width() / 2, action.height() / 2)).toPoint()
        QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, center)
        app.processEvents()
        assert dialog.isVisible() and dialog.property('choice') == 0
        key(k.Key_Back)
    key(ok)
    key(k.Key_Right)
    long_ok()
    assert dialog.isVisible() and not calls
    key(ok)
    power_header()
    assert not dialog.isVisible()
    assert calls == [('/usr/bin/systemctl', ('--no-ask-password', 'poweroff'))], calls
    key(ok)
    key(k.Key_Right)
    key(ok)
    assert len(calls) == 1

    # Simulate the WSL window. Navigation never selects the disabled action.
    dialog.setProperty('allowConfirm', False)
    key(ok)
    assert dialog.isVisible() and dialog.property('choice') == 0
    key(k.Key_Right)
    assert dialog.property('choice') == 0
    long_ok()
    assert dialog.isVisible()
    key(ok)
    assert not dialog.isVisible() and len(calls) == 1

    # Read-only checks of eligibility. None of these can start a process.
    with patch.object(power.sys, 'platform', 'win32'):
        assert power.image_power_command() is None
    with (
        patch.object(power.sys, 'platform', 'linux'),
        patch.dict(os.environ, {'WSL_DISTRO_NAME': 'Ubuntu'}, clear=True),
    ):
        assert power.image_power_command() is None

    def read(name):
        return {'/proc/sys/kernel/osrelease': '6.8-film', '/proc/1/comm': 'systemd'}[str(name)]

    with (
        patch.object(power.sys, 'platform', 'linux'),
        patch.dict(os.environ, {}, clear=True),
        patch.object(Path, 'exists', return_value=False),
        patch.object(Path, 'read_text', read),
        patch.object(power.os.path, 'isfile', return_value=True),
        patch.object(power.os, 'access', return_value=True),
    ):
        with patch.object(power, '_trusted_marker', return_value=False):
            assert power.image_power_command() is None
        with patch.object(power, '_trusted_marker', return_value=True):
            assert power.image_power_command() == '/usr/bin/systemctl'

    for outcome in ('blocked', 'failure', 'timeout'):
        start = len(calls)
        FakeProcess.outcome = outcome
        endpoint = FilmOSPower(
            get_command=lambda: None if outcome == 'blocked' else '/usr/bin/systemctl', process_factory=FakeProcess
        )
        messages = []
        endpoint.message.connect(messages.append)
        endpoint.request()
        if outcome == 'timeout':
            endpoint._timeout()
            endpoint._pending.finished.emit(0, QProcess.ExitStatus.NormalExit)
            endpoint.request()
            assert 'Geen bevestiging' in messages[0]
        assert len(calls) == start + (outcome != 'blocked') and messages, (outcome, messages, calls)
    assert not [
        m for m in warnings if any(x in m for x in ('TypeError', 'ReferenceError', 'Unable to assign', 'Binding loop'))
    ], warnings
    print(
        'PASS: pointer/remote, 720 to 4K, default cancel, Back, repeat safety, single mock systemctl request; WSL/Windows blocked, no fallback on failure.'
    )
finally:
    w.close()
    engine.deleteLater()
    app.sendPostedEvents(engine, QEvent.DeferredDelete)
    hub.close()
    tmp.cleanup()
