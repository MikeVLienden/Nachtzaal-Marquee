"""Remote/pointer tab switching, real filtered catalogue model, isolated fake servers."""

import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QPointF, QUrl, Qt, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from shiboken6 import delete


class Relay:
    def asset(self, *_):
        return ''

    def url(self, *_):
        return ''

    def close(self):
        pass


def row(i, kind, played, genre, year):
    return dict(
        id=f'p_{i}',
        type=kind,
        title=f'{kind} {i}',
        sub='',
        src='plex',
        imgId=str(i),
        backdropId=str(i),
        played=played,
        year=year,
        added=i,
        genres=[genre],
        overview='Test fixture',
    )


def main():
    with tempfile.TemporaryDirectory() as work:
        for name in ('CONFIG', 'CACHE', 'DATA', 'STATE'):
            os.environ[f'XDG_{name}_HOME'] = work
        os.environ.update(QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software')
        from app.main import Backend
        from app import main as backend_code

        class Fixture(Backend):
            def __init__(self):
                super().__init__(allow_display=False)
                self.rows = [
                    row(1, 'Movie', True, 'Drama', 2010),
                    row(2, 'Movie', True, 'Drama', 2020),
                    row(3, 'Movie', False, 'Drama', 2015),
                    row(4, 'Movie', True, 'Science Fiction', 2024),
                    row(5, 'Series', False, 'Science Fiction', 2000),
                    row(6, 'Series', False, 'Science Fiction', 2021),
                    row(7, 'Series', True, 'Drama', 2015),
                ]
                self.catalogs = {'plex': SimpleNamespace(snap={'library': self.rows})}
                self.relays = {'plex': Relay()}
                self.calls = []
                self.home_calls = 0

            @Slot()
            def home(self):
                self.cancelBrowse()
                self.home_calls += 1
                self.homeLoaded.emit([])

            @Slot(str, str, str, int)
            def fetch(self, section, folder, query, start):
                self.calls.append((section, query, self.sort, self.sortDescending, self.seen, self.genre))
                super().fetch(section, folder, query, start)

            @Slot(str, str, str, 'QVariantList')
            def previewQuality(self, ticket, *_):
                self.previewReady.emit(ticket, {})

        app = QGuiApplication([])
        b = Fixture()
        e = QQmlApplicationEngine()
        for name, value in dict(hub=b, filmOSPlayer=None, windowed=True).items():
            e.rootContext().setContextProperty(name, value)
        errors = []
        e.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
        e.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
        assert e.rootObjects(), errors
        w = e.rootObjects()[0]
        w.resize(1280, 720)

        def key(code):
            QTest.keyClick(w, code)
            QTest.qWait(70)

        def wait(predicate):
            limit = time.monotonic() + 4
            while time.monotonic() < limit:
                if predicate():
                    return
                QTest.qWait(20)
            raise AssertionError((w.property('tab'), w.property('zone'), b.calls[-3:], errors))

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def named(name):
            return next(x for x in walk(w.contentItem()) if x.objectName() == name and x.isVisible())

        def click(name):
            item = named(name)
            point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
            QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, point.toPoint())
            QTest.qWait(90)

        def choose(index, option):
            click(f'libraryFilter{index}')
            sheet = named('libraryFilterSheet')
            options = sheet.property('options')
            if hasattr(options, 'toVariant'):
                options = options.toVariant()
            assert 0 <= option < len(options)
            for _ in range(len(options)):
                cursor = sheet.property('cursor')
                if cursor == option:
                    break
                key(Qt.Key_Up if cursor > option else Qt.Key_Down)
            assert sheet.property('cursor') == option
            key(Qt.Key_Return)
            wait(lambda: not w.property('busy'))

        def search(term):
            click('libraryFilter4')
            for char in term:
                key(ord(char.upper()))
            key(Qt.Key_Return)

        def tab(section, count, sort, desc, seen, genre, query):
            target = 1 if section == 'films' else 2
            wait(lambda: w.property('tab') == target and not w.property('busy'))
            assert (
                w.property('sortMode'),
                w.property('sortDescending'),
                w.property('seenMode'),
                w.property('genre'),
                w.property('libraryQuery'),
            ) == (sort, desc, seen, genre, query)
            assert b.calls[-1] == (section, query, sort, desc, seen, genre), b.calls[-1]
            assert b.libraryModels[section].length == count

        started = threading.Event()
        release = threading.Event()
        original_filtered = backend_code.filtered

        def delayed(items, section, query, *args, **kwargs):
            if query.casefold() == 'stale':
                started.set()
                if not release.wait(5):
                    raise AssertionError('stale fixture not released')
            return original_filtered(items, section, query, *args, **kwargs)

        try:
            # Movies: Year ascending, Watched, Drama, and title search.
            key(Qt.Key_Down)
            tab('films', 4, 0, False, 0, '', '')
            key(Qt.Key_Right)
            choose(0, 2)
            choose(0, 2)
            choose(1, 2)
            choose(2, 1)
            search('movie')
            tab('films', 2, 2, False, 2, 'Drama', 'MOVIE')
            key(Qt.Key_Down)
            key(Qt.Key_Right)
            assert w.property('zone') == 'content' and w.property('pos') == 1
            assert b.libraryModels['films'].get(1)['id'] == 'p_2'
            key(Qt.Key_Return)
            assert w.property('mode') == 'detail'
            # Leaving a detail must remember its root library state.
            click('railDestination2')
            tab('series', 3, 0, False, 0, '', '')
            key(Qt.Key_Right)
            choose(0, 1)
            choose(1, 1)
            choose(2, 2)
            search('missing')
            tab('series', 0, 1, True, 1, 'Science Fiction', 'MISSING')
            click('railDestination0')
            assert w.property('mode') == 'home' and b.home_calls

            # Catalogue order changes while away; restore by ID, not stale index.
            b.rows[1]['year'] = 2005
            key(Qt.Key_Down)
            tab('films', 2, 2, False, 2, 'Drama', 'MOVIE')
            key(Qt.Key_Right)
            assert w.property('zone') == 'content' and w.property('pos') == 0
            assert b.libraryModels['films'].get(0)['id'] == 'p_2'
            key(Qt.Key_Return)
            key(Qt.Key_Escape)
            assert w.property('zone') == 'content' and w.property('pos') == 0
            # Settings is another destination; empty filtered TV result is remembered.
            click('railDestination3')
            assert w.property('mode') == 'settings'
            click('railDestination2')
            tab('series', 0, 1, True, 1, 'Science Fiction', 'MISSING')
            key(Qt.Key_Right)
            assert w.property('zone') == 'filters'
            click('libraryFilter5')  # Clear search only.
            tab('series', 2, 1, True, 1, 'Science Fiction', '')
            assert [r['id'] for r in b.libraryModels['series']._rows] == ['p_6', 'p_5']

            # A slow cancelled Series request must never replace a newer Movies result.
            with patch.object(backend_code, 'filtered', side_effect=delayed):
                search('stale')
                wait(started.is_set)
                assert w.property('busy')
                click('railDestination1')
                tab('films', 2, 2, False, 2, 'Drama', 'MOVIE')
                release.set()
                QTest.qWait(180)
                tab('films', 2, 2, False, 2, 'Drama', 'MOVIE')
                click('railDestination2')
                tab('series', 0, 1, True, 1, 'Science Fiction', 'STALE')

            # Back during an unfinished restoration should not later return
            # focus from the filters to the remembered poster.
            started.clear()
            release.clear()

            def delayed_movie(items, section, query, *args, **kwargs):
                if query.casefold() == 'movie':
                    started.set()
                    if not release.wait(5):
                        raise AssertionError('movie fixture not released')
                return original_filtered(items, section, query, *args, **kwargs)

            with patch.object(backend_code, 'filtered', side_effect=delayed_movie):
                click('railDestination1')
                wait(started.is_set)
                assert w.property('busy') and w.property('zone') == 'header'
                key(Qt.Key_Right)
                assert w.property('zone') == 'content'
                key(Qt.Key_Escape)
                assert w.property('zone') == 'filters'
                release.set()
                tab('films', 2, 2, False, 2, 'Drama', 'MOVIE')
                assert w.property('zone') == 'filters' and w.property('pos') == 0

            # A transient failure while restoring the previous poster must
            # not overwrite the saved selection when leaving for Home.
            key(Qt.Key_Down)
            key(Qt.Key_Right)
            assert b.libraryModels['films'].get(w.property('pos'))['id'] == 'p_1'
            click('railDestination0')

            def failing_movie(items, section, query, *args, **kwargs):
                if query.casefold() == 'movie':
                    raise backend_code.UserMessage('Fixture temporary catalogue failure.')
                return original_filtered(items, section, query, *args, **kwargs)

            with patch.object(backend_code, 'filtered', side_effect=failing_movie):
                click('railDestination1')
                wait(lambda: not w.property('busy') and 'Fixture temporary' in w.property('message'))
                assert w.property('zone') == 'header'
                click('railDestination0')
            click('railDestination1')
            tab('films', 2, 2, False, 2, 'Drama', 'MOVIE')
            key(Qt.Key_Right)
            assert w.property('zone') == 'content'
            assert b.libraryModels['films'].get(w.property('pos'))['id'] == 'p_1'

            # Sign-in notification may precede an account-epoch notification.
            # Do not let activateTab re-save old private searches/selection.
            epoch = b.epoch
            b.signedIn.emit()
            assert b.epoch == epoch
            key(Qt.Key_Down)
            tab('films', 4, 0, False, 0, '', '')
            key(Qt.Key_Right)
            choose(0, 2)

            # Account/epoch changes invalidate private searches and selected IDs.
            b.epoch += 1
            b.changed.emit()
            click('railDestination0')
            key(Qt.Key_Down)
            tab('films', 4, 0, False, 0, '', '')
            assert not errors, errors
        finally:
            release.set()
            w.close()
            delete(e)
            b.close()
    print(
        'PASS: independent movie/series filters and search, empty results, fresh fetch, selection ID, detail/Back, Home/Settings, stale request and account reset.'
    )


if __name__ == '__main__':
    main()
