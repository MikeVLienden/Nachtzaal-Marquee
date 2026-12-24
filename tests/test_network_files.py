"""Network file regression: no server required; real Qt backend and HTTP ranges."""

import contextlib
import io
import os
import socket
import threading
import tempfile
import threading
import time
import urllib.error
import urllib.request
from unittest.mock import patch
from pathlib import Path

from app.network_files import EP, NetworkCatalogue, FileRelay, movie_title, range_bounds
from app.smb_transport import smb_config
from app.episode_order import next_episode, season_episodes
from app.catalog import merge
from app import beta_log, profile_backup
from app.main import Backend
from PySide6.QtCore import QEvent, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

MEDIA = bytes(range(256)) * 4096
FILES = {
    ('A Movie (2024).mkv',): MEDIA,
    (
        'A Movie (2024).nfo',
    ): b'<movie><title>Fixture Film</title><year>2024</year><uniqueid type="imdb">tt1234567</uniqueid><ratings><rating name="imdb" max="10"><value>8.3</value></rating></ratings></movie>',
    ('Second.mp4',): MEDIA,
    ('Audio.ac3',): MEDIA,
    ('Example Show', 'Season 1', 'Example_Show_S01E01.mkv'): MEDIA,
    ('Example Show', 'Season 1', 'Example_Show_S01E02.mkv'): MEDIA,
}


class Handle(io.BytesIO):
    def __init__(self, value):
        super().__init__(value)
        self.size = len(value)


class Transport:
    def listdir(self, parts):
        entries = {}
        for path in FILES:
            if len(path) > len(parts) and path[: len(parts)] == parts:
                entries[path[len(parts)]] = len(path) > len(parts) + 1
        return list(entries.items())

    @contextlib.contextmanager
    def open(self, parts):
        with Handle(FILES[parts]) as handle:
            yield handle

    def close(self):
        pass


def fake_factory(kind, config):
    return Transport()


def cat(kind, folder):
    config = (
        dict(url='smb://server/share', user='fixture-account', password='fixture-password', protocol='smb3')
        if kind == 'smb'
        else dict(url='nfs://server/export', protocol='3')
    )
    return NetworkCatalogue(kind, config, folder, factory=fake_factory)


def until(test):
    deadline = time.monotonic() + 5
    while not test():
        QTest.qWait(20)
        assert deadline > time.monotonic(), 'Timed out awaiting Qt'


def checks(folder):
    for value in (
        'smb://user:pass@server/share',
        'smb://server/share/%2e%2e',
        'smb://server/share?q=x',
        'smb://server/share/%2F',
        'http://server/share',
    ):
        try:
            smb_config(value)
        except ValueError:
            pass
        else:
            raise AssertionError('unsafe address accepted')
    assert smb_config('//server/share')['protocol'] == 'auto'
    assert smb_config('smb://server/With space', protocol='smb2')['url'] == 'smb://server/With%20space'
    try:
        smb_config('smb://server/share', protocol='smb1')
    except ValueError:
        pass
    else:
        raise AssertionError('SMB1 enabled')
    assert movie_title('1917') == ('1917', 0)
    assert movie_title('1917 (2019)') == ('1917', 2019)
    assert movie_title('2001.A.Space.Odyssey.1968') == ('2001 A Space Odyssey', 1968)
    assert movie_title('Arrival.2016') == ('Arrival', 2016)
    assert EP.match('Example_Show_S01E02')
    assert EP.match('Café_S01E02')
    assert not EP.match('CaféS01E02')
    assert range_bounds('bytes=-3', 10) == (7, 9, True)
    assert range_bounds('bytes=3-', 10) == (3, 9, True)
    for kind in ('smb', 'nfs'):
        catalogue = cat(kind, folder)
        catalogue.check()
        catalogue.refresh()
        movies = [r for r in catalogue.snap['library'] if r['type'] == 'Movie']
        assert len(movies) == 3
        movie = next(r for r in movies if r['title'] == 'Fixture Film')
        assert movie['scores'] == {'IMDb': '8.3'}
        assert movie['year'] == 2024
        series = next(r for r in catalogue.snap['library'] if r['type'] == 'Series')
        season = catalogue.children(series['id'][2:])[0]
        episodes = catalogue.children(season['id'][2:])
        assert [r['episode'] for r in episodes] == [1, 2]
        assert next_episode(catalogue, episodes[0]['id'][2:]) == episodes[1]
        assert season_episodes(catalogue, episodes[1]['id'][2:]) == episodes
        plex = dict(movie, src='plex', id='p_1')
        second = dict(movie, id=movie['id'] + 'other')
        assert len(merge([movie, plex, second])) == 3  # no unverified edition substitution
        relay = FileRelay(catalogue)
        try:
            url = relay.url('play', movie['id'][2:])
            assert 'server' not in url and 'fixture' not in url
            with urllib.request.urlopen(urllib.request.Request(url, method='HEAD')) as response:
                assert int(response.headers['Content-Length']) == len(MEDIA)
            for hdr, expected in [
                ('bytes=10-29', MEDIA[10:30]),
                ('bytes=-20', MEDIA[-20:]),
                ('bytes=100-', MEDIA[100:]),
            ]:
                with urllib.request.urlopen(urllib.request.Request(url, headers={'Range': hdr})) as response:
                    assert response.status == 206 and response.read() == expected
            for bad, code in [(url.replace(relay.cap, 'invalid'), 404), (url + '/oops', 404)]:
                try:
                    urllib.request.urlopen(bad)
                except urllib.error.HTTPError as error:
                    assert error.code == code
                else:
                    raise AssertionError('relay permitted unindexed request')
            try:
                urllib.request.urlopen(urllib.request.Request(url, headers={'Range': 'bytes=0-1,4-5'}))
            except urllib.error.HTTPError as error:
                assert error.code == 416
            else:
                raise AssertionError('Relay permitted unsupported multipart range')
            connections = []
            try:
                for _ in range(6):
                    wire = socket.create_connection(('127.0.0.1', relay.http.server_port), timeout=1)
                    wire.sendall(b'GET / HTTP/1.1\r\n')
                    connections.append(wire)
                limit = time.monotonic() + 2
                while relay.http.slots._value and time.monotonic() < limit:
                    time.sleep(0.02)
                assert relay.http.slots._value == 0
                with socket.create_connection(('127.0.0.1', relay.http.server_port), timeout=1) as excess:
                    try:
                        assert excess.recv(1) == b''
                    except ConnectionResetError:
                        pass
            finally:
                for wire in connections:
                    wire.close()
            limit = time.monotonic() + 2
            while relay.http.slots._value < 6 and time.monotonic() < limit:
                time.sleep(0.02)
            assert relay.http.slots._value == 6
            with urllib.request.urlopen(urllib.request.Request(url, headers={'Range': 'bytes=0-1'})) as response:
                assert response.read() == MEDIA[:2]
            # Settings must invalidate rendered metadata even if local cache removal fails.
            with patch.object(Path, 'unlink', side_effect=PermissionError()):
                try:
                    catalogue.set_metadata({'provider': 'none'})
                except PermissionError:
                    pass
                else:
                    raise AssertionError('Cache removal failure hidden')
            assert not catalogue.snap
            catalogue.discard()
            assert not relay.url('play', movie['id'][2:])
        finally:
            relay.close()


def scan_budget(folder):
    class Counted(str):
        calls = 0

        def casefold(self):
            type(self).calls += 1
            return super().casefold()

    class Large(Transport):
        def listdir(self, parts):
            return [(Counted(f'Movie {n} (2024).mkv'), False) for n in range(2000)]

    catalogue = NetworkCatalogue('smb', {'url': 'smb://server/share'}, folder, factory=lambda _kind, _cfg: Large())
    catalogue.refresh()
    assert len(catalogue.snap['library']) == 2000
    assert Counted.calls < 10000, Counted.calls
    old = catalogue.snap
    with (
        patch('app.network_files.MAX_SCAN_SECONDS', 0),
        patch.object(catalogue, '_walk', return_value=iter([((), ['Movie.mkv'])])),
    ):
        assert catalogue.refresh() is False
    assert catalogue.snap is old
    catalogue.playback_active.set()
    catalogue.transport.listdir = lambda _: (_ for _ in ()).throw(AssertionError('Scan ran during playback'))
    catalogue.refresh()


def partial_catalogue(folder):
    class Growing(Transport):
        entries = [('movie.nfo', False), ('poster.jpg', False), ('First.mkv', False), ('Second.mkv', False)]

        def listdir(self, parts):
            return self.entries

        @contextlib.contextmanager
        def open(self, parts):
            yield Handle(b'<movie><title>Misleading name</title></movie>')

    catalogue = NetworkCatalogue('smb', {'url': 'smb://server/share'}, folder, factory=lambda _kind, _cfg: Growing())
    with patch('app.network_files.MAX_ENTRIES', 3):
        assert catalogue.refresh() is False
    assert catalogue.snap['partial'] and len(catalogue.snap['library']) == 1
    row = catalogue.snap['library'][0]
    assert row['title'] == 'First'
    assert catalogue.path_for('poster', row['id'][2:]) is None
    catalogue.transport.entries += [('Third.mkv', False)]
    with patch('app.network_files.MAX_ENTRIES', 4):
        assert catalogue.refresh() is False
    assert catalogue.snap['partial'] and len(catalogue.snap['library']) == 2
    assert catalogue.refresh() is True
    assert not catalogue.snap['partial'] and len(catalogue.snap['library']) == 3
    with patch('app.network_files.MAX_ENTRIES', 3):
        assert catalogue.refresh() is False
    assert len(catalogue.snap['library']) == 3 and not catalogue.snap['partial']

    # A partial scan of a series cannot hide episodes it did not reach.
    class EpisodeTransport(Transport):
        entries = [('Show_S01E01.mkv', False), ('Show_S01E02.mkv', False), ('Show_S01E03.mkv', False)]

        def listdir(self, parts):
            return self.entries

    shows = NetworkCatalogue(
        'nfs', {'url': 'nfs://server/share', 'protocol': '3'}, folder, factory=lambda _kind, _cfg: EpisodeTransport()
    )
    with patch('app.network_files.MAX_ENTRIES', 2):
        assert shows.refresh() is False
    series = shows.snap['library'][0]
    season = shows.children(series['id'][2:])[0]
    old_episodes = shows.children(season['id'][2:])
    with patch('app.network_files.MAX_ENTRIES', 1):
        assert shows.refresh() is False
    assert shows.children(season['id'][2:]) == old_episodes

    # A depth boundary (including ignored hidden folders) is intentional.
    class DepthTransport(Transport):
        entries = [('one.mkv', False), ('two.mkv', False), ('.hidden', True), ('ignored-deeper', True)]

        def listdir(self, parts):
            return self.entries

    depth = NetworkCatalogue('smb', {'url': 'smb://server/share'}, folder, factory=lambda _kind, _cfg: DepthTransport())
    with patch('app.network_files.MAX_DEPTH', 0):
        assert depth.refresh() is True
        removed = depth.snap['library'][0]
        depth.transport.entries = [('two.mkv', False), ('.hidden', True)]
        assert depth.refresh() is True
    assert len(depth.snap['library']) == 1
    assert depth.path_for('play', removed['id'][2:]) is None
    old = catalogue.snap
    started, release = threading.Event(), threading.Event()

    def blocked(parts):
        started.set()
        assert release.wait(5)
        return catalogue.transport.entries

    catalogue.transport.listdir = blocked
    outcomes = []
    worker = threading.Thread(target=lambda: outcomes.append(catalogue.refresh()))
    worker.start()
    assert started.wait(5)
    catalogue.playback_active.set()
    release.set()
    worker.join(5)
    assert outcomes == [None] and catalogue.snap is old


def pending_metadata(app):
    b = Backend()
    started, release, closed = threading.Event(), threading.Event(), threading.Event()

    class Blocked(Transport):
        def listdir(self, parts):
            started.set()
            assert release.wait(5)
            return super().listdir(parts)

        def close(self):
            closed.set()

    def factory(kind, config, folder, **kwargs):
        return NetworkCatalogue(kind, config, folder, factory=lambda _kind, _cfg: Blocked(), **kwargs)

    try:
        assert b.setSmbMetadata('omdb', 'testKey123')
        with patch('app.main.NetworkCatalogue', side_effect=factory):
            b.networkLogin('smb', 'smb://server/share', '', '', 'auto')
            until(started.is_set)
            assert b.setSmbMetadata('none', '')
            release.set()
            until(lambda: 'smb' in b.catalogs)
        assert b.catalogs['smb'].metadata_config.get('provider') != 'omdb'
        assert b.smbMetadataProvider == 'none'
        assert b.networkLogout('smb')
        started.clear()
        release.clear()
        closed.clear()
        with patch('app.main.NetworkCatalogue', side_effect=factory):
            b.networkLogin('nfs', 'nfs://server/share', '', '', '3')
            until(started.is_set)
            b.cancelPair()
            release.set()
            until(closed.is_set)
            QTest.qWait(100)
        assert not b.hasNfs and not b.prefs.get('nfs')
    finally:
        release.set()
        b.close()


def qt_test(app, root):
    backend = Backend()
    engine = QQmlApplicationEngine()
    for key, value in dict(hub=backend, windowed=True, filmOSPlayer=None).items():
        engine.rootContext().setContextProperty(key, value)
    errors = []
    engine.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
    engine.load(QUrl.fromLocalFile(str(root / 'app/qml/Main.qml')))
    assert engine.rootObjects(), errors
    window = engine.rootObjects()[0]
    window.resize(1280, 720)
    results, play = [], []
    backend.homeLoaded.connect(results.append)
    backend.playReady.connect(lambda url, title, ms: play.append((url, title, ms, backend.playbackItemId())))

    def item(name):
        return window.findChild(QQuickItem, name)

    try:
        for index, kind in [(2, 'smb'), (3, 'nfs')]:
            with patch(
                'app.main.NetworkCatalogue',
                side_effect=lambda kind, data, folder, **kw: NetworkCatalogue(
                    kind, data, folder, factory=fake_factory, **kw
                ),
            ):
                window.connectProvider(index)
                until(lambda: window.property('mode') == 'networklogin')
                item('networkAddress').setProperty('text', f'{kind}://server/share')
                if kind == 'smb':
                    item('networkUser').setProperty('text', 'fixture-account')
                    item('networkPassword').setProperty('text', 'fixture-password')
                item('networkProtocolButton').forceActiveFocus()
                QTest.keyClick(window, Qt.Key.Key_Return)
                until(lambda: item('networkProtocolSheet').isVisible())
                QTest.keyClick(window, Qt.Key.Key_Down)
                QTest.keyClick(window, Qt.Key.Key_Return)
                item('networkLogin').forceActiveFocus()
                QTest.keyClick(window, Qt.Key.Key_Return)
                until(lambda: kind in backend.catalogs)
                until(lambda: bool(backend.catalogs[kind].snap))
            assert not item('networkPassword').property('text')
            config_file = backend.cfg.parent / 'preferences.json'
            assert config_file.stat().st_mode & 0o077 == 0
            encrypted = profile_backup.encode(profile_backup.snapshot(backend.cfg.parent), 'fixture-backup')
            assert b'fixture-password' not in encrypted
            assert profile_backup.decode(encrypted, 'fixture-backup')['preferences.json'][kind]['url'].endswith(
                '/share'
            )
            assert 'password' not in backend.networkSettings(kind)
            row = next(r for r in backend.catalogs[kind].snap['library'] if r['title'] == 'Fixture Film')
            backend.preparePlay(row['id'])
            until(lambda: bool(play))
            url, title, _, resolved = play.pop()
            assert title == 'Fixture Film'
            assert (
                urllib.request.urlopen(urllib.request.Request(url, headers={'Range': 'bytes=0-11'})).read()
                == MEDIA[:12]
            )
            assert resolved == row['id']
            backend._endPlayback()
            assert backend.networkLogout(kind)
            assert kind not in backend.catalogs
        assert not errors, errors
    finally:
        backend.close()
        engine.deleteLater()
        app.sendPostedEvents(engine, QEvent.Type.DeferredDelete)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        os.environ.update(
            QT_QPA_PLATFORM='offscreen',
            QT_QUICK_BACKEND='software',
            XDG_CONFIG_HOME=work,
            XDG_CACHE_HOME=work,
            XDG_DATA_HOME=work,
            NACHTZAAL_BETA_LOGGING='1',
        )
        # The safe telemetry does not include credentials or file/share names.
        sink = io.StringIO()
        with contextlib.redirect_stderr(sink):
            checks(folder)
            scan_budget(folder)
            partial_catalogue(folder)
        assert 'fixture-password' not in sink.getvalue() and 'server/share' not in sink.getvalue()
        assert '"provider":"smb"' in sink.getvalue() and '"provider":"nfs"' in sink.getvalue()
        os.environ.pop('NACHTZAAL_BETA_LOGGING')
        app = QGuiApplication([])
        qt_test(app, Path(__file__).resolve().parents[1])
        pending_metadata(app)
    print('PASS: SMB/NFS read-only catalogue, metadata, episode navigation, secure ranges, real Qt login and playback')
