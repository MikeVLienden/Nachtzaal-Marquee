"""End-to-end browsing with real QML, real merge/filter/backend model and synthetic servers only."""

import os, sys, time, tempfile
from pathlib import Path
from types import SimpleNamespace

T = tempfile.TemporaryDirectory()
os.environ.update(
    QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=T.name, XDG_CACHE_HOME=T.name
)
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PySide6.QtCore import Qt, QUrl, QEvent, QPoint, QPointF, Slot
from PySide6.QtGui import QGuiApplication, QWheelEvent
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from app.main import Backend


class FakeRelay:
    def url(self, *a):
        return ''

    def asset(self, *a):
        return ''

    def close(self):
        pass


def media(src, i, t='Movie'):
    return dict(
        id=('p_' if src == 'plex' else 'j_') + str(i),
        type=t,
        title=f'Titel {i:04}',
        imgId=str(i),
        backdropId=str(i),
        src=src,
        sub='Fixture',
        rating=8,
        year=2020,
        added=i,
        played=i % 2 == 0,
        genres=['Drama' if i % 3 == 0 else 'Sciencefiction'],
        guids=['fixture://' + str(i)],
    )


class Demo(Backend):
    def __init__(self):
        super().__init__()
        self.hits = 0
        self.catalogs = {
            'jellyfin': SimpleNamespace(
                snap={
                    'library': [media('jellyfin', i) for i in range(1600)]
                    + [media('jellyfin', i, 'Series') for i in range(5000, 5140)]
                }
            ),
            'plex': SimpleNamespace(snap={'library': [media('plex', i) for i in range(1300, 2200)]}),
        }
        self.relays = {k: FakeRelay() for k in self.catalogs}

    @Slot()
    def home(self):
        self.homeLoaded.emit([])

    def decorate(self, rows):
        self.hits += len(rows)
        return super().decorate(rows)

    @Slot(str, str, str, 'QVariantList')
    def previewQuality(self, *args):
        pass


app = QGuiApplication([])
b = Demo()
e = QQmlApplicationEngine()
issues = []
e.warnings.connect(lambda lines: issues.extend(m.toString() for m in lines))
e.rootContext().setContextProperty('hub', b)
e.rootContext().setContextProperty('windowed', True)
e.load(QUrl.fromLocalFile(str(ROOT / 'app/qml/Main.qml')))
w = e.rootObjects()[0]
K = Qt.Key


def key(k):
    QTest.keyClick(w, k)
    QTest.qWait(5)


def wait(f):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        app.processEvents()
        if f():
            return
        QTest.qWait(12)
    raise AssertionError((w.property('mode'), w.property('zone'), issues))


def visual(i):
    yield i
    for c in i.childItems():
        yield from visual(c)


def named(name):
    return next(i for i in visual(w.contentItem()) if i.objectName() == name)


def prop(obj, k):
    v = obj.property(k)
    return v.toVariant() if hasattr(v, 'toVariant') else v


def shot(tag):
    if os.getenv('MARQUEE_LIBRARY_SHOTS'):
        d = Path(os.environ['MARQUEE_LIBRARY_SHOTS'])
        d.mkdir(parents=True, exist_ok=True)
        assert w.grabWindow().save(str(d / f'{tag}-{w.width()}x{w.height()}.png'))


try:
    grid = named('libraryViewport')
    for width, height in [(1280, 720), (3840, 2160), (1024, 768), (720, 405)]:
        key(K.Key_Home)
        w.resize(width, height)
        QTest.qWait(25)
        key(K.Key_Down)
        wait(lambda: grid.property('count') == 2200 and not w.property('busy'))
        assert w.property('zone') == 'header' and grid.property('atYBeginning')
        rows = b.libraryModels['films']
        assert len(rows._recent) <= 96 and b.hits < 350, 'model decorated the full collection'
        assert [row['title'] for row in rows._rows] == [f'Titel {i:04}' for i in range(2200)]
        assert set(rows.get(1420)['copies']) == {'p_1420', 'j_1420'}
        assert rows.get(2199)['id'] == 'p_2199'
        assert len([i for i in visual(grid) if i.objectName() == 'libraryPoster']) < 50
        shot('begin')
        # Wheel crosses the scrollable filter header, without taking tab/remote focus.
        if (width, height) == (1280, 720):
            QTest.qWait(50)
            xy = grid.mapToScene(QPointF(180, 240))
            oldY = grid.property('contentY')
            ev = QWheelEvent(
                xy,
                QPointF(w.mapToGlobal(xy.toPoint())),
                QPoint(),
                QPoint(0, -720),
                Qt.NoButton,
                Qt.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            app.sendEvent(w, ev)
            wait(lambda: grid.property('contentY') > oldY + 5)
            assert w.property('zone') == 'header'
        key(K.Key_Right)
        wait(lambda: grid.property('atYBeginning'))
        assert w.property('zone') == 'filters'
        key(K.Key_Down)
        assert w.property('zone') == 'content'
        for _ in range(14):
            key(K.Key_Down)
        assert w.property('pos') == 70
        filters = named('libraryFilters')
        assert filters.mapToScene(QPointF(0, filters.height())).y() < grid.mapToScene(QPointF(0, 0)).y(), (
            'filters did not scroll away'
        )
        cards = [i for i in visual(grid) if i.objectName() == 'libraryPoster' and i.property('selected')]
        assert len(cards) == 1 and prop(cards[0], 'dataRow')['id'] == 'j_70'
        top = cards[0].mapToScene(QPointF(0, 0)).y()
        bottom = cards[0].mapToScene(QPointF(0, cards[0].height())).y()
        assert (
            grid.mapToScene(QPointF(0, 0)).y() - 1 <= top < bottom <= grid.mapToScene(QPointF(0, grid.height())).y() + 1
        )
        shot('scroll')
        key(K.Key_Return)
        assert w.property('mode') == 'detail'
        key(K.Key_Back)
        wait(lambda: w.property('pos') == 70 and grid.property('contentY') > 100)
        key(K.Key_Back)
        wait(lambda: grid.property('atYBeginning'))
        assert w.property('zone') == 'filters'
        key(K.Key_Back)
        assert w.property('zone') == 'header'
        key(K.Key_Down)
        wait(lambda: grid.property('count') == 140)
        assert b.libraryModels['series'].get(139)['type'] == 'Series' and w.property('zone') == 'header'
        # Real status filter: select "Onbekeken". All 70 results must be odd-numbered.
        key(K.Key_Right)
        key(K.Key_Right)
        key(K.Key_Return)
        QTest.qWait(30)
        key(K.Key_Down)
        key(K.Key_Return)
        wait(lambda: grid.property('count') == 70)
        assert all(not x['played'] for x in b.libraryModels['series']._rows)
        assert w.property('zone') == 'filters'
        # Changing accounts invalidates retained catalogue metadata.
        b.epoch += 1
        b.changed.emit()
        assert b.libraryModels['films'].length == b.libraryModels['series'].length == 0
        b.hits = 0
        print(
            'PASS 2200 merged films, 140 series, full filtering, virtual poster count, D-pad jump and return',
            width,
            height,
            flush=True,
        )
    bad = [
        i
        for i in issues
        if any(
            x in i
            for x in ('TypeError', 'ReferenceError', 'Cannot', 'is not defined', 'Unable to assign', 'Binding loop')
        )
    ]
    assert not bad, bad
finally:
    e.deleteLater()
    app.sendPostedEvents(e, QEvent.DeferredDelete)
    b.close()
    T.cleanup()
