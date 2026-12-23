"""Black shutdown frame, real QML input and mocked broker; never power off the host."""

import os
from pathlib import Path
import tempfile
import time
from unittest.mock import patch

from PySide6.QtCore import QEvent, QObject, QPointF, QProcess, QUrl, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeyEvent
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shiboken6 import delete


class FakeProcess(QObject):
    finished = Signal(int, object)
    errorOccurred = Signal(object)
    calls = []
    outcome = 'success'

    def setProcessEnvironment(self, env):
        assert sorted(env.keys()) == ['LANG', 'PATH']

    def start(self, program, args):
        assert program == '/usr/bin/python3' and args[0] == '-I'
        assert args[1].endswith('/power-request.py')
        self.calls.append(args[-1])
        if self.outcome == 'success':
            self.finished.emit(0, QProcess.ExitStatus.NormalExit)
        elif self.outcome == 'denied':
            self.finished.emit(3, QProcess.ExitStatus.NormalExit)
        elif self.outcome == 'uncertain':
            self.finished.emit(5, QProcess.ExitStatus.NormalExit)
        elif self.outcome == 'failed-start':
            self.errorOccurred.emit(QProcess.ProcessError.FailedToStart)


def main():
    with tempfile.TemporaryDirectory() as work:
        for name in ('CONFIG', 'CACHE', 'DATA', 'STATE'):
            os.environ[f'XDG_{name}_HOME'] = work
        os.environ.update(QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software')
        from app.main import Backend
        from app.power import FilmOSPower, BROKER_CLIENT

        app = QGuiApplication([])
        real_isfile = os.path.isfile

        def fake_isfile(path):
            return str(path) == BROKER_CLIENT or real_isfile(path)

        with (
            patch(
                'app.main.FilmOSPower',
                lambda parent: FilmOSPower(
                    parent, get_command=lambda: '/usr/bin/systemctl', process_factory=FakeProcess
                ),
            ),
            patch('app.power.os.path.isfile', side_effect=fake_isfile),
        ):
            for scenario in (
                'success',
                'denied',
                'uncertain',
                'failed-start',
                'timeout',
                'refused',
                'preview',
                'no-result',
            ):
                FakeProcess.calls.clear()
                FakeProcess.outcome = (
                    scenario if scenario in ('success', 'denied', 'uncertain', 'failed-start') else 'hang'
                )
                backend = Backend(allow_display=False)
                backend.setInterfaceLanguage('en')
                engine = QQmlApplicationEngine()
                for name, value in dict(hub=backend, filmOSPlayer=None, windowed=True).items():
                    engine.rootContext().setContextProperty(name, value)
                engine.setUiLanguage('en')
                warnings = []
                engine.warnings.connect(lambda lines: warnings.extend(x.toString() for x in lines))
                engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
                assert engine.rootObjects(), warnings
                window = engine.rootObjects()[0]
                window.resize(1280, 800)  # black must also cover the letterbox outside the canvas
                dialog = window.findChild(QQuickItem, 'powerDialog')
                black = window.findChild(QQuickItem, 'powerBlackScreen')
                watchdog = window.findChild(QObject, 'powerScreenWatchdog')
                accepted_watchdog = window.findChild(QObject, 'acceptedPowerWatchdog')
                assert watchdog.property('interval') == 10000 and accepted_watchdog.property('interval') == 30000
                assert dialog is not None and black is not None and watchdog is not None
                attempts = []

                def key(code):
                    QTest.keyClick(window, code)
                    app.processEvents()

                def wait(predicate, why):
                    deadline = time.monotonic() + 3
                    while time.monotonic() < deadline:
                        if predicate():
                            return
                        QTest.qWait(20)
                    raise AssertionError(
                        (
                            scenario,
                            why,
                            window.property('pendingPowerAction'),
                            window.property('message'),
                            FakeProcess.calls,
                            warnings,
                        )
                    )

                def walk(item):
                    yield item
                    for child in item.childItems():
                        yield from walk(child)

                def click(item):
                    point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
                    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point.toPoint())
                    app.processEvents()

                def open_power():
                    power = next(
                        x
                        for x in walk(window.contentItem())
                        if x.objectName() == f'railDestination{window.property("powerIndex")}'
                    )
                    click(power)
                    assert dialog.isVisible() and dialog.property('choice') == 0

                def confirm(action, mouse=False):
                    open_power()
                    if mouse:
                        label = 'Shutdown' if action == 'poweroff' else 'Restart'
                        button = next(
                            x
                            for x in walk(dialog)
                            if x.isVisible()
                            and x.property('text') == label
                            and x.metaObject().indexOfProperty('enabled') >= 0
                        )
                        # Select the actual Chip, not its inner Text.
                        while button.parentItem() and not hasattr(button, 'clicked'):
                            button = button.parentItem()
                        click(button)
                    else:
                        for _ in range(2 if action == 'poweroff' else 1):
                            key(Qt.Key_Right)
                        key(Qt.Key_Return)
                    assert black.isVisible() and not dialog.isVisible()
                    assert window.property('pendingPowerAction') == action
                    assert not FakeProcess.calls and not attempts

                def preview_request(action):
                    attempts.append(action)
                    backend.imagePower.message.emit('Preview: no operating-system power action was performed.')

                try:
                    QTest.qWait(100)
                    # Merely moving the rail focus and cancelling never blanks or dispatches.
                    for _ in range(window.property('powerIndex')):
                        key(Qt.Key_Down)
                    assert not black.isVisible() and not dialog.isVisible()
                    key(Qt.Key_Return)
                    assert dialog.isVisible()
                    repeat = QKeyEvent(QEvent.Type.KeyPress, Qt.Key_Return, Qt.NoModifier, '', True, 1)
                    QGuiApplication.sendEvent(window, repeat)
                    assert dialog.isVisible() and not black.isVisible()
                    key(Qt.Key_Return)
                    assert not dialog.isVisible() and not black.isVisible()
                    open_power()
                    key(Qt.Key_Escape)
                    assert not dialog.isVisible() and not black.isVisible()
                    assert not FakeProcess.calls

                    if scenario == 'refused':
                        backend.mediaScreenActive = True
                    elif scenario == 'preview':
                        backend.imagePower.request = preview_request
                    elif scenario == 'no-result':
                        backend.imagePower.request = attempts.append

                    # A short test-only watchdog verifies the UI cannot stay black forever.
                    # Production waits 10 seconds for a response and grants
                    # accepted shutdowns 30 seconds to complete. Keep the two
                    # watchdog durations distinct in this shortened test.
                    if scenario == 'success':
                        watchdog.setProperty('interval', 200)
                        accepted_watchdog.setProperty('interval', 800)
                    elif scenario == 'no-result':
                        watchdog.setProperty('interval', 800)
                    action = 'poweroff' if scenario in ('success', 'preview') else 'reboot'
                    confirm(action, mouse=scenario == 'preview')
                    if scenario == 'success':
                        dispatch = window.findChild(QObject, 'powerDispatchTimer')
                        assert dispatch.property('interval') == 300
                        # A frame-swapped notification queued before the black
                        # screen is displayed must not shorten the dispatch.
                        window.frameSwapped.emit()
                        QTest.qWait(120)
                        assert dispatch.property('interval') == 300
                        assert black.isVisible() and not FakeProcess.calls

                    # Before the delayed request, the whole window renders black.
                    screenshot = window.grabWindow()
                    assert not screenshot.isNull()
                    for x, y in (
                        (1, 1),
                        (screenshot.width() // 2, screenshot.height() // 2),
                        (screenshot.width() - 2, screenshot.height() - 2),
                    ):
                        assert screenshot.pixelColor(x, y) == QColor('black')
                    # While black, no other menu or media actions can be reached.
                    key(Qt.Key_Return)
                    key(Qt.Key_Right)
                    key(Qt.Key_Home)
                    backend.searchRequested.emit('ignored')
                    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPointF(20, 200).toPoint())
                    app.processEvents()
                    assert not dialog.isVisible()
                    if scenario == 'timeout':
                        wait(lambda: bool(FakeProcess.calls), 'broker request sent')
                        backend.imagePower._timeout()
                        assert not black.isVisible()
                        assert backend.imagePower.last_result == 'uncertain'
                        backend.imagePower._pending.finished.emit(0, QProcess.ExitStatus.NormalExit)
                    elif scenario in ('denied', 'uncertain', 'failed-start', 'refused', 'preview'):
                        wait(lambda: not black.isVisible(), 'rejection/simulation restores interface')
                    elif scenario == 'success':
                        wait(lambda: window.property('powerWasAccepted'), 'broker accepted')
                        assert black.isVisible() and FakeProcess.calls == [action]
                        assert not watchdog.property('running') and accepted_watchdog.property('running')
                        QTest.qWait(250)
                        assert black.isVisible()  # response watchdog would already have expired
                        wait(
                            lambda: (
                                not black.isVisible() and 'Nachtzaal is still running' in window.property('message')
                            ),
                            'accepted UI fallback and notice',
                        )
                    else:
                        wait(
                            lambda: not black.isVisible() and 'No confirmation' in window.property('message'),
                            'missing result UI fallback and notice',
                        )

                    expected = [] if scenario in ('preview', 'refused', 'no-result') else [action]
                    assert FakeProcess.calls == expected, (scenario, FakeProcess.calls)
                    assert attempts == ([action] if scenario in ('preview', 'no-result') else [])
                    assert (
                        not window.property('pendingPowerAction') and window.activeFocusItem().objectName() == 'canvas'
                    )
                    assert window.property('nav') == window.property('powerIndex')
                    if scenario in ('success', 'timeout', 'uncertain'):
                        # The broker will not retry an accepted/uncertain action.
                        open_power()
                        key(Qt.Key_Right)
                        key(Qt.Key_Return)
                        assert black.isVisible()
                        wait(lambda: not black.isVisible(), 'duplicate request refusal restores interface')
                        assert FakeProcess.calls == expected
                    assert not warnings, warnings
                finally:
                    window.close()
                    delete(engine)
                    backend.close()
    print(
        'PASS: whole-window black before confirmed shutdown/restart, D-pad/mouse/cancel/repeat, broker acceptance/refusal/errors/timeout, Preview recovery and bounded UI watchdog.'
    )


if __name__ == '__main__':
    main()
