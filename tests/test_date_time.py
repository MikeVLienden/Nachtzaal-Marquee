"""Timezone broker validation and synthetic real remote-navigation settings UI."""

import json
import os
from pathlib import Path
import socket
import tempfile
import threading
from contextlib import contextmanager
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QPointF, QUrl, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shiboken6 import delete


ZONES = ['UTC', 'Europe/Amsterdam', 'Europe/London', 'America/New_York']


def reply(zone, sync=True):
    return {
        'ok': True,
        'timezone': zone,
        'currentTime': '2026-12-23T21:00:00+01:00' if zone == 'Europe/Amsterdam' else '2026-12-23T20:00:00+00:00',
        'synchronized': sync,
        'zones': ZONES,
    }


@contextmanager
def server(path, value):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(path))
        listener.listen(1)
        listener.settimeout(2)
        requests = []

        def exchange():
            with listener.accept()[0] as peer:
                peer.settimeout(2)
                with peer.makefile('rb') as wire:
                    requests.append(json.loads(wire.readline()))
                peer.sendall((value if isinstance(value, bytes) else json.dumps(value).encode()) + b'\n')

        worker = threading.Thread(target=exchange)
        worker.start()
        yield requests
        worker.join(timeout=3)
        assert not worker.is_alive()


def test_date_time():
    with (
        tempfile.TemporaryDirectory() as work,
        patch.dict(os.environ, {f'XDG_{name}_HOME': work for name in ('CONFIG', 'CACHE', 'DATA', 'STATE')}),
    ):
        from app.main import Backend
        from app.date_time import DateTime, BrokerClient, parse_status

        path = Path(work) / 'fake.sock'
        with server(path, reply('UTC')) as requests:
            assert (
                parse_status(BrokerClient(str(path)).request({'op': 'status'}))['currentTime']
                == '2026-12-23 20:00 (UTC+00:00)'
            )
        assert requests == [{'op': 'status'}]
        set_path = Path(work) / 'fake-set.sock'
        change = {'op': 'setTimezone', 'timezone': 'Europe/Amsterdam'}
        with server(set_path, reply('Europe/Amsterdam')) as requests:
            assert parse_status(BrokerClient(str(set_path)).request(change))['timezone'] == 'Europe/Amsterdam'
        assert requests == [change]
        for invalid in (
            {'ok': True},
            dict(reply('UTC'), currentTime='2026-12-23T00:00:00'),
            dict(reply('UTC'), zones=['../../invalid']),
            dict(reply('UTC'), synchronized='true'),
            dict(reply('UTC'), timezone='/etc/passwd'),
        ):
            try:
                parse_status(invalid)
            except ValueError:
                pass
            else:
                raise AssertionError('unsafe/malformed broker reply accepted')

        class Fake:
            zone = 'UTC'
            sync = True
            refuse = False

            def __init__(self):
                self.calls = []
                self.status_wait = None

            def request(self, payload):
                self.calls.append(payload)
                if self.status_wait is not None and payload['op'] == 'status':
                    assert self.status_wait.wait(timeout=3)
                if self.refuse:
                    return {'ok': False, 'error': 'failed'}
                if payload['op'] == 'setTimezone':
                    self.zone = payload['timezone']
                return reply(self.zone, self.sync)

        fake = Fake()
        app = QGuiApplication([])
        backend = Backend(allow_display=False)
        clock = DateTime(fake)
        engine = QQmlApplicationEngine()
        for name, value in dict(hub=backend, windowed=True, filmOSPlayer=None, dateTimeBackend=clock).items():
            engine.rootContext().setContextProperty(name, value)
        engine.setUiLanguage('en')
        warnings = []
        engine.warnings.connect(lambda lines: warnings.extend(x.toString() for x in lines))
        engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
        assert engine.rootObjects(), warnings
        window = engine.rootObjects()[0]
        window.resize(3840, 2160)

        def wait(predicate, message):
            for _ in range(100):
                if predicate():
                    return
                QTest.qWait(20)
            raise AssertionError(message)

        def key(code):
            QTest.keyClick(window, code)
            QTest.qWait(40)

        def repeated_ok():
            event = QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier, '', True, 2)
            QCoreApplication.sendEvent(window, event)
            QTest.qWait(40)

        def item_named(item, name):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                found = item_named(child, name)
                if found is not None:
                    return found
            return None

        def click(item):
            pos = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
            QTest.qWait(40)

        def section(lang):
            backend.setInterfaceLanguage(lang)
            engine.setUiLanguage(lang)
            window.activateTab(3)
            window.enterContent()
            QTest.qWait(60)
            sections = window.property('settingSections').toVariant()
            page = next(i for i, item in enumerate(sections) if item.get('key') == 'dateTime')
            assert sections[page]['title'] == ('Date & Time' if lang == 'en' else 'Datum & Tijd')
            for _ in sections:
                key(Qt.Key_Up)
            for _ in range(page):
                key(Qt.Key_Down)
            assert window.property('settingsSection') == page, window.property('settingsSection')
            wait(lambda: bool(clock.zones) and not clock.busy, 'timezone status failed')
            key(Qt.Key_Right)

        def get_page():
            return window.property('settingSections').toVariant()[window.property('settingsSection')]

        try:
            section('en')
            assert get_page()['rows'][0][2] == '2026-12-23 20:00 (UTC+00:00)'
            assert get_page()['rows'][2][2] == 'Time synchronized'
            dialog = window.findChild(QQuickItem, 'timeStatusDialog')
            # Both read-only clock rows now visibly open the status dialog.
            before = len(fake.calls)
            key(Qt.Key_Return)
            assert dialog.isVisible()
            assert 'Automatic time synchronization via NTP remains enabled.' in dialog.property('explanation')
            assert dialog.property('confirmLabel') == 'Refresh'
            repeated_ok()
            assert dialog.isVisible(), 'held OK dismissed status dialog'
            wait(lambda: len(fake.calls) == before + 1 and not clock.busy, 'opening status did not refresh')
            key(Qt.Key_Escape)
            assert not dialog.isVisible()
            key(Qt.Key_Down)
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert dialog.isVisible()
            wait(lambda: not clock.busy, 'status did not finish loading')
            assert 'Status: Time synchronized' in dialog.property('explanation')
            fake.sync = False
            fake.status_wait = threading.Event()
            key(Qt.Key_Right)
            key(Qt.Key_Return)
            assert dialog.isVisible() and 'Status: Working...' in dialog.property('explanation')
            before = len(fake.calls)
            repeated_ok()
            key(Qt.Key_Return)
            assert dialog.isVisible() and clock.busy
            assert len(fake.calls) == before
            fake.status_wait.set()
            wait(lambda: 'Status: Waiting for time sync' in dialog.property('explanation'), 'status did not update')
            fake.status_wait = None
            repeated_ok()
            assert len(fake.calls) == before and not clock.busy, 'held OK refreshed a second time'
            key(Qt.Key_Left)
            key(Qt.Key_Return)
            assert not dialog.isVisible()
            assert window.property('pos') == 2
            key(Qt.Key_Up)
            key(Qt.Key_Return)
            sheet = window.findChild(QQuickItem, 'timeZoneSheet')
            assert sheet.isVisible()
            assert sheet.property('heading') == 'Choose a Region'
            regions = sheet.property('options').toVariant()
            # Reach Europe using actual navigation.
            want = regions.index('Europe')
            for _ in range(len(regions)):
                cursor = sheet.property('cursor')
                if cursor == want:
                    break
                key(Qt.Key_Down if cursor < want else Qt.Key_Up)
            assert sheet.property('cursor') == want
            key(Qt.Key_Return)
            assert sheet.isVisible(), warnings
            assert sheet.property('heading') == 'Choose a Time Zone'
            assert sheet.property('options').toVariant() == ['Europe/Amsterdam', 'Europe/London']
            # Reproduce an in-flight status when remote confirms the choice:
            # the confirmed timezone must be queued, never silently dropped.
            fake.status_wait = threading.Event()
            clock.refresh()
            assert clock.busy
            key(Qt.Key_Return)
            assert not sheet.isVisible()
            assert clock.busy
            clock.setTimezone('Europe/London')
            assert clock.error == 'failed'
            fake.status_wait.set()
            wait(lambda: clock.timezone == 'Europe/Amsterdam' and not clock.busy, 'timezone update failed')
            fake.status_wait = None
            assert {'op': 'setTimezone', 'timezone': 'Europe/London'} not in fake.calls
            assert get_page()['rows'][0][2] == '2026-12-23 21:00 (UTC+01:00)'
            assert {'op': 'setTimezone', 'timezone': 'Europe/Amsterdam'} in fake.calls
            assert not sheet.isVisible()

            fake.sync = False
            section('nl')
            clock.refresh()
            wait(lambda: clock.synchronization == 'unsynced' and not clock.busy, 'clock synchronization state missing')
            assert get_page()['rows'][2][2] == 'Nog niet gesynchroniseerd'
            row = item_named(window.contentItem(), 'settingsAction-43')
            assert row is not None
            click(row)
            assert dialog.isVisible()
            wait(lambda: not clock.busy, 'mouse open did not finish')
            assert dialog.property('dialogTitle') == 'Automatische Tijdsynchronisatie'
            assert 'Status: Nog niet gesynchroniseerd' in dialog.property('explanation')
            assert dialog.property('confirmLabel') == 'Vernieuwen'
            fake.sync = None
            click(dialog.findChild(QQuickItem, 'dialogConfirm'))
            wait(lambda: 'Status: Status onbekend' in dialog.property('explanation'), 'mouse refresh failed')
            assert dialog.isVisible()
            click(dialog.findChild(QQuickItem, 'dialogCancel'))
            assert not dialog.isVisible()
            assert window.property('pos') == 2
            key(Qt.Key_Up)
            fake.sync = None
            clock.refresh()
            wait(
                lambda: clock.synchronization == 'unknown' and not clock.busy,
                'clock synchronization unknown state missing',
            )
            assert get_page()['rows'][2][2] == 'Status onbekend'
            key(Qt.Key_Return)
            assert sheet.isVisible() and sheet.property('heading') == 'Kies een regio'
            key(Qt.Key_Escape)
            assert not sheet.isVisible()
            assert clock.timezone == 'Europe/Amsterdam'
            # A different selected section does not retain an open timezone dialog.
            window.remoteHome()
            QTest.qWait(40)
            assert not sheet.isVisible()
            assert window.property('tab') == 0
            section('nl')

            fake.refuse = True
            clock.setTimezone('Europe/London')
            wait(lambda: clock.error == 'failed' and not clock.busy, 'clock refusal ignored')
            assert clock.timezone == 'Europe/Amsterdam'
            assert 'niet opgeslagen' in get_page()['rows'][0][2]
            calls = len(fake.calls)
            clock.setTimezone('../../etc/passwd')
            assert len(fake.calls) == calls and clock.error == 'invalid'

            # A genuinely malformed, deeply nested wire response raises
            # RecursionError in the JSON decoder, but must clear the busy flag.
            malformed_path = Path(work) / 'nested.sock'
            clock.client = BrokerClient(str(malformed_path))
            with server(malformed_path, b'[' * 5000 + b'0' + b']' * 5000):
                clock.refresh()
                wait(lambda: clock.error == 'failed' and not clock.busy, 'nested JSON stuck busy')
            fake.refuse = False
            clock.client = fake
            clock.refresh()
            wait(lambda: not clock.error and not clock.busy, 'refresh failed to recover')
        finally:
            window.close()
            delete(engine)
            app.processEvents()
        print(
            'PASS: timezone broker, safe malformed data, native bilingual settings, real remote zone selection, UTC offset, sync, refusal and cancellation.'
        )


if __name__ == '__main__':
    test_date_time()
