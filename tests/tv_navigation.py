"""Exercise production QML with deterministic fictional art; verify all four edges in rendered pixels."""

import os, sys, tempfile, time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
tmp = tempfile.TemporaryDirectory()
os.environ.update(
    QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=tmp.name, XDG_CACHE_HOME=tmp.name
)
from PySide6.QtCore import Qt, QUrl, QPointF, QPoint, QTimer, QEvent, Slot
from PySide6.QtGui import QGuiApplication, QImage, QColor, QPainter, QLinearGradient, QPen, QMouseEvent
from PySide6.QtQuick import QQuickItem
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from app.main import Backend
from app.pointer import TVPointer

app = QGuiApplication([])
pointer = TVPointer(app, 140)
NAMES = [
    'Nachtvlucht',
    'De oversteek',
    'Nova Europa',
    'Waterlijn',
    'Volle maan',
    'Veldwerk',
    'Hoge golven',
    'Ochtendlicht',
]
PAIRS = [
    ('#1e304b', '#73bdd1'),
    ('#2c283f', '#d78383'),
    ('#163845', '#d7bd85'),
    ('#1e3141', '#abddc0'),
    ('#403345', '#cf8c5a'),
    ('#19364a', '#6988c2'),
    ('#1e2b4a', '#c2a8e7'),
    ('#59494a', '#e8d0aa'),
]


def art(i):
    f = Path(tmp.name) / f'poster-{i}.png'
    w, h = 280, 390
    pix = QImage(w, h, QImage.Format_RGB32)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    a, b = PAIRS[i]
    g = QLinearGradient(0, h, w, 0)
    g.setColorAt(0, QColor(a))
    g.setColorAt(1, QColor(b))
    p.fillRect(0, 0, w, h, g)
    p.setBrush(QColor('#ffeecea1'))
    p.setPen(Qt.NoPen)
    p.drawEllipse(75 + i % 3 * 15, 50 + i % 4 * 10, 100, 100)
    for k in range(5):
        p.setPen(QPen(QColor(220, 236, 255, 90), 2))
        p.drawLine(-80, 250 + k * 12, w + 20, 50 + i * 10 + k * 20)
    p.end()
    pix.save(str(f))
    return QUrl.fromLocalFile(str(f)).toString()


images = [art(i) for i in range(len(NAMES))]


def rows(typ):
    return [
        dict(
            id=str(k),
            title=NAMES[k % 8] + (' ' + str(k // 8 + 1) if k >= 8 else ''),
            type=typ,
            sub='2026   ·   ' + ('Film' if typ == 'Movie' else 'Serie'),
            poster=images[k % 8],
            overview='Een reis door de nacht, met de stad aan je voeten.',
            backdrop='',
            progress=0.38 if k == 1 else 0,
        )
        for k in range(24)
    ]


home = [
    dict(key='films', title='Nieuw in films', items=rows('Movie')),
    dict(key='series', title='Nieuw in series', items=rows('Series')),
]


class Demo(Backend):
    def __init__(self):
        super().__init__()
        self.catalogs = {'fixture': None}

    @Slot()
    def home(self):
        QTimer.singleShot(60, lambda: self.homeLoaded.emit(home))

    @Slot(str, str, str, int)
    def fetch(self, g, who, query, start):
        self.content.emit(g, rows('Movie' if g == 'films' else 'Series'), who, False)

    @Slot(result='QVariantList')
    def genres(self):
        return ['Drama', 'Avontuur']


hub = Demo()
eng = QQmlApplicationEngine()
eng.rootContext().setContextProperty('hub', hub)
eng.rootContext().setContextProperty('windowed', True)
errors = []
eng.warnings.connect(lambda lines: errors.extend([m.toString() for m in lines]))
eng.load(QUrl.fromLocalFile(str(ROOT / 'app/qml/Main.qml')))
w = eng.rootObjects()[0]


def val(n):
    return w.property(n)


def tick(ms=35):
    QTest.qWait(ms)
    app.processEvents()


def key(k):
    QTest.keyClick(w, k)
    tick()


def vis(item):
    while item:
        if not item.isVisible():
            return False
        item = item.parentItem()
    return True


def walk(item):
    yield item
    for ch in item.childItems():
        yield from walk(ch)


def checked_image():
    objs = [x for x in walk(w.contentItem()) if x.objectName() == 'tileFocus' and vis(x)]
    rs = next(x for x in objs if x.parentItem().parentItem().property('selected'))
    img = w.grabWindow()
    ratio = img.width() / w.width()
    o = rs.mapToScene(QPointF(0, 0))
    ww = rs.width()
    hh = rs.height()
    bottom = rs.mapToScene(QPointF(ww, hh))
    assert 0 < o.x() and 0 < o.y() and bottom.x() < w.width() and bottom.y() < w.height(), (o, bottom)

    def pixels(x, y):
        at = rs.mapToScene(QPointF(x, y))
        px, py = round(at.x() * ratio), round(at.y() * ratio)
        return max(
            min((c := img.pixelColor(i, j)).red(), c.green(), c.blue())
            for i in range(px - 2, px + 3)
            for j in range(py - 2, py + 3)
        )

    levels = [pixels(ww / 2, 1.3), pixels(ww / 2, hh - 1.3), pixels(1.3, hh / 2), pixels(ww - 1.3, hh / 2)]
    assert min(levels) >= 226, (w.size(), o, ww, hh, levels)
    assert pixels(1, 1) < 197, (w.size(), 'round corner was filled in')  # outer corner is dark, not square
    return img


shots = Path(os.environ['MARQUEE_SHOTS_DIR']) if 'MARQUEE_SHOTS_DIR' in os.environ else None
if shots:
    shots.mkdir(exist_ok=True, parents=True)
for sx, sy in [(1280, 720), (1920, 1080), (3840, 2160)]:
    w.resize(sx, sy)
    w.activateTab(0)
    tick(100)
    assert val('zone') == 'header'
    # Home still receives both immediate cached & delayed server results, without taking focus.
    key(Qt.Key_Down)
    key(Qt.Key_Up)
    tick(120)
    assert val('zone') == 'header' and val('tab') == 0
    key(Qt.Key_Right)
    tick(200)
    assert val('zone') == 'content'
    checked_image()
    for _ in range(23):
        key(Qt.Key_Right)
    tick(330)
    assert val('col') == 23
    im = checked_image()
    if shots and sy == 1080:
        im.save(str(shots / 'Marquee-focus-laatste-poster.png'))
    # Same at the beginning and end of the last shelf; scroll area cannot eat the bottom.
    key(Qt.Key_Down)
    tick(340)
    checked_image()
    for _ in range(23):
        key(Qt.Key_Left)
    tick(280)
    checked_image()
    key(Qt.Key_Up)
    tick(240)
    hero = w.findChild(QQuickItem, 'homeHeroPanel')
    rails = w.findChild(QQuickItem, 'homeShelves')
    assert val('shelf') == 0 and abs(rails.property('contentY') - rails.property('originY')) < 1
    assert hero.height() >= 294 and hero.y() + hero.height() < rails.y() and hero.isVisible()
    # Films grid: first and last tile, every edge.
    w.activateTab(1)
    key(Qt.Key_Right)
    key(Qt.Key_Down)
    tick(220)
    checked_image()
    cols = val('libraryColumns')
    for _ in range((24 - 1) // cols):
        key(Qt.Key_Down)
    for _ in range(cols - 1):
        key(Qt.Key_Right)
    tick(350)
    assert val('pos') == 23
    checked_image()
    w.activateTab(5)
    key(Qt.Key_Right)
    key(Qt.Key_Down)
    key(Qt.Key_Right)
    assert val('zone') == 'settingsRows'
    initial_subtitle_policy = hub.subtitlePolicy
    key(Qt.Key_Return)
    assert hub.subtitlePolicy != initial_subtitle_policy
    key(Qt.Key_Down)
    key(Qt.Key_Return)
    assert val('infoHeading') == 'Taal en ondertitels'
    key(Qt.Key_Escape)
    assert val('zone') == 'settingsRows'
    key(Qt.Key_Left)
    key(Qt.Key_Down)
    key(Qt.Key_Right)
    tick(200)
    if shots and sy == 1080:
        w.grabWindow().save(str(shots / 'Marquee-instellingen.png'))
    w.setProperty('settingsSection', 0)
# Screen-wide cursor, using the same app-level Qt event filter installed by app.main.
assert pointer.hidden


def mouse(x, y):
    local = QPointF(x, y)
    ev = QMouseEvent(QEvent.MouseMove, local, w.mapToGlobal(local.toPoint()), Qt.NoButton, Qt.NoButton, Qt.NoModifier)
    app.sendEvent(w, ev)
    app.processEvents()


mouse(133, 105)
assert not pointer.hidden
key(Qt.Key_Left)
assert pointer.hidden
mouse(320, 130)
assert not pointer.hidden
tick(200)
assert pointer.hidden
bad = [
    msg
    for msg in errors
    if any(
        s in msg
        for s in ('ReferenceError', 'TypeError', 'is not a type', 'Unable to assign', 'Cannot assign', 'Binding loop')
    )
]
assert not bad, bad
hub.close()
pointer.close()
print(
    'OK native sidebar async/tab focus, first+last shelf/grid complete four edges and radius at 720/1080/2160, settings/actions/restore, real mouse idle + D-pad cursor.'
)
