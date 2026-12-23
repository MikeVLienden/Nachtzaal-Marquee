"""Real Main QML season navigation with fictional provider rows and no playback."""

import os
from pathlib import Path
import tempfile

from PySide6.QtCore import Slot, QTimer, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shiboken6 import delete


def main():
    with tempfile.TemporaryDirectory() as work:
        for name in ('CONFIG', 'CACHE', 'DATA', 'STATE'):
            os.environ[f'XDG_{name}_HOME'] = work
        from app.main import Backend

        series = {'id': 'p_show', 'type': 'Series', 'title': 'Fixture Show', 'overview': 'Series summary'}
        season1 = {'id': 'p_s1', 'type': 'Season', 'title': 'Season 1'}
        season2 = {'id': 'p_s2', 'type': 'Season', 'title': 'Season 2'}
        episodes = [
            {
                'id': f'p_episode{i}',
                'copies': [f'p_episode{i}', f'j_episode{i}'],
                'type': 'Episode',
                'title': f'Episode {i}',
                'seriesTitle': 'Fixture Show',
                'episodeCode': f'S1 E{i}',
                'played': i == 1,
                'progress': 0.3 if i == 2 else 0,
            }
            for i in range(1, 13)
        ]
        other = [dict(episodes[0], id='p_other', title='Other episode')]
        cast = [
            {'name': 'Fixture Actor', 'role': 'Character', 'actorId': 'p_actor', 'photo': '', 'rawPhoto': ''},
            {'name': 'Second Actor', 'role': 'Character 2', 'actorId': 'p_actor2', 'photo': '', 'rawPhoto': ''},
        ]

        class FixtureBackend(Backend):
            def __init__(self):
                super().__init__(allow_display=False)
                self.catalogs = {'fixture': None}
                self.season_calls = []
                self.play_calls = []
                self.person_calls = []
                self.defer_other = False
                self.other_requests = []

            @Slot()
            def home(self):
                self.homeLoaded.emit([])

            @Slot(str, str, str, int)
            def fetch(self, group, folder, query, start):
                rows = (
                    [series]
                    if group == 'series'
                    else [season1, season2]
                    if folder == series['id']
                    else episodes
                    if folder == season1['id']
                    else other
                )
                if self.defer_other and folder == season2['id']:
                    self.other_requests.append((group, rows, folder, False))
                    return
                QTimer.singleShot(0, lambda: self.content.emit(group, rows, folder, False))

            @Slot(str, str)
            def loadSeasonDetails(self, ticket, ident):
                self.season_calls.append((ticket, ident))
                if ticket:
                    metadata = {
                        'seriesTitle': 'Fixture Show',
                        'seasonTitle': 'Season 1' if ident == season1['id'] else 'Season 2',
                        'overview': 'Season overview',
                        'cast': cast,
                    }
                    QTimer.singleShot(20, lambda: self.seasonDetailsReady.emit(ticket, metadata))

            @Slot(str, str, str, 'QVariantList')
            def previewQuality(self, ticket, ident, kind, copies):
                pass

            @Slot(str, 'QVariantList')
            def preparePlayWithCopies(self, ident, hints):
                self.play_calls.append(ident)
                self.failed.emit('play', 'Playback disabled in fixture')

            @Slot(str, str, str, str)
            def loadPerson(self, ticket, actor, name, photo):
                self.person_calls.append(actor)

        app = QGuiApplication([])
        backend = FixtureBackend()
        backend.setInterfaceLanguage('en')
        engine = QQmlApplicationEngine()
        for name, value in dict(hub=backend, windowed=True, filmOSPlayer=None).items():
            engine.rootContext().setContextProperty(name, value)
        engine.setUiLanguage('en')
        errors = []
        engine.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
        engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
        assert engine.rootObjects(), errors
        window = engine.rootObjects()[0]
        window.resize(3840, 2160)

        def key(code):
            QTest.keyClick(window, code)
            QTest.qWait(70)

        def tick():
            QTest.qWait(130)

        def variant(name):
            item = window.property(name)
            return item.toVariant() if hasattr(item, 'toVariant') else item

        try:
            window.activateTab(2)
            tick()
            window.enterContent()
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert window.property('folder') == series['id']
            key(Qt.Key_Return)
            tick()
            assert window.property('seasonPageActive')
            page = window.findChild(QQuickItem, 'seasonPage')
            assert page.isVisible()
            assert not window.findChild(QQuickItem, 'catalogQuality').isVisible()
            assert not window.findChild(QQuickItem, 'libraryQuality').isVisible()
            assert window.property('seasonFocus') == 'play'
            assert variant('seasonMetadata')['seriesTitle'] == 'Fixture Show'
            assert len(variant('listing')) == len(episodes)
            ticket = next(t for t, ident in backend.season_calls if ident == season1['id'])
            key(Qt.Key_Down)
            assert window.property('seasonFocus') == 'cast'
            key(Qt.Key_Right)
            assert window.property('seasonCastIndex') == 1
            key(Qt.Key_Return)
            assert window.property('mode') == 'person'
            assert backend.person_calls == ['p_actor2']
            key(Qt.Key_Escape)
            assert window.property('seasonPageActive')
            assert window.property('seasonFocus') == 'cast'
            assert window.property('seasonCastIndex') == 1
            key(Qt.Key_Down)
            assert window.property('seasonFocus') == 'episodes'
            key(Qt.Key_Right)
            assert window.property('pos') == 1
            key(Qt.Key_Down)
            target = 1 + page.property('episodeColumns')
            assert window.property('pos') == target
            key(Qt.Key_Return)
            assert window.property('mode') == 'detail'
            assert variant('detail')['id'] == episodes[target]['id']
            key(Qt.Key_Escape)
            assert window.property('seasonPageActive')
            assert window.property('seasonFocus') == 'episodes'
            assert window.property('pos') == target
            # Next/previous from the actual playback provider keep the merged row focus.
            window.playSibling(dict(episodes[5], id='j_episode6'))
            tick()
            assert window.property('pos') == 5
            assert backend.play_calls[-1] == 'j_episode6'
            # Season play resumes a partially watched episode, not the watched pilot.
            window.focusSeason('play', 0)
            key(Qt.Key_Return)
            assert backend.play_calls[-1] == 'p_episode2'
            assert window.property('pos') == 1
            # A confirmed mark-watch result must immediately change the displayed
            # season row AND the candidate selected by Play.
            window.focusSeason('episodes', 1)
            key(Qt.Key_Return)
            backend.watchStatusReady.emit('p_episode2', {'played': True, 'progress': 0, 'ticks': '0'}, '')
            key(Qt.Key_Escape)
            assert variant('seasonEpisodes')[1]['played']
            assert variant('seasonEpisodes')[1]['progress'] == 0
            window.focusSeason('play', 0)
            key(Qt.Key_Return)
            assert backend.play_calls[-1] == 'p_episode3'
            backend.watchStatusReady.emit('p_episode2', {'played': False, 'progress': 0.3, 'ticks': '50'}, '')
            tick()
            assert not variant('seasonEpisodes')[1]['played']
            window.focusSeason('play', 0)
            key(Qt.Key_Return)
            assert backend.play_calls[-1] == 'p_episode2'
            key(Qt.Key_Escape)
            assert not window.property('seasonPageActive')
            assert window.property('folder') == series['id']
            assert window.property('pos') == 0
            backend.defer_other = True
            key(Qt.Key_Right)
            key(Qt.Key_Return)
            tick()
            assert window.property('seasonPageActive')
            assert variant('seasonMetadata')['seasonTitle'] == 'Season 2'
            backend.seasonDetailsReady.emit(ticket, {'seriesTitle': 'Stale', 'seasonTitle': 'Wrong season'})
            tick()
            assert variant('seasonMetadata')['seasonTitle'] == 'Season 2'
            assert len(backend.other_requests) == 1 and not variant('listing')
            # Cast metadata arrives first. Visiting a person while episode loading
            # is pending must reissue the season request when the user returns.
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert window.property('mode') == 'person'
            backend.content.emit(*backend.other_requests[0])
            tick()
            key(Qt.Key_Escape)
            assert window.property('seasonPageActive')
            assert window.property('seasonFocus') == 'cast'
            assert len(backend.other_requests) == 2
            backend.content.emit(*backend.other_requests[-1])
            tick()
            assert len(variant('listing')) == len(other)
            key(Qt.Key_Escape)
            assert not window.property('seasonPageActive')
            assert window.property('pos') == 1
            # Also return from cast before either episode callback arrives.
            key(Qt.Key_Return)
            tick()
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert window.property('mode') == 'person'
            key(Qt.Key_Escape)
            assert window.property('seasonPageActive')
            assert len(backend.other_requests) == 4
            backend.content.emit(*backend.other_requests[-1])
            tick()
            assert len(variant('listing')) == len(other)
            key(Qt.Key_Escape)
            assert window.property('pos') == 1
            assert not [
                m
                for m in errors
                if any(x in m for x in ('TypeError', 'ReferenceError', 'Binding loop', 'Cannot assign'))
            ], errors
        finally:
            window.close()
            delete(engine)
            backend.catalogs.clear()
            backend.close()
    print('PASS: season header, cast, episode grid, Back, resolved sibling, resume and stale result isolation.')


if __name__ == '__main__':
    main()
