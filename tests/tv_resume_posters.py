"""Series-first labels are visual only; provider and episode stay unchanged."""

import os, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory() as work:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=work, XDG_CACHE_HOME=work
    )
    from PySide6.QtCore import QEvent, QUrl, Slot, Qt
    from PySide6.QtGui import QGuiApplication, QImage, QColor
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtTest import QTest
    from app.main import Backend
    from app.core import rows
    from app.plex import Plex
    from app.catalog import jf_rows

    item = dict(
        Id='e7',
        Name='Afleveringstitel',
        Type='Episode',
        SeriesName='Serietitel',
        ParentIndexNumber=3,
        IndexNumber=2,
        RunTimeTicks=100,
        UserData=dict(PlaybackPositionTicks=20),
        SeriesId='series7',
        SeriesPrimaryImageTag='seriesversion',
        ImageTags={'Primary': 'episodeversion'},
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
                grandparentThumb='/library/metadata/4/thumb/1234',
                grandparentRatingKey='4',
                thumb='/library/metadata/44/thumb/5678',
            )
        ]
    )[0]
    assert px['id'] == 'p_44' and px['progress'] == 0.2 and jf['id'] == 'e7' and jf['progress'] == 0.2
    assert (
        px['seriesPosterPath'] == '/library/metadata/4/thumb/1234'
        and px['posterPath'] == '/library/metadata/44/thumb/5678'
    )
    assert jf['seriesImgId'] == 'series7' and jf['seriesPosterVersion'] == 'seriesversion' and jf['imgId'] == 'e7'
    px_fallback = Plex('http://127.0.0.1:32400').convert(
        [
            dict(
                ratingKey='44',
                title='Aflevering',
                type='episode',
                grandparentThumb='https://invalid.example/thumb',
                grandparentRatingKey='4',
            )
        ]
    )[0]
    assert px_fallback['seriesPosterPath'] == '/library/metadata/4/thumb'
    legacy = {k: v for k, v in px.items() if k not in ('seriesTitle', 'episodeCode')}
    movie = {'id': 'p_53', 'title': 'Een film', 'sub': '2026 · 91 min', 'type': 'Movie'}

    class Demo(Backend):
        @Slot()
        def home(self):
            pass

        @Slot(str, 'QVariantList')
        def preparePlayWithCopies(self, ident, copies):
            self.opened = (ident, list(copies))

    app = QGuiApplication([])
    b = Demo(allow_display=False)
    b.catalogs = {'fixture': None}
    seriesfile = Path(work) / 'series.png'
    episodefile = Path(work) / 'episode.png'
    for f, color, size in [(seriesfile, '#fb291a', (100, 150)), (episodefile, '#16cc11', (160, 90))]:
        img = QImage(*size, QImage.Format_RGB32)
        img.fill(QColor(color))
        assert img.save(str(f))
    seriesurl = QUrl.fromLocalFile(str(seriesfile)).toString()
    episodeurl = QUrl.fromLocalFile(str(episodefile)).toString()

    class Relay:
        def asset(self, path):
            return seriesurl if path == '/library/metadata/4/thumb/1234' else episodeurl if path else ''

        def url(self, kind, id, version):
            if kind == 'poster' and id == 'series7':
                assert version == 'seriesversion'
                return seriesurl
            return episodeurl if kind == 'poster' else ''

    b.relays = {'plex': Relay(), 'jellyfin': Relay()}
    assert 'seriesPoster' not in b.decorate([px])[0]
    px = b.decorate([px], resume=True)[0]
    jp = b.decorate(jf_rows([item]), resume=True)[0]
    assert px['seriesPoster'] == jp['seriesPoster'] == seriesurl
    legacy = dict(legacy, poster=episodeurl)
    movie = dict(movie, poster=seriesurl)
    bad = dict(px, seriesPoster=QUrl.fromLocalFile(str(Path(work) / 'missing.png')).toString())
    b.relays = {}
    e = QQmlApplicationEngine()
    for k, v in [('hub', b), ('windowed', True), ('filmOSPlayer', None), ('airPlayReceiver', None)]:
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

    for row in (px, jp, legacy, movie, bad):
        b.homeLoaded.emit(
            [dict(key='resume', title='Verder kijken', items=[row]), dict(key='series', title='Series', items=[row])]
        )
        QTest.qWait(120)
        app.processEvents()
        tiles = [x for x in walk(w.contentItem()) if x.property('tileTitle') is not None]
        resume = next(x for x in tiles if x.property('seriesFirst'))
        cover = next(x for x in walk(resume) if x.objectName() == 'tileArtwork')
        deadline = 0
        while not cover.isVisible() and deadline < 2000:
            QTest.qWait(20)
            deadline += 20
        assert deadline < 2000, cover.property('source')
        assert abs(cover.width() / cover.height() - 2 / 3) < 0.02
        assert cover.property('source').toString() == (seriesurl if row in (px, jp, movie) else episodeurl)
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
    b.homeLoaded.emit([dict(key='resume', title='Verder kijken', items=[px])])
    QTest.qWait(150)
    w.setProperty('zone', 'content')
    w.setProperty('shelf', 0)
    w.setProperty('col', 0)
    QTest.keyClick(w, Qt.Key_Return)
    QTest.qWait(80)
    assert w.property('mode') == 'detail' and not hasattr(b, 'opened')
    QTest.keyClick(w, Qt.Key_Return)
    QTest.qWait(80)
    assert b.opened[0] == 'p_44', b.opened
    assert not [x for x in errors if 'missing.png' not in x], errors
    b.catalogs.clear()
    b.close()
    e.deleteLater()
    app.sendPostedEvents(e, QEvent.Type.DeferredDelete)
    print('PASS: Plex, Jellyfin, cached episode data and movie labels; original episode ID/progress retained.')
