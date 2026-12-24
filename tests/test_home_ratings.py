"""Home badges track the featured title, share detail scores, and omit missing scores."""

import os, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory() as work:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=work, XDG_CACHE_HOME=work
    )
    from PySide6.QtCore import QEvent, QUrl, QTimer, Qt, Slot
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtTest import QTest
    from app.main import Backend
    from app.quality_preview import detail_facts

    def row(ident, title, **extra):
        return dict(
            id=ident,
            title=title,
            type='Movie',
            sub='2016 · 86 min',
            overview='Een beschrijving van deze film. ' * 50,
            copies=[ident],
            **extra,
        )

    a, b, c = (
        row('p_11', 'Eerste film', scores={'IMDb': '5'}, rankingRating={'source': 'jellyfin-critic', 'score': 95}),
        row('p_12', 'Zonder scores'),
        row('p_13', 'Lokale score', scores={'Community': '7.5'}),
    )
    facts = detail_facts(
        'plex',
        {
            'Rating': [
                {'image': 'imdb', 'type': 'critic', 'value': 6.8},
                {'image': 'rottentomatoes', 'type': 'critic', 'value': 8.6},
                {'image': 'rottentomatoes', 'type': 'audience', 'value': 7.2},
                {'image': 'tmdb', 'type': 'critic', 'value': 6.9},
            ]
        },
    )
    expected = [('IMDb', '68%'), ('RT critici', '86%'), ('RT publiek', '72%'), ('TMDb', '69%')]

    class Demo(Backend):
        @Slot()
        def home(self):
            QTimer.singleShot(0, lambda: self.homeLoaded.emit([dict(key='films', title='Films', items=[a, b, c])]))

        @Slot(str, str, str, 'QVariantList')
        def previewQuality(self, key, ident, kind, copies):
            if key:
                if ident == 'p_11':
                    self.first_key = key
                feed = (
                    {'facts': facts, 'labels': ['4K · HDR10'], 'scope': 'Bronkwaliteit'}
                    if ident == 'p_11'
                    else {'facts': {'ratings': {}}, 'labels': []}
                )
                self.previewReady.emit(key, feed)

    app = QGuiApplication([])
    backend = Demo(allow_display=False)
    backend.catalogs = {'fixture': None}
    e = QQmlApplicationEngine()
    for k, v in [('hub', backend), ('windowed', True), ('filmOSPlayer', None), ('airPlayReceiver', None)]:
        e.rootContext().setContextProperty(k, v)
    errors = []
    e.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
    e.load(QUrl.fromLocalFile(str(root / 'app/qml/Main.qml')))
    w = e.rootObjects()[0]
    w.resize(1280, 720)

    def walk(item):
        yield item
        for child in item.childItems():
            yield from walk(child)

    def named(name):
        return next(x for x in walk(w.contentItem()) if x.objectName() == name)

    def badges():
        return [
            (x.property('provider'), x.property('displayScore'))
            for x in walk(named('homeRatings'))
            if x.objectName() == 'homeRating' and x.isVisible()
        ]

    try:
        QTest.qWait(550)
        assert w.property('mode') == 'home' and badges() == expected, badges()
        assert named('homeRatings').height() > 0
        QTest.keyClick(w, Qt.Key_Right)
        QTest.qWait(45)
        QTest.keyClick(w, Qt.Key_Right)
        QTest.qWait(550)
        assert not badges() and not named('homeRatings').isVisible(), badges()
        backend.previewReady.emit(backend.first_key, {'facts': facts})
        QTest.qWait(45)
        assert not badges(), badges()
        QTest.keyClick(w, Qt.Key_Right)
        QTest.qWait(550)
        assert badges() == [('Community', '75%')], badges()
        QTest.keyClick(w, Qt.Key_Left)
        QTest.keyClick(w, Qt.Key_Left)
        QTest.qWait(550)
        assert badges() == expected, badges()
        w.setProperty('mode', 'detail')
        w.setProperty('detail', a)
        QTest.qWait(550)
        detail_badges = [
            (x.property('provider'), x.property('displayScore'))
            for x in walk(named('detailRatings'))
            if x.objectName() == 'detailRating' and x.isVisible()
        ]
        assert detail_badges == expected, detail_badges
        assert (
            next(
                x
                for x in walk(named('detailRatings'))
                if x.objectName() == 'detailRating' and x.property('provider') == 'IMDb'
            ).property('score')
            == '6.8'
        )
        w.activateTab(0)
        QTest.qWait(450)
        assert not named('homeRanking').isVisible()
        backend.homeLoaded.emit([dict(key='top', title='Best beoordeeld', items=[a, c])])
        w.setProperty('zone', 'content')
        QTest.qWait(450)
        assert named('homeRanking').isVisible()
        assert '95% · Jellyfin' in named('homeRanking').property('text')
        QTest.keyClick(w, Qt.Key_Right)
        QTest.qWait(450)
        assert not named('homeRanking').isVisible()
        w.setProperty('mode', 'grid')
        w.setProperty('tab', 1)
        w.setProperty('group', 'films')
        w.setProperty('listing', [a, c])
        w.setProperty('pos', 0)
        w.setProperty('zone', 'content')
        w.setProperty('sortMode', 3)
        QTest.qWait(450)
        assert named('libraryRanking').isVisible()
        assert '95% · Jellyfin' in named('libraryRanking').property('text')
        w.setProperty('group', 'series')
        w.setProperty('listing', [dict(a, type='Series', scores={'IMDb': '7.6', 'TMDb': '81%', 'RT critici': '84%'})])
        QTest.qWait(100)
        assert named('libraryRanking').isVisible()
        series_badges = [
            (x.property('provider'), x.property('displayScore'))
            for x in walk(named('libraryViewport'))
            if x.objectName() == 'posterScore' and x.isVisible()
        ]
        assert series_badges == [('TMDb', '81%'), ('IMDb', '76%')], series_badges
        w.setProperty('sortMode', 0)
        QTest.qWait(100)
        assert not named('libraryRanking').isVisible()
        assert not errors, errors
        print(
            'PASS: Home badges and ranking sources follow selection; Movies and Series show the source only when sorting by rating.'
        )
    finally:
        w.close()
        e.deleteLater()
        app.sendPostedEvents(e, QEvent.Type.DeferredDelete)
        backend.catalogs.clear()
        backend.close()
