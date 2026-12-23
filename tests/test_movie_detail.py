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
    from PySide6.QtQml import QQmlApplicationEngine, QQmlProperty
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
        def walk(item):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                found = walk(child)
                if found is not None:
                    return found
            return None

        return walk(w.contentItem())

    assert named('detailPoster').isVisible() and named('detailTitle').property('text') == 'Testfilm'
    assert named('detailDirector').property('text') == 'Regie: Testregisseur'
    for name in ('detailCast', 'detailStreams', 'detailRatings', 'detailReviews'):
        assert named(name).isVisible(), name
    assert not named('detailWatchedBadge').isVisible()
    play_button = named('detailPlayButton')
    poster_item = named('detailPoster')
    poster_focus = named('detailPosterFocus')
    background = play_button.property('background')
    assert play_button.property('selected') and QQmlProperty(background, 'border.width').read() == 3
    assert QQmlProperty(background, 'border.color').read() == QColor('#ffffff')
    assert not poster_item.property('selected')
    # The poster is a separate D-pad target, one step left of Play.
    QTest.keyClick(w, Qt.Key_Left)
    tick()
    assert w.property('pos') == named('filmDetail').property('posterAction')
    assert poster_item.property('selected') and not play_button.property('selected')
    assert QQmlProperty(poster_focus, 'border.color').read() == QColor('#ffffff')
    assert QQmlProperty(poster_focus, 'border.width').read() == 3
    QTest.keyClick(w, Qt.Key_Left)
    tick()
    assert w.property('zone') == 'header'
    QTest.keyClick(w, Qt.Key_Right)
    tick()
    assert w.property('zone') == 'content' and poster_item.property('selected')
    QTest.keyClick(w, Qt.Key_Right)
    tick()
    assert w.property('pos') == 0 and play_button.property('selected') and not poster_item.property('selected')
    QTest.keyClick(w, Qt.Key_Right)
    tick()
    assert w.property('pos') == 3
    assert not play_button.property('selected') and QQmlProperty(background, 'border.width').read() == 0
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
    assert play_button.property('selected') and QQmlProperty(background, 'border.width').read() == 3

    # Activate the visible Play action through the real keyboard/remote route,
    # then confirm that the same button remains clickable by pointer.
    def assert_play_request(from_zero=False):
        tick()
        assert b.opened == ('p_12', ['j_1'], '31', False), b.opened
        assert w.property('pendingStart') == from_zero
        b.opened = None
        b.failed.emit('play', 'Preview: playback is disabled')
        tick()
        assert not w.property('playerLoading') and not w.property('playback')

    for key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select):
        QTest.keyClick(w, key)
        assert_play_request()
    QTest.keyClick(w, Qt.Key_Right)
    tick()
    assert w.property('pos') == 3
    point = play_button.mapToScene(QPointF(play_button.width() / 2, play_button.height() / 2))
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, point.toPoint())
    assert_play_request()
    assert w.property('pos') == 0 and play_button.property('selected')
    # Both independent targets activate the same resume/Play action. Test the
    # poster's overlay and outer artwork using real pointer coordinates on a
    # 4K-scaled canvas, then move focus back to the row and through all actions.
    w.setProperty('detail', dict(row, progress=0.25))
    w.resize(3840, 2160)
    tick(500)
    assert play_button.property('text') == 'Verder kijken'
    assert named('filmDetail').property('playLabel') == 'Verder kijken'
    QTest.keyClick(w, Qt.Key_Left)
    tick()
    assert poster_item.property('selected') and not play_button.property('selected')
    QTest.keyClick(w, Qt.Key_Return)
    assert_play_request()
    assert poster_item.property('selected')
    QTest.keyClick(w, Qt.Key_Right)
    tick()
    assert play_button.property('selected') and not poster_item.property('selected')
    for x, y in ((0.5, 0.5), (0.18, 0.22)):
        point = poster_item.mapToScene(QPointF(poster_item.width() * x, poster_item.height() * y))
        QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, point.toPoint())
        assert_play_request()
        assert poster_item.property('selected') and not play_button.property('selected')
    point = play_button.mapToScene(QPointF(play_button.width() / 2, play_button.height() / 2))
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, point.toPoint())
    assert_play_request()
    assert play_button.property('selected') and not poster_item.property('selected')
    for position in (3, 1, 2):
        QTest.keyClick(w, Qt.Key_Right)
        tick()
        assert w.property('pos') == position
        if position == 1:
            QTest.keyClick(w, Qt.Key_Return)
            assert_play_request(from_zero=True)
    for position in (1, 3, 0, named('filmDetail').property('posterAction')):
        QTest.keyClick(w, Qt.Key_Left)
        tick()
        assert w.property('pos') == position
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
