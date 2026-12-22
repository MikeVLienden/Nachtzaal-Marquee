"""Remote focus and pointer previews are independent, even when a grid appears under the cursor."""

import os, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
tmp = tempfile.TemporaryDirectory()
os.environ.update(
    QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=tmp.name, XDG_CACHE_HOME=tmp.name
)
from PySide6.QtCore import QEvent, QPoint, QPointF, QUrl, Qt, QTimer, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from app.main import Backend
from app.pointer import TVPointer
from app.input import Pads


def rows(t):
    return [
        dict(id='j_' + t + str(i), type=t, title=t + ' ' + str(i), sub='', overview='', poster='', backdrop='')
        for i in range(10)
    ]


home = [dict(key='films', title='Films', items=rows('Movie'))]


class Fixture(Backend):
    def __init__(self):
        super().__init__()
        self.catalogs = {'fixture': None}

    @Slot()
    def home(self):
        QTimer.singleShot(45, lambda: self.homeLoaded.emit(home))

    @Slot(str, str, str, int)
    def fetch(self, section, folder, query, start):
        QTimer.singleShot(
            45, lambda: self.content.emit(section, rows('Series' if section == 'series' else 'Movie'), folder, False)
        )


app = QGuiApplication([])
ptr = TVPointer(app)
hub = Fixture()
engine = QQmlApplicationEngine()
issues = []
engine.warnings.connect(lambda lines: issues.extend(x.toString() for x in lines))
engine.rootContext().setContextProperty('hub', hub)
engine.rootContext().setContextProperty('windowed', True)
engine.load(QUrl.fromLocalFile(str(ROOT / 'app/qml/Main.qml')))
w = engine.rootObjects()[0]
w.resize(1280, 720)
k = Qt.Key
wait = QTest.qWait


def key(which):
    QTest.keyClick(w, which)
    app.processEvents()


def mouse(x, y):
    QTest.mouseMove(w, QPoint(x, y))
    app.processEvents()


def state():
    return w.property('tab'), w.property('nav'), w.property('zone')


def walk(item):
    yield item
    for child in item.childItems():
        yield from walk(child)


def obj(name):
    v = w.property(name)
    return v.toVariant() if hasattr(v, 'toVariant') else v


def header(i, note):
    assert state() == (i, i, 'header'), (note, state())
    assert w.activeFocusItem() and w.activeFocusItem().objectName() == 'canvas', note
    selected = [
        c.property('modelData')
        for c in walk(w.contentItem())
        if c.isVisible() and c.property('highlighted') is True and isinstance(c.property('modelData'), str)
    ]
    assert selected == [['Home', 'Films', 'Series', 'Zoeken', 'Games', 'Instellingen'][i]], (note, selected)


try:
    wait(90)
    header(0, 'start')
    mouse(205, 280)
    rail = w.findChild(QQuickItem, 'tvNavRail')
    homePage = w.findChild(QQuickItem, 'homePage')
    footprint = (rail.x(), rail.width(), homePage.x(), homePage.width())
    assert rail.isVisible() and 90 <= rail.width() <= 120 and homePage.x() > rail.width()
    key(k.Key_Down)
    header(1, 'cold Films start')
    key(k.Key_Down)
    header(2, 'cold Series start')
    wait(100)
    header(2, 'late Films and Series replies; stationary cursor')
    mouse(205, 300)
    header(2, 'physical mouse hover on Series')
    assert (obj('pointerPeek') or {}).get('type') == 'Series', 'Pointer may preview without taking D-pad ownership'
    key(k.Key_Down)
    header(3, 'Zoeken')
    assert obj('pointerPeek') is None
    key(k.Key_Down)
    header(4, 'Games')
    mouse(250, 520)
    header(4, 'Games tile pointer')
    assert w.property('gamePeek') >= 0
    key(k.Key_Down)
    header(5, 'Instellingen')
    key(k.Key_Down)
    assert state() == (5, 6, 'header'), 'Afsluiten is an action, not a browsing page'
    key(k.Key_Down)
    key(k.Key_Right)
    assert state() == (5, 6, 'header')
    key(k.Key_Up)
    header(5, 'from Afsluiten')
    for _ in range(2):
        for i in range(4, -1, -1):
            key(k.Key_Up)
            wait(65)
            header(i, 'warm up')
        key(k.Key_Up)
        header(0, 'top edge')
        for i in range(1, 6):
            key(k.Key_Down)
            wait(8)
            header(i, 'fast down')
        wait(110)
        header(5, 'after callbacks')
    w.requestActivate()
    wait(50)

    class Foreground:
        active = True

    assert w.isActive(), 'Qt test window is not active'
    Pads.key(Foreground(), k.Key_Up)
    app.processEvents()
    header(4, 'SDL D-pad')
    key(k.Key_Right)
    assert state() == (4, 4, 'content') and w.property('gamePeek') == -1 and w.property('pos') == 0
    key(k.Key_Left)
    header(4, 'Games Left')
    key(k.Key_Return)
    assert state() == (4, 4, 'content')
    key(k.Key_Left)
    key(k.Key_Up)
    header(3, 'search rail')
    key(k.Key_Right)
    assert w.activeFocusItem().objectName() == 'tvSearchKeyboard'
    key(k.Key_X)
    key(k.Key_Back)
    assert w.activeFocusItem().objectName() == 'search'
    key(k.Key_Left)
    header(3, 'Search field Left after closing keyboard')
    key(k.Key_Up)
    header(2, 'Series')
    key(k.Key_Return)
    assert w.property('zone') == 'filters'
    key(k.Key_Left)
    header(2, 'Filters Left')
    key(k.Key_Escape)
    header(0, 'Back to Home')
    wait(110)
    key(k.Key_Right)
    wait(75)
    assert w.property('zone') == 'content', (
        state(),
        obj('railReturn'),
        obj('shelves'),
        w.activeFocusItem().objectName(),
        issues,
    )
    assert (rail.x(), rail.width(), homePage.x(), homePage.width()) == footprint, 'Content must not resize on focus'
    key(k.Key_Up)
    assert w.property('zone') == 'content', (
        'Up at first Home row',
        state(),
        obj('mode'),
        obj('shelves'),
        obj('shelf'),
        issues,
    )
    key(k.Key_Left)
    header(0, 'Home Left')
    key(k.Key_Right)
    assert w.property('zone') == 'content'
    assert not [
        x for x in issues if any(s in x for s in ('TypeError', 'ReferenceError', 'Binding loop', 'Unable to assign'))
    ], issues
    print('PASS fixed-width icon rail: vertical preview, Right/Left, mouse and SDL, no content resize or unsafe power.')
finally:
    w.close()
    engine.deleteLater()
    app.sendPostedEvents(engine, QEvent.DeferredDelete)
    hub.close()
    ptr.close()
    tmp.cleanup()
