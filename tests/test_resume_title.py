"""Series-first labels are visual only; provider and episode stay unchanged."""

import os, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory() as work:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=work, XDG_CACHE_HOME=work
    )
    from PySide6.QtCore import QEvent, QPointF, Qt, QUrl, Slot
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtTest import QTest
    from app.main import Backend
    from app.core import rows
    from app.plex import Plex

    item = dict(
        Id='e7',
        Name='Afleveringstitel',
        Type='Episode',
        SeriesName='Serietitel',
        ParentIndexNumber=3,
        IndexNumber=2,
        RunTimeTicks=100,
        UserData=dict(PlaybackPositionTicks=20),
    )
    jf = rows([item])[0]
    px = Plex('http://127.0.0.1:32400').convert(
        [
            dict(
                ratingKey='44',
                title='Afleveringstitel',
                type='episode',
                grandparentTitle='Serietitel',
                parentIndex=3,
                index=2,
                duration=10000,
                viewOffset=2000,
            )
        ]
    )[0]
    assert px['id'] == 'p_44' and px['progress'] == 0.2 and jf['id'] == 'e7' and jf['progress'] == 0.2
    legacy = {k: v for k, v in px.items() if k not in ('seriesTitle', 'episodeCode')}
    movie = {'id': 'p_53', 'title': 'Een film', 'sub': '2026 · 91 min', 'type': 'Movie', 'progress': 0.4}

    class Demo(Backend):
        @Slot()
        def home(self):
            pass

        @Slot(str, str, str, 'QVariantList')
        def previewQuality(self, key, ident, kind, copies):
            self.previewReady.emit(key, {})

        @Slot(str, 'QVariantList')
        def preparePlayWithCopies(self, ident, copies):
            self.requests.append((ident, list(copies)))

    app = QGuiApplication([])
    b = Demo(allow_display=False)
    b.catalogs = {'fixture': None}
    b.requests = []
    b.setInterfaceLanguage('nl')
    assert b.resumeTitles
    e = QQmlApplicationEngine()
    for k, v in [('hub', b), ('windowed', True), ('filmOSPlayer', None), ('airPlayReceiver', None)]:
        e.rootContext().setContextProperty(k, v)
    e.load(QUrl.fromLocalFile(str(root / 'app/qml/Main.qml')))
    w = e.rootObjects()[0]
    w.resize(1280, 720)

    def walk(item):
        yield item
        for child in item.childItems():
            yield from walk(child)

    for row in (px, jf, legacy, movie):
        b.homeLoaded.emit(
            [dict(key='resume', title='Verder kijken', items=[row]), dict(key='series', title='Series', items=[row])]
        )
        QTest.qWait(120)
        app.processEvents()
        tiles = [x for x in walk(w.contentItem()) if x.property('tileTitle') is not None]
        resume = next(x for x in tiles if x.property('seriesFirst'))
        original = resume.property('dataRow')
        if hasattr(original, 'toVariant'):
            original = original.toVariant()
        assert original['id'] == row['id'] and original['title'] == row['title']
        assert original.get('progress') == row.get('progress')
        if row['type'] == 'Episode':
            assert tuple(resume.property(k) for k in ('tileTitle', 'tileSubtitle', 'tileEpisodeCode')) == (
                'Serietitel',
                'Afleveringstitel',
                'S3 · E2',
            )
        else:
            assert resume.property('tileTitle') == 'Een film' and resume.property('tileSubtitle') == '2026 · 91 min'
    # Exercise the actual home tile entry points, not openItem() directly.
    movie = dict(movie, copies=['j_film'])
    px = dict(px, copies=['j_episode'])
    b.homeLoaded.emit([dict(key='resume', title='Verder kijken', items=[movie, px])])

    def tick():
        QTest.qWait(120)
        app.processEvents()

    def named(name):
        return next(x for x in walk(w.contentItem()) if x.objectName() == name)

    def variant(value):
        return value.toVariant() if hasattr(value, 'toVariant') else value

    def detail(row, col):
        assert w.property('mode') == 'detail'
        selected = variant(w.property('detail'))
        assert selected['id'] == row['id'] and selected['progress'] == row['progress']
        assert named('detailPlayButton').isVisible()
        assert named('detailPlayButton').property('selected')
        assert named('detailPlayButton').property('text') == ('Verder kijken' if b.resumeTitles else 'Afspelen')
        assert w.property('col') == col and not w.property('playerLoading')
        assert not w.property('playback') and not b.requests
        assert variant(w.property('trail'))[-1]['col'] == col

    def request(row, from_zero):
        tick()
        assert b.requests == [(row['id'], row['copies'])]
        assert w.property('pendingStart') == from_zero
        b.requests.clear()
        # This is a mock of Preview declining the request, not a real player.
        b.failed.emit('play', 'Preview: playback is disabled')
        tick()
        assert not w.property('playerLoading') and not w.property('playback')

    def back():
        QTest.keyClick(w, Qt.Key_Escape)
        tick()

    tick()
    assert w.property('mode') == 'home'
    QTest.keyClick(w, Qt.Key_Right)
    tick()
    assert w.property('zone') == 'content'
    QTest.keyClick(w, Qt.Key_Return)
    tick()
    detail(movie, 0)
    # Enter the explicit Resume action. Then Back restores the movie tile.
    QTest.keyClick(w, Qt.Key_Return)
    request(movie, False)
    back()
    assert (w.property('mode'), w.property('zone'), w.property('shelf'), w.property('col')) == ('home', 'content', 0, 0)

    # A pointer selection of another resume card also opens details, with
    # episode identity intact and the reusable Start from beginning action.
    tile = next(
        x
        for x in walk(w.contentItem())
        if x.property('seriesFirst') and variant(x.property('dataRow'))['id'] == px['id']
    )
    pt = tile.mapToScene(QPointF(tile.width() / 2, tile.height() / 2))
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, pt.toPoint())
    tick()
    detail(px, 1)
    QTest.keyClick(w, Qt.Key_Return)
    request(px, False)
    QTest.keyClick(w, Qt.Key_Right)
    QTest.keyClick(w, Qt.Key_Right)  # Plex watch action, then Start from beginning.
    tick()
    assert w.property('pos') == 1
    QTest.keyClick(w, Qt.Key_Return)
    request(px, True)
    back()
    assert (w.property('mode'), w.property('zone'), w.property('shelf'), w.property('col')) == ('home', 'content', 0, 1)

    # A legacy, persisted opt-out still starts at zero even if a title
    # already has progress. Opening its details does not override preferences.
    assert b.setPref('resume', False) and not b.resumeTitles
    QTest.keyClick(w, Qt.Key_Return)
    tick()
    detail(px, 1)
    QTest.keyClick(w, Qt.Key_Return)
    request(px, True)
    back()
    assert w.property('col') == 1

    b.catalogs.clear()
    b.close()
    e.deleteLater()
    app.sendPostedEvents(e, QEvent.Type.DeferredDelete)
    print(
        'PASS: resume shelf labels, movie/episode detail opening by D-pad and pointer, original progress/identity, explicit resume/restart, opt-out and focus restored.'
    )
