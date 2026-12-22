"""Series-first labels are visual only; provider and episode stay unchanged."""

import os, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory() as work:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=work, XDG_CACHE_HOME=work
    )
    from PySide6.QtCore import QEvent, QUrl, Slot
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
    movie = {'id': 'p_53', 'title': 'Een film', 'sub': '2026 · 91 min', 'type': 'Movie'}

    class Demo(Backend):
        @Slot()
        def home(self):
            pass

    app = QGuiApplication([])
    b = Demo(allow_display=False)
    b.catalogs = {'fixture': None}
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
    b.catalogs.clear()
    b.close()
    e.deleteLater()
    app.sendPostedEvents(e, QEvent.Type.DeferredDelete)
    print('PASS: Plex, Jellyfin, cached episode data and movie labels; original episode ID/progress retained.')
