"""Home and Movies use the same source-quality badges in both locales."""

import os
from pathlib import Path
import tempfile

from PySide6.QtCore import Slot, QTimer, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from shiboken6 import delete


def main():
    with tempfile.TemporaryDirectory() as work:
        for name in ('CONFIG', 'CACHE', 'DATA', 'STATE'):
            os.environ[f'XDG_{name}_HOME'] = work
        from app.main import Backend

        movie = {'id': 'p_fixture', 'type': 'Movie', 'title': 'Fixture movie', 'copies': ['p_fixture']}
        empty = dict(movie, id='p_missing', title='Unknown quality', copies=['p_missing'])
        expected = ['2160p', 'Dolby Vision', 'Dolby Atmos']
        source = {
            'scope': 'Bronkwaliteit',
            'labels': ['4K / Dolby Vision / TrueHD Atmos 7.1'],
            'badges': [
                {'kind': 'resolution', 'text': expected[0]},
                {'kind': 'range', 'text': expected[1]},
                {'kind': 'sound', 'text': expected[2]},
            ],
        }

        class FixtureBackend(Backend):
            @Slot()
            def home(self):
                QTimer.singleShot(
                    0, lambda: self.homeLoaded.emit([dict(key='films', title='Movies', items=[movie, empty])])
                )

            @Slot(str, str, str, int)
            def fetch(self, group, folder, query, start):
                QTimer.singleShot(0, lambda: self.content.emit(group, [movie, empty], folder, False))

            @Slot(str, str, str, 'QVariantList')
            def previewQuality(self, key, ident, kind, copies):
                if key:
                    self.previewReady.emit(
                        key, source if ident == movie['id'] else {'labels': [], 'scope': 'Kwaliteit niet vermeld'}
                    )

        app = QGuiApplication([])
        backend = FixtureBackend(allow_display=False)
        backend.catalogs = {'fixture': None}
        engine = QQmlApplicationEngine()
        for name, value in dict(hub=backend, windowed=True, filmOSPlayer=None).items():
            engine.rootContext().setContextProperty(name, value)
        engine.setUiLanguage('en')
        warnings = []
        engine.warnings.connect(lambda lines: warnings.extend(x.toString() for x in lines))
        engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
        assert engine.rootObjects(), warnings
        window = engine.rootObjects()[0]
        window.resize(3840, 2160)

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def named(name):
            return next(x for x in walk(window.contentItem()) if x.objectName() == name)

        def verify(name, heading):
            strip = named(name)
            assert strip.isVisible() and strip.property('showBadges')
            labels = [
                x.property('text') for x in walk(strip) if x.objectName() == 'qualityBadgeHeading' and x.isVisible()
            ]
            assert labels == [heading], labels
            badges = [x for x in walk(strip) if x.objectName() == 'filmQualityBadge' and x.isVisible()]
            assert len(badges) == 3
            assert [x.property('modelData')['text'] for x in badges] == expected
            assert len({x.x() for x in badges}) == 3
            assert badges[-1].x() + badges[-1].width() <= strip.width()

        try:
            for lang, heading in (('en', 'Picture Quality:'), ('nl', 'Beeldkwaliteit:')):
                backend.setInterfaceLanguage(lang)
                engine.setUiLanguage(lang)
                window.activateTab(0)
                QTest.qWait(550)
                verify('homeQuality', heading)
                QTest.keyClick(window, Qt.Key_Right)
                QTest.qWait(50)
                QTest.keyClick(window, Qt.Key_Right)
                QTest.qWait(550)
                assert not named('homeQuality').isVisible(), 'Unknown movie inherited prior quality'
                QTest.keyClick(window, Qt.Key_Left)
                QTest.qWait(550)
                verify('homeQuality', heading)
                window.activateTab(1)
                QTest.qWait(100)
                window.setProperty('zone', 'content')
                window.setProperty('pos', 0)
                QTest.qWait(550)
                verify('libraryQuality', heading)
            assert not [
                x for x in warnings if any(word in x for word in ('TypeError', 'ReferenceError', 'Binding loop'))
            ], warnings
        finally:
            window.close()
            delete(engine)
            backend.catalogs.clear()
            backend.close()
    print('PASS: separate Home/Movie badges, English/Dutch headings, unknown source isolation.')


if __name__ == '__main__':
    main()
