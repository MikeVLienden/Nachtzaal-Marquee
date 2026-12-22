import os, sys, tempfile
from pathlib import Path
from types import SimpleNamespace

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from app.quality_preview import read_preview
from app.subtitle_choice import selection

item = {
    'title': 'Testfilm',
    'type': 'movie',
    'ratingKey': '12',
    'contentRating': 'R',
    'Genre': [{'tag': 'Mysterie'}],
    'Director': [{'tag': 'Testregisseur'}],
    'Role': [{'tag': 'Testacteur ' + str(i), 'role': 'Rol', 'thumb': 'https://example.invalid/no'} for i in range(12)],
    'Rating': [
        {'image': 'imdb', 'type': 'critic', 'value': 6.8},
        {'image': 'rottentomatoes', 'type': 'critic', 'value': 8.6},
        {'image': 'rottentomatoes', 'type': 'audience', 'value': 7.2},
    ],
    'Review': [{'author': 'Testrecensent', 'text': 'Een testtekst.'}],
    'Media': [
        {
            'width': 3840,
            'height': 2160,
            'videoCodec': 'hevc',
            'Part': [
                {
                    'Stream': [
                        {'streamType': 1, 'codec': 'hevc', 'colorTrc': 'smpte2084', 'profile': 'main 10'},
                        {
                            'streamType': 2,
                            'codec': 'dts',
                            'profile': 'ma',
                            'language': 'Engels',
                            'extendedDisplayTitle': 'Engels (DTS-HD MA 5.1)',
                            'channels': 6,
                        },
                        {
                            'streamType': 3,
                            'id': 31,
                            'index': 2,
                            'codec': 'srt',
                            'language': 'Engels',
                            'extendedDisplayTitle': 'Engels (SRT)',
                        },
                    ]
                }
            ],
        }
    ],
}
client = SimpleNamespace(detail_native=lambda rid, timeout: item)
cat = SimpleNamespace(kind='plex', c=client)
res = read_preview({'plex': cat}, ['p_12'], 'Movie')
assert res['facts']['ratings'] == {'IMDb': '6.8', 'RT critici': '86%', 'RT publiek': '72%'}
assert res['facts']['streams']['audio'] == 'Engels (DTS-HD MA 5.1)'
assert res['facts']['subtitleChoices'][0]['label'] == 'Engels (SRT)'
assert selection(item['Media'][0]['Part'][0]['Stream'], '31', [], True) == {'kind': 'internal', 'ix': 0, 'stream': 2}
assert not any(r['photo'] for r in res['facts']['cast'])
with tempfile.TemporaryDirectory() as work:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=work, XDG_CACHE_HOME=work
    )
    from PySide6.QtCore import QEvent, QPointF, QUrl, Qt, Slot
    from PySide6.QtGui import QGuiApplication, QImage, QColor
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtTest import QTest
    from app.main import Backend

    class TestBackend(Backend):
        @Slot(str, str, str, 'QVariantList')
        def previewQuality(self, key, id, kind, copies):
            if key:
                self.previewReady.emit(key, res if id == 'p_12' else {})

        @Slot(str, bool)
        def markPlexWatched(self, id, state):
            self.toggled = (id, state)
            self.watchStatusReady.emit(id, dict(played=state, progress=0.0), '')

        @Slot(str, 'QVariantList')
        def preparePlayWithCopies(self, id, copies):
            self.opened = (id, list(copies))

        @Slot(str, 'QVariantList', str, bool)
        def preparePlayWithSubtitle(self, id, copies, key, software):
            self.opened = (id, list(copies), key, software)

    app = QGuiApplication([])
    b = TestBackend(allow_display=False)
    b.opened = None
    im = QImage(200, 300, QImage.Format_RGB32)
    im.fill(QColor('#cc6633'))
    poster = Path(work) / 'poster.png'
    im.save(str(poster))
    b.setInterfaceLanguage('nl')
    assert b.interfaceLanguage == 'nl'
    e = QQmlApplicationEngine()
    e.setUiLanguage(b.interfaceLanguage)
    for k, v in [('hub', b), ('windowed', True), ('filmOSPlayer', None), ('airPlayReceiver', None)]:
        e.rootContext().setContextProperty(k, v)
    errors = []
    e.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
    e.load(QUrl.fromLocalFile(str(root / 'app/qml/Main.qml')))
    w = e.rootObjects()[0]
    w.resize(1280, 720)

    def tick(n=150):
        QTest.qWait(n)
        app.processEvents()

    row = dict(
        id='p_12',
        type='Movie',
        title='Testfilm',
        sub='2026 · 86 min',
        overview='Voorbeeld.',
        poster=QUrl.fromLocalFile(str(poster)).toString(),
        copies=['j_1'],
    )
    w.setProperty('detail', row)
    w.setProperty('mode', 'detail')
    w.setProperty('zone', 'content')
    tick(500)

    def named(name):
        return w.findChild(QQuickItem, name)

    assert named('detailPoster').isVisible() and named('detailTitle').property('text') == 'Testfilm'
    assert named('detailDirector').property('text') == 'Regie: Testregisseur'
    for name in ('detailCast', 'detailStreams', 'detailRatings', 'detailReviews'):
        assert named(name).isVisible(), name
    assert not named('detailWatchedBadge').isVisible()
    QTest.keyClick(w, Qt.Key_Right)
    tick()
    assert w.property('pos') == 3
    QTest.keyClick(w, Qt.Key_Return)
    tick()
    assert b.toggled == ('p_12', True) and named('detailWatchedBadge').isVisible()
    QTest.keyClick(w, Qt.Key_Return)
    tick()
    assert b.toggled == ('p_12', False) and not named('detailWatchedBadge').isVisible()
    QTest.keyClick(w, Qt.Key_Left)
    tick()
    assert w.property('pos') == 0
    QTest.keyClick(w, Qt.Key_Down)
    tick()
    assert w.property('pos') == 4
    QTest.keyClick(w, Qt.Key_Return)
    tick()
    assert named('filmSubtitleSheet').isVisible()
    QTest.keyClick(w, Qt.Key_Down)
    QTest.keyClick(w, Qt.Key_Down)
    QTest.keyClick(w, Qt.Key_Return)
    tick()
    assert not named('filmSubtitleSheet').isVisible()
    QTest.keyClick(w, Qt.Key_Up)
    tick()
    assert w.property('pos') == 0
    w.execute()
    tick()
    assert b.opened == ('p_12', ['j_1'], '31', False), b.opened
    w.setProperty('playerLoading', False)
    w.setProperty('detail', dict(row, id='p_13'))
    tick(500)
    for name in ('detailCast', 'detailStreams', 'detailRatings', 'detailReviews'):
        assert not named(name).isVisible(), name
    assert not errors, errors
    b.close()
    e.deleteLater()
    app.sendPostedEvents(e, QEvent.Type.DeferredDelete)
    print(
        'PASS: mouse/remote-ready watch control and verified-status badge; Plex-like poster, cast, ratings, tracks, optional reviews, TV scrolling and unchanged playback target.'
    )
