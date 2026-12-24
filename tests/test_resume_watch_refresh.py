"""Confirmed watch actions update Home immediately, without a tab switch."""

import os
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from PySide6.QtCore import Qt, QUrl, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from shiboken6 import delete

from app.catalog import Catalog
from app.core import load_session
from app.plex import Plex


def row(key, kind, played=False):
    return Plex.convert(
        None,
        [
            dict(
                ratingKey=key,
                type=kind,
                title='Fixture ' + key,
                duration=10000,
                viewOffset=2000,
                viewCount=int(played),
                grandparentTitle='Fixture series',
            )
        ],
    )[0]


class Client:
    base = 'fixture'
    uid = 'fixture'
    token = 'fixture'

    def __init__(self):
        self.movie = row('10', 'movie')
        self.episode = row('20', 'episode', True)
        self.resume = [self.movie, self.episode]
        self.library = [self.movie]
        self.calls = []
        self.refresh_calls = 0
        self.next_episode = False
        self.stale_resume = None
        self.failure = False
        self.gate = threading.Event()
        self.gate.set()

    def all(self, _old):
        self.refresh_calls += 1
        return list(self.library)

    def resume_all(self):
        return list(self.resume) + ([self.stale_resume] if self.stale_resume else [])

    def set_watched(self, key, watched):
        self.calls.append((key, watched))
        assert self.gate.wait(3)
        if self.failure:
            raise OSError('fixture failure')
        id = 'p_' + key
        data = dict(played=watched, progress=0.0, ticks='0')
        self.resume = [item for item in self.resume if item['id'] != id]
        if self.next_episode:
            self.resume.append(row('21', 'episode'))
        self.library = [dict(item, **data) if item['id'] == id else item for item in self.library]
        return data


def stale_refresh(work, initial=False):
    client = Client()
    catalog = Catalog('plex', client, work)
    catalog.snap = {} if initial else {'library': client.library, 'resume': client.resume}
    entered = threading.Event()
    release = threading.Event()
    old = [*client.resume, row('30', 'episode')]

    def delayed():
        entered.set()
        assert release.wait(3)
        return old

    client.resume_all = delayed
    outcome = []
    worker = threading.Thread(target=lambda: outcome.append(catalog.refresh()))
    worker.start()
    try:
        assert entered.wait(3)
        catalog.apply_watch_status('p_10', dict(played=True, progress=0, ticks='0'))
        if initial:
            assert catalog.snap == {}
    finally:
        release.set()
        worker.join(3)
    assert outcome == [None]
    assert [r['id'] for r in catalog.snap['resume']] == ['p_20', 'p_30']
    assert load_session(catalog.path) == catalog.snap
    assert catalog.snap['library'][0]['played']


def queued_full_refresh(work):
    client = Client()
    catalog = Catalog('plex', client, work)
    catalog.snap = {'library': client.library, 'resume': client.resume}
    catalog.apply_watch_status('p_10', dict(played=True, progress=0, ticks='0'))
    entered = threading.Event()
    release = threading.Event()
    contested = threading.Event()

    class ObservedLock:
        def __init__(self):
            self.lock = threading.Lock()

        def acquire(self, *args, **kwargs):
            result = self.lock.acquire(*args, **kwargs)
            if not result:
                contested.set()
            return result

        def release(self):
            self.lock.release()

        def __enter__(self):
            self.acquire()
            return self

        def __exit__(self, *_):
            self.release()

    catalog.refresh_lock = ObservedLock()

    def delayed():
        entered.set()
        assert release.wait(3)
        return [client.episode]

    client.resume_all = delayed
    watch = threading.Thread(target=catalog.refresh_watch_resume)
    full = threading.Thread(target=catalog.refresh)
    watch.start()
    try:
        assert entered.wait(3)
        full.start()
        assert contested.wait(3)
        client.library = [row('99', 'movie')]
    finally:
        release.set()
        watch.join(3)
        full.join(3)
    assert not watch.is_alive() and not full.is_alive()
    assert client.refresh_calls == 1
    assert catalog.snap['library'][0]['id'] == 'p_99'


def newer_server_progress(work):
    client = Client()
    catalog = Catalog('plex', client, work)
    catalog.snap = {'library': client.library, 'resume': client.resume}
    catalog.apply_watch_status('p_10', dict(played=True, progress=0, ticks='0'))
    # A user starts playing again on another device after the mutation.
    newer = dict(client.movie, progress=0.5, ticks='50000000', played=False)
    client.resume = [newer, client.episode]
    client.library = [newer]
    catalog.refresh_watch_resume()
    assert catalog.snap['resume'][0] == newer
    catalog.apply_watch_status('p_10', dict(played=True, progress=0, ticks='0'))
    newer = dict(newer, progress=0.6, ticks='60000000')
    client.resume = [newer, client.episode]
    client.library = [newer]
    catalog.refresh()
    assert catalog.snap['resume'][0] == newer
    assert load_session(catalog.path) == catalog.snap
    # A full refresh that races before On Deck can return the exact old
    # offset; it must retain the confirmed change just like a narrow refresh.
    catalog.apply_watch_status('p_10', dict(played=True, progress=0, ticks='0'))
    catalog.refresh()
    assert [r['id'] for r in catalog.snap['resume']] == ['p_20']
    assert catalog.snap['library'][0]['played']
    assert load_session(catalog.path) == catalog.snap
    # Different collections may return data from different instants.
    # A stale On Deck offset cannot overwrite newer library progress.
    catalog.snap = {'library': [newer], 'resume': [newer]}
    catalog.apply_watch_status('p_10', dict(played=True, progress=0, ticks='0'))
    client.library = [dict(newer, progress=0.7, ticks='70000000')]
    catalog.refresh()
    assert [r['id'] for r in catalog.snap['resume']] == ['p_20']
    assert catalog.snap['library'][0]['ticks'] == '70000000'
    assert load_session(catalog.path) == catalog.snap
    # Different pre-mutation offsets in library and resume are both stale
    # if the same offsets are returned by the first subsequent refresh.
    catalog.snap = {'library': list(client.library), 'resume': list(client.resume)}
    catalog.apply_watch_status('p_10', dict(played=True, progress=0, ticks='0'))
    catalog.refresh()
    assert [r['id'] for r in catalog.snap['resume']] == ['p_20']
    assert catalog.snap['library'][0]['played']
    assert not catalog.snap['library'][0]['progress']
    # Consecutive actions must compare against the original server state,
    # not a progress value written by the previous local action.
    catalog.snap = {'library': list(client.library), 'resume': list(client.resume)}
    catalog.apply_watch_status('p_10', dict(played=True, progress=0, ticks='0'))
    catalog.apply_watch_status('p_10', dict(played=False, progress=0, ticks='0'))
    catalog.refresh()
    assert [r['id'] for r in catalog.snap['resume']] == ['p_20']
    assert not catalog.snap['library'][0]['played']
    assert not catalog.snap['library'][0]['progress']
    # No previously cached resume position: preserve the explicit mutation
    # through the first post-confirmation server refresh.
    catalog.apply_watch_status('p_10', dict(played=False, progress=0, ticks='0'))
    catalog.refresh_watch_resume()
    assert [r['id'] for r in catalog.snap['resume']] == ['p_20']
    assert not catalog.snap['library'][0]['played']
    assert load_session(catalog.path) == catalog.snap


def main():
    with TemporaryDirectory() as work:
        for name in ('CONFIG', 'CACHE', 'DATA', 'STATE'):
            os.environ[f'XDG_{name}_HOME'] = work
        from app.main import Backend

        class FixtureBackend(Backend):
            @Slot(str, str, str, 'QVariantList')
            def previewQuality(self, key, ident, kind, copies):
                self.previewReady.emit(key, {})

        app = QGuiApplication([])
        stale_refresh(Path(work))
        stale_refresh(Path(work), initial=True)
        queued_full_refresh(Path(work))
        newer_server_progress(Path(work))
        client = Client()
        b = FixtureBackend(allow_display=False)
        cat = Catalog('plex', client, Path(work))
        cat.snap = {'library': list(client.library), 'resume': list(client.resume)}
        b.catalogs = {'plex': cat}
        b.relays = {'plex': SimpleNamespace(asset=lambda *a: '', close=lambda: None, presented_asset=lambda _url: None)}
        engine = QQmlApplicationEngine()
        for name, value in dict(hub=b, windowed=True, filmOSPlayer=None).items():
            engine.rootContext().setContextProperty(name, value)
        errors = []
        engine.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
        engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
        assert engine.rootObjects(), errors
        w = engine.rootObjects()[0]
        w.resize(1920, 1080)

        def until(predicate):
            for _ in range(100):
                QTest.qWait(30)
                if predicate():
                    return
            assert predicate()

        def variant(value):
            return value.toVariant() if hasattr(value, 'toVariant') else value

        def resume_ids():
            return [
                item['id']
                for shelf in variant(w.property('shelves'))
                if shelf['key'] == 'resume'
                for item in shelf['items']
            ]

        def key(code):
            QTest.keyClick(w, code)
            QTest.qWait(60)

        def select_mark(id):
            key(Qt.Key_Return)
            assert w.property('mode') == 'detail' and variant(w.property('detail'))['id'] == id
            key(Qt.Key_Right)
            assert w.property('pos') == 3
            key(Qt.Key_Return)

        try:
            until(
                lambda: client.refresh_calls >= 1 and resume_ids() == ['p_10', 'p_20'] and not cat.refresh_lock.locked()
            )
            refresh_calls = client.refresh_calls
            key(Qt.Key_Right)
            assert w.property('zone') == 'content'
            select_mark('p_10')
            until(lambda: not w.property('watchBusy'))
            assert variant(w.property('detail'))['played'] and client.calls == [('10', True)]
            key(Qt.Key_Escape)
            assert w.property('mode') == 'home' and w.property('tab') == 0
            assert resume_ids() == ['p_20']
            assert variant(w.property('hero'))['id'] == 'p_20'
            # Failed confirmation must not remove the item.
            client.failure = True
            select_mark('p_20')
            until(lambda: not w.property('watchBusy'))
            key(Qt.Key_Escape)
            assert resume_ids() == ['p_20']
            # Delayed successful unwatch after the user already pressed Back.
            client.failure = False
            client.gate.clear()
            select_mark('p_20')
            assert w.property('watchBusy') == 'p_20'
            key(Qt.Key_Escape)
            assert resume_ids() == ['p_20']
            client.gate.set()
            until(lambda: not w.property('watchBusy') and not resume_ids())
            assert w.property('mode') == 'home' and w.property('tab') == 0
            assert variant(w.property('hero'))['id'] == 'p_10'
            assert w.property('shelf') == 0 and w.property('col') == 0
            assert client.calls == [('10', True), ('20', False), ('20', False)]
            assert cat.snap['library'][0]['played']
            assert client.refresh_calls == refresh_calls
            # Reloading the disk cache after a confirmed change cannot revive
            # old progress, even if the server is offline on restart.
            restored = Catalog('plex', client, Path(work))
            assert restored.snap['resume'] == [] and restored.snap['library'][0]['played']
            # A next episode returned by the real On Deck response appears
            # without a full-library refresh.
            until(lambda: not cat.refresh_lock.locked() and cat.resume_revision == cat.watch_revision)
            client.resume = [client.episode]
            cat.snap = {'library': list(client.library), 'resume': list(client.resume)}
            b.homeSnapshot()
            QTest.qWait(120)
            client.next_episode = True
            client.stale_resume = client.episode
            key(Qt.Key_Up)  # The existing Films shelf stayed selected.
            select_mark('p_20')
            until(lambda: not w.property('watchBusy'))
            key(Qt.Key_Escape)
            until(lambda: resume_ids() == ['p_21'])
            assert client.refresh_calls == refresh_calls
            client.next_episode = False
            client.stale_resume = None
            until(lambda: not cat.refresh_lock.locked() and cat.resume_revision == cat.watch_revision)
            # A resume-only library can become completely empty immediately.
            until(lambda: not cat.refresh_lock.locked())
            client.library = []
            client.resume = [client.episode]
            cat.snap = {'library': [], 'resume': list(client.resume)}
            b.home()
            until(lambda: resume_ids() == ['p_20'] and not cat.refresh_lock.locked())
            select_mark('p_20')
            until(lambda: not w.property('watchBusy'))
            key(Qt.Key_Escape)
            assert variant(w.property('shelves')) == []
            assert variant(w.property('hero')) == {}
            assert w.property('zone') == 'empty'
            until(lambda: not cat.refresh_lock.locked())
            assert not errors, errors
        finally:
            client.gate.set()
            delete(engine)
            b.close()
    print('PASS: confirmed watch/unwatch refreshes Home, late completion and errors, empty shelf, stale refresh guard.')


if __name__ == '__main__':
    main()
