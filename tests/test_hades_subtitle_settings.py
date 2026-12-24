"""Exercise subtitle settings and the native open message without playing media."""

import json
from contextlib import ExitStack
from unittest.mock import patch
import os
from pathlib import Path
import tempfile

from PySide6.QtCore import QObject, QUrl, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shiboken6 import delete


class RecordingWire(QObject):
    connected = Signal()
    readyRead = Signal()
    errorOccurred = Signal(int)
    disconnected = Signal()

    def __init__(self):
        super().__init__()
        self._state = QLocalSocket.LocalSocketState.UnconnectedState
        self.sent = []

    def state(self):
        return self._state

    def setReadBufferSize(self, _):
        pass

    def connectToServer(self, _):
        self._state = QLocalSocket.LocalSocketState.ConnectedState
        self.connected.emit()

    def write(self, data):
        self.sent.append(json.loads(data))

    def flush(self):
        pass

    def disconnectFromServer(self):
        self._state = QLocalSocket.LocalSocketState.UnconnectedState
        self.disconnected.emit()

    def abort(self):
        self.disconnectFromServer()


def test_hades_subtitle_settings():
    with tempfile.TemporaryDirectory() as work, ExitStack() as stack:
        for name in ('CONFIG', 'CACHE', 'DATA', 'STATE'):
            os.environ[f'XDG_{name}_HOME'] = work
        os.environ['NACHTZAAL_HIDE_MARQUEE_PLAYER'] = '1'
        from app.main import Backend, install_native_settings, native_settings_available
        from app.film_os_player import FilmOSPlayer
        from app.core import load_session

        stack.enter_context(patch('app.film_os_player._hades_presentation', return_value=True))
        marker = Path(work) / 'fixture-native-ui-v1'
        assert not native_settings_available(marker)
        marker.touch()
        assert native_settings_available(marker)
        app = QGuiApplication([])
        backend = Backend(allow_display=False)
        wire = RecordingWire()
        player = FilmOSPlayer(str(Path(work) / 'fixture.sock'), transport=wire)
        assert player.hadesPresentation
        engine = QQmlApplicationEngine()
        for name, value in dict(hub=backend, windowed=True, filmOSPlayer=player).items():
            engine.rootContext().setContextProperty(name, value)
        with patch('app.main.native_settings_available', return_value=True):
            settings = install_native_settings(engine.rootContext(), app)
        assert all(obj is not None for obj in settings)
        engine.setUiLanguage('en')
        warnings = []
        engine.warnings.connect(lambda lines: warnings.extend(x.toString() for x in lines))
        engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
        assert engine.rootObjects(), warnings
        window = engine.rootObjects()[0]
        window.resize(3840, 2160)

        def key(code):
            QTest.keyClick(window, code)
            QTest.qWait(45)

        def named(name):
            return window.findChild(QQuickItem, name)

        def choose_subtitles(lang):
            backend.setInterfaceLanguage(lang)
            engine.setUiLanguage(lang)
            window.activateTab(3)
            window.enterContent()
            QTest.qWait(75)
            sections = window.property('settingSections').toVariant()
            page = next(i for i, item in enumerate(sections) if item.get('key') == 'subtitles')
            assert sections[page]['title'] == ('Subtitles' if lang == 'en' else 'Ondertitels')
            for _ in range(len(sections)):
                key(Qt.Key_Up)
            for _ in range(page):
                key(Qt.Key_Down)
            assert window.property('settingsSection') == page
            key(Qt.Key_Right)

        def verify_handoff(policy):
            # A local dummy URL goes only to RecordingWire. No socket exists.
            backend.playReady.emit('http://127.0.0.1:8898/local/part/id', 'Fixture', 0)
            QTest.qWait(80)
            opens = [cmd for cmd in wire.sent if cmd['op'] == 'open']
            assert opens[-1].get('subtitle_policy', 'manual') == policy, opens
            if policy == 'manual':
                assert 'subtitle_policy' not in opens[-1]
            else:
                assert not named('tvPlayer').property('explicitSubtitle')
                assert not any(cmd['op'] == 'subtitle' and cmd['session'] == opens[-1]['session'] for cmd in wire.sent)
            window.stopPlay()
            QTest.qWait(70)
            assert player.source.isEmpty()

        try:
            assert not backend.hadesSubtitlesEnabled
            assert backend.hadesSubtitleLanguage == 'english'
            assert backend.hadesSubtitlePolicy == 'manual'
            verify_handoff('manual')
            choose_subtitles('en')
            key(Qt.Key_Return)
            toggle = named('hadesSubtitleEnableSheet')
            assert toggle.isVisible()
            assert toggle.property('options').toVariant() == ['Off', 'On']
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert backend.hadesSubtitlesEnabled

            key(Qt.Key_Down)
            key(Qt.Key_Return)
            lang = named('hadesSubtitleLanguageSheet')
            assert lang.isVisible()
            assert lang.property('options').toVariant() == ['English', 'English SDH', 'Dutch']
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert backend.hadesSubtitleLanguage == 'english_sdh'
            backend.requestedSubtitle = {'kind': 'internal', 'ix': 0, 'stream': 1}
            verify_handoff('english_sdh')

            choose_subtitles('nl')
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert lang.property('options').toVariant() == ['Engels', 'Engels SDH', 'Nederlands']
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert backend.hadesSubtitleLanguage == 'dutch'
            verify_handoff('dutch')

            choose_subtitles('nl')
            key(Qt.Key_Return)
            key(Qt.Key_Up)
            key(Qt.Key_Return)
            assert not backend.hadesSubtitlesEnabled
            assert backend.hadesSubtitleLanguage == 'dutch'
            verify_handoff('off')
            stored = load_session(backend.cfg.parent / 'preferences.json')
            assert stored['hadesSubtitlesEnabled'] is False
            assert stored['hadesSubtitleLanguage'] == 'dutch'
            # Old OS: even a restored automatic preference must not hide the
            # old manual control or send a policy unsupported by its bridge.
            before = window.property('settingSections').toVariant()
            assert {'subtitles', 'wifi', 'dateTime'} <= {s.get('key') for s in before}
            with patch('app.main.native_settings_available', return_value=False):
                assert install_native_settings(engine.rootContext(), app) == (None, None, None)
            QTest.qWait(75)
            sections = window.property('settingSections').toVariant()
            assert 'subtitles' not in [s.get('key') for s in sections]
            assert 'wifi' not in [s.get('key') for s in sections]
            assert 'dateTime' not in [s.get('key') for s in sections]
            assert not window.property('hadesSubtitleSettings')
            assert not window.property('hadesSubtitleAutomatic')
            assert backend.hadesSubtitlePolicy == 'off'
            verify_handoff('manual')
            assert not [s for s in warnings if any(t in s for t in ('TypeError', 'ReferenceError', 'Binding loop'))], (
                warnings
            )
        finally:
            window.close()
            delete(engine)
            player.shutdown()
            backend.close()
    print('PASS: NL/EN subtitle settings, persistent choice, and native startup policy on dummy wire.')


if __name__ == '__main__':
    test_hades_subtitle_settings()
