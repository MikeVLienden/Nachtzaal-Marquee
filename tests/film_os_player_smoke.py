"""Marquee QML → transport contract → fake engine → Marquee UI; no GPU or live media."""

import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QEvent, QObject, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest

from app.film_os_player import FilmOSPlayer, native_dolby_vision_available, relay_url
from app.main import Backend
from app import main as backend_code

assert relay_url('http://127.0.0.1:8898/local/part/id')
for bad in (
    'http://localhost:8898/id',
    'https://example.test/a',
    'file:///tmp/x',
    'http://127.0.0.1:8898/id?X-Plex-Token=x',
    'http://x@127.0.0.1:8898/id',
):
    assert not relay_url(bad)


class InMemoryWire(QObject):
    connected = Signal()
    readyRead = Signal()
    errorOccurred = Signal(int)
    disconnected = Signal()

    def __init__(self):
        super().__init__()
        self._state = QLocalSocket.LocalSocketState.UnconnectedState
        self.out = []
        self.inbound = bytearray()
        self.opens = 0

    def state(self):
        return self._state

    def setReadBufferSize(self, _):
        pass

    def connectToServer(self, _):
        self._state = QLocalSocket.LocalSocketState.ConnectedState
        self.opens += 1
        self.connected.emit()

    def readAll(self):
        data = bytes(self.inbound)
        self.inbound.clear()
        return data

    def _emit(self, session, **state):
        data = json.dumps({'version': 1, 'session': session, 'event': 'state', **state}).encode() + b'\n'
        for chunk in (data[:6], data[6:]):
            self.inbound.extend(chunk)
            self.readyRead.emit()

    def write(self, raw):
        cmd = json.loads(raw)
        self.out.append(cmd)
        s = cmd['session']
        args = {}
        if cmd['op'] == 'open':
            QTimer.singleShot(0, lambda: self._emit(s - 1, status='ready', duration_ms=999, position_ms=999))
            args.update(
                status='ready',
                state='stopped',
                duration_ms=120000,
                position_ms=0,
                seekable=True,
                audio_tracks=['Main', 'Commentary'],
                subtitle_tracks=['English'],
                audio=0,
                subtitle=-1,
            )
        elif cmd['op'] in ('pause', 'play'):
            args['state'] = {'pause': 'paused', 'play': 'playing'}[cmd['op']]
        elif cmd['op'] == 'seek':
            args['position_ms'] = cmd['position_ms']
        elif cmd['op'] == 'audio':
            args['audio'] = cmd['track']
        if args:
            QTimer.singleShot(0, lambda: self._emit(s, **args))

    def flush(self):
        pass

    def disconnectFromServer(self):
        if self._state == QLocalSocket.LocalSocketState.ConnectedState:
            self._state = QLocalSocket.LocalSocketState.UnconnectedState
            self.disconnected.emit()

    def abort(self):
        self.disconnectFromServer()


with tempfile.TemporaryDirectory() as work:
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
    # This fixture asserts Dutch status text regardless of the host locale.
    backend.setInterfaceLanguage('nl')
    assert backend.interfaceLanguage == 'nl'
    path = str(loc / 'play.sock')
    wire = InMemoryWire()
    player = FilmOSPlayer(path, app, transport=wire)
    qml = QQmlApplicationEngine()
    qml.setUiLanguage(backend.interfaceLanguage)
    for name, value in (('hub', backend), ('windowed', True), ('filmOSPlayer', player), ('airPlayReceiver', None)):
        qml.rootContext().setContextProperty(name, value)
    qml.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
    assert qml.rootObjects()
    window = qml.rootObjects()[0]
    assert window.property('externalPlayback')
    assert not backend.native_dolby_vision
    with patch('app.film_os_player.Path.is_file', return_value=True):
        with patch('app.film_os_player._hades_presentation', return_value=True):
            assert native_dolby_vision_available(True, player)
            assert not native_dolby_vision_available(False, player)
            assert not native_dolby_vision_available(True, None)
        with patch('app.film_os_player._hades_presentation', return_value=False):
            assert not native_dolby_vision_available(True, player)
    with patch('app.film_os_player.Path.is_file', return_value=False):
        assert not native_dolby_vision_available(True, player)
    received = wire.out

    def wait(check, why, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            app.processEvents()
            if check():
                return
            QTest.qWait(8)
        raise AssertionError(why)

    url = 'http://127.0.0.1:8898/local/part/id'
    # Both languages must allow Hades to complete a cold start past 16 s.
    # Inspect the armed timer rather than waiting 50 seconds in the suite.
    for language in ('nl', 'en'):
        backend.setInterfaceLanguage(language)
        qml.setUiLanguage(language)
        for hades, expected_ms in ((True, 50_000), (False, 16_000)):
            probe_wire = InMemoryWire()
            probe = FilmOSPlayer(path, app, transport=probe_wire)
            with patch('app.film_os_player._hades_presentation', return_value=hades):
                probe.source = QUrl(url)
            assert probe._deadline.isActive() and probe._deadline.interval() == expected_ms
            probe_wire._emit(probe._generation - 1, status='ready')
            assert probe._deadline.isActive(), 'A stale ready event cleared the timer'
            wait(lambda: not probe._deadline.isActive(), 'Ready did not clear the startup timer')
            probe.source = QUrl()
    backend.setInterfaceLanguage('nl')
    qml.setUiLanguage('nl')
    backend.playReady.emit(url, 'Synthetic film', 0)
    wait(lambda: window.property('started'), f'UI did not start external playback: {received}')
    assert [c['op'] for c in received][:2] == ['open', 'play']
    assert received[0]['url'] == url and player.duration == 120000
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
    wait(lambda: any(c['op'] == 'stop' for c in received), 'Stop not delivered')
    assert player.source.isEmpty()
    # Test the disconnect route: never restart the embedded renderer silently.
    backend.playReady.emit(url, 'Second clip', 0)
    wait(lambda: window.property('started') and wire.opens == 2, 'Second playback did not start')
    wire.abort()
    wait(lambda: not window.property('playback'), 'Recovery from player exit failed')
    assert window.property('externalPlayback')
    # Resolve a Jellyfin browse row to Plex, then use Plex for both lookups.
    # This exercises the same external adapter used for Hades, with a fake transport.
    j_row = dict(id='j_first', type='Episode', title='First', copies=['j_first', 'p_first'])
    p_row = dict(id='p_first', type='Episode', title='First')
    p_prev = dict(id='p_previous', type='Episode', title='Previous')
    p_next = dict(id='p_second', type='Episode', title='Second')
    j_prev = dict(id='j_previous', type='Episode', title='Previous', copies=['j_previous', 'p_previous'])
    j_next = dict(id='j_second', type='Episode', title='Second', copies=['j_second', 'p_second'])
    merged_season = [j_prev, j_row, j_next]
    j_cat = SimpleNamespace(kind='jellyfin', c=object(), snap={})
    p_cat = SimpleNamespace(kind='plex', c=SimpleNamespace(json=lambda *_, **__: None), snap={})
    relay = SimpleNamespace(asset=lambda *_: url, close=lambda: None)
    backend.catalogs = {'jellyfin': j_cat, 'plex': p_cat}
    backend.relays = {'jellyfin': relay, 'plex': relay}
    choice = SimpleNamespace(
        provider='plex',
        id='first',
        streams=[],
        route='part',
        item=SimpleNamespace(type='episode', duration=120000),
        version_id='version',
        video=SimpleNamespace(label=lambda _, **kwargs: 'fixture'),
    )

    backend.native_dolby_vision = True

    resume_offset = 0

    def resolve_in_provider(_catalogs, source, item, *args, **kwargs):
        assert kwargs['native_dolby_vision'] is True
        if (source, item) == ('jellyfin', 'first'):
            return choice, 'First', resume_offset
        assert source == 'plex' and item in ('previous', 'second'), (source, item)
        return SimpleNamespace(**(vars(choice) | {'id': item})), item.title(), 0

    def next_in_provider(catalog, item):
        return p_next if (catalog, item) == (p_cat, 'first') else {}

    def shelf_in_provider(catalog, item):
        return [p_prev, p_row, p_next] if catalog is p_cat and item in ('previous', 'first') else []

    def variant(name):
        value = window.property(name)
        return value.toVariant() if hasattr(value, 'toVariant') else value

    with (
        patch.object(backend_code, 'resolve_quality', side_effect=resolve_in_provider),
        patch.object(backend_code, 'prefers_planar_sdr', return_value=False),
        patch.object(backend_code, 'intro_segments', return_value=[]),
        patch.object(backend_code, 'next_episode', side_effect=next_in_provider),
        patch.object(backend_code, 'season_episodes', side_effect=shelf_in_provider),
        patch.object(backend, 'decorate', side_effect=lambda rows: rows),
    ):

        def browse_first():
            window.setProperty('trail', [])
            window.setProperty('mode', 'grid')
            window.setProperty('zone', 'content')
            window.setProperty('group', 'children')
            window.setProperty('listing', merged_season)
            window.setProperty('pos', 1)
            window.openItem(j_row)
            window.beginPlay(j_row, False)

        def assert_browse_target(index, row):
            frame = variant('trail')[-1]
            assert frame['pos'] == index
            assert frame['hero']['id'] == row['id']
            assert variant('detail')['id'] == row['id']
            assert variant('playingRow')['id'] == row['id']

        browse_first()
        wait(lambda: window.property('started'), 'Resolved episode did not play')
        assert variant('playingRow')['id'] == 'j_first'
        assert window.property('resolvedPlaybackId') == 'p_first'
        wait(lambda: variant('nextEpisode').get('id') == 'p_second', 'Next used the browse provider')
        window.loadEpisodeShelf()
        wait(lambda: len(variant('episodeShelf')) == 3, 'Picker used the browse provider')
        current_session = next(cmd['session'] for cmd in reversed(received) if cmd['op'] == 'open')
        wire._emit(current_session, status='ended', state='stopped')
        wait(lambda: not window.property('playback'), 'External end did not return to Marquee')
        assert variant('nextEpisode')['id'] == 'p_second'
        window.skipEpisode(1)  # The end-of-episode confirmation plays Next after stopPlay().
        wait(
            lambda: window.property('started') and window.property('resolvedPlaybackId') == 'p_second',
            'Next from the end-of-episode confirmation did not play',
        )
        assert_browse_target(2, j_next)
        window.stopPlay()
        window.pop()
        assert window.property('pos') == 2

        browse_first()
        wait(lambda: window.property('started'), 'Episode did not restart from Jellyfin row')
        assert not variant('episodeShelf')  # The shortcut must also work before opening the picker.
        QTest.keyClick(window, Qt.Key_F12)
        wait(
            lambda: window.property('started') and window.property('resolvedPlaybackId') == 'p_previous',
            'Previous did not play the preceding Plex episode',
        )
        assert_browse_target(0, j_prev)
        QTest.keyClick(window, Qt.Key_F12)
        wait(
            lambda: 'Geen vorige aflevering' in window.property('message'),
            'Previous on the first episode should leave playback unchanged',
        )
        assert window.property('started') and window.property('resolvedPlaybackId') == 'p_previous'
        window.stopPlay()
        window.pop()
        assert window.property('pos') == 0

        # Home Continue Watching opens details now. Verify the same fake Hades
        # transport receives the saved position only after choosing Resume,
        # and a cross-provider next episode keeps Back routed to the original
        # Home card rather than treating Home as a season list.
        for known_copy in (False, True):
            home_episode = dict(j_row, progress=0.2)
            window.setProperty('trail', [])
            window.setProperty('mode', 'home')
            window.setProperty('zone', 'content')
            window.setProperty('group', '')
            window.setProperty('listing', [])
            window.setProperty('shelf', 0)
            window.setProperty('col', 1)
            shelves = [dict(key='resume', title='Verder kijken', items=[j_prev, home_episode])]
            if known_copy:
                shelves.append(dict(key='recent', title='Recent', items=[j_next]))
            window.setProperty('shelves', shelves)
            QTest.keyClick(window, Qt.Key_Return)
            assert window.property('mode') == 'detail' and not window.property('playerLoading')
            assert variant('detail')['id'] == 'j_first' and variant('detail')['progress'] == 0.2
            resume_offset = 24000
            QTest.keyClick(window, Qt.Key_Return)
            wait(
                lambda: window.property('started') and player.position == 24000,
                'Home details did not resume saved position',
            )
            wait(lambda: variant('nextEpisode').get('id') == 'p_second', 'Home Next used the browse provider')
            window.skipEpisode(1)
            wait(
                lambda: window.property('started') and window.property('resolvedPlaybackId') == 'p_second',
                'Home episode Next did not start',
            )
            expected = j_next if known_copy else p_next
            assert variant('detail')['id'] == expected['id']
            assert variant('playingRow')['id'] == expected['id']
            assert variant('detail').get('copies', []) == expected.get('copies', [])
            assert window.property('resolvedPlaybackId') == 'p_second'
            window.stopPlay()
            assert window.property('mode') == 'detail' and variant('detail')['id'] == expected['id']
            QTest.keyClick(window, Qt.Key_Escape)
            assert window.property('mode') == 'home' and window.property('shelf') == 0 and window.property('col') == 1
            assert variant('shelves')[0]['items'][1]['id'] == 'j_first'
    backend.close()
    player.shutdown()
    qml.deleteLater()
    app.sendPostedEvents(qml, QEvent.Type.DeferredDelete)
    print(
        'PASS Marquee GUI: local open/play, stale-event rejection, pause, seek, track change, Esc/stop, disconnect recovery and resolved-provider episode navigation'
    )
