"""Remote-only full-shell QA with fictional devices/media. No account, external app or hardware touched."""

import os, sys, time, tempfile, statistics
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
tmp = tempfile.TemporaryDirectory()
os.environ.update(
    QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=tmp.name, XDG_CACHE_HOME=tmp.name
)
from PySide6.QtCore import Qt, QUrl, QObject, QTimer, QPointF, Slot, QEvent
from PySide6.QtGui import QGuiApplication, QColor, QImage, QPainter, QLinearGradient, QPen
from PySide6.QtQuick import QQuickItem
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from app.main import Backend

app = QGuiApplication([])
E = Qt.Key
ok = E.Key_Return
back = E.Key_Back
down = E.Key_Down
up = E.Key_Up
right = E.Key_Right
left = E.Key_Left
names = [
    'De nachtbrug',
    'Maanlicht',
    'De laatste oversteek',
    'Ochtend in de polder',
    'Tegenlicht',
    'Het achtste seizoen',
]
arts = []
for i, c in enumerate(('#7f6dce', '#44819a', '#c27f59', '#8a986e', '#c87679', '#687bac')):
    f = Path(tmp.name) / f'cover-{i}.png'
    im = QImage(280, 390, QImage.Format_RGB32)
    p = QPainter(im)
    g = QLinearGradient(0, 390, 230, 0)
    g.setColorAt(0, QColor('#172136'))
    g.setColorAt(1, QColor(c))
    p.fillRect(im.rect(), g)
    p.setBrush(QColor('#edcf9f'))
    p.setPen(Qt.NoPen)
    p.drawEllipse(75 + i * 5, 60, 78, 78)
    for n in range(6):
        p.setPen(QPen(QColor(c), 3))
        p.drawLine(0, 215 + n * 15, 280, 160 + n * 18)
    p.end()
    im.save(str(f))
    arts.append(QUrl.fromLocalFile(str(f)).toString())


def row(i, t='Movie'):
    return dict(
        id=t + str(i),
        type=t,
        title=names[i % 6],
        sub='2026 · Bibliotheek',
        poster=arts[i % 6],
        backdrop='',
        overview='De lichten van de stad verdwijnen achter de horizon.',
        progress=0,
    )


controllers = [
    dict(id=str(i), name='Controller ' + str(i), connected=False, paired=True, battery='82%') for i in range(10)
]


class Demo(Backend):
    def __init__(self):
        super().__init__()
        self.catalogs = {'fixture': None}
        self.calls = []

    @Slot()
    def home(self):
        QTimer.singleShot(
            5,
            lambda: self.homeLoaded.emit(
                [dict(key='films', title='Nieuw in je bibliotheek', items=[row(i) for i in range(12)])]
            ),
        )

    @Slot(str, str, str, int)
    def fetch(self, g, who, query, start):
        data = [row(i, 'Series' if g == 'series' else 'Movie') for i in range(start, start + 8)]
        QTimer.singleShot(5, lambda: self.content.emit(g, data, who, False))

    @Slot(bool)
    def controllersList(self, scan):
        self.padsLoaded.emit(controllers)

    @Slot(str, str)
    def controllerAction(self, op, id):
        self.calls.append(('controller', op, id))
        self.padsLoaded.emit(controllers)

    @Slot()
    def startPlexPin(self):
        self.pairCode.emit('Plex', 'TEST')

    @Slot(str)
    def quickConnect(self, url):
        self.calls.append(('quick',))
        self.pairCode.emit('Jellyfin', '012345')

    @Slot(str, str, str)
    def login(self, url, username, password):
        self.calls.append(('login',))
        self.failed.emit('login', 'Test: controleer je gegevens.')

    @Slot(str, str)
    def plexLogin(self, url, token):
        self.calls.append(('plex',))
        self.failed.emit('login', 'Test: server niet beschikbaar.')

    @Slot(int)
    def choosePlex(self, i):
        self.calls.append(('select', i))
        self.signedIn.emit()

    @Slot(result='QVariantList')
    def genres(self):
        return ['Drama', 'Animatie', 'Avontuur']


b = Demo()
engine = QQmlApplicationEngine()
engine.rootContext().setContextProperty('hub', b)
engine.rootContext().setContextProperty('windowed', True)
warnings = []
engine.warnings.connect(lambda lines: warnings.extend([m.toString() for m in lines]))
engine.load(QUrl.fromLocalFile(str(ROOT / 'app/qml/Main.qml')))
w = engine.rootObjects()[0]
delays = []


def v(k):
    x = w.property(k)
    return x.toVariant() if hasattr(x, 'toVariant') else x


def tick(ms=0):
    if ms:
        QTest.qWait(ms)
    app.processEvents()


def k(key, n=1):
    for _ in range(n):
        t = time.perf_counter()
        QTest.keyClick(w, key)
        tick()
        delays.append((time.perf_counter() - t) * 1000)


def go(i):
    k(E.Key_Home)
    for j in range(i):
        k(down)
    tick(25)
    assert (v('zone'), v('tab')) == ('header', i)


def eq(x, y):
    TestCase().assertEqual(x, y)


def item(name):
    return w.findChild(QQuickItem, name)


def shot(name):
    if not os.environ.get('MARQUEE_SHOTS_DIR'):
        return
    d = Path(os.environ['MARQUEE_SHOTS_DIR'])
    d.mkdir(exist_ok=True, parents=True)
    im = w.grabWindow()
    assert (im.width(), im.height()) == (w.width(), w.height())
    assert im.save(str(d / f'{name}-{w.width()}x{w.height()}.png'))


def navigateSettings():
    go(5)
    k(right)
    while v('settingsSection') > 0:
        k(up)
    k(right)
    eq((v('zone'), v('pos')), ('settingsRows', 0))


def moveRow(at):
    while v('pos') > at:
        k(up)
    while v('pos') < at:
        k(down)


def main():
    for x, y in [(1280, 720), (1920, 1080), (3840, 2160), (1280, 800), (1024, 768), (720, 405)]:
        w.resize(x, y)
        tick(30)
        go(0)
        shot('01-home')
        go(1)
        k(right)
        k(ok)
        eq(w.activeFocusItem().property('heading'), 'Sorteer titels')
        k(down)
        k(ok)
        tick(20)
        eq(v('sortMode'), 1)
        k(down)
        k(right, 4)
        eq(v('pos'), 4)
        k(down)
        assert (v('zone'), v('pos')) == ('content', 7), ('Short last row skipped', v('zone'), v('pos'))
        k(down)
        eq((v('zone'), v('pos')), ('content', 7))
        k(ok)
        eq(v('mode'), 'detail')
        shot('02-detail')
        k(back)
        eq((v('mode'), v('pos')), ('grid', 7))
        shot('03-films')
        go(2)
        k(right)
        k(down)
        shot('04-series')
        go(3)
        k(right)
        eq(w.activeFocusItem().objectName(), 'tvSearchKeyboard')
        QTest.keyClick(w, E.Key_A)
        k(ok)
        tick(20)
        eq(v('zone'), 'content')
        shot('05-search')
        go(4)
        k(right)
        k(right, 3)
        shot('06-games')
        k(ok)
        eq(v('mode'), 'pads')
        k(down, 9)
        eq(v('pos'), 9)
        tick(25)
        devices = item('deviceChoices')
        chosen = devices.property('currentItem')
        at = chosen.mapToItem(devices, QPointF(0, 0))
        assert at.y() >= -0.5 and at.y() + chosen.height() <= devices.height() + 0.5, (at, devices.height())
        shot('07-controllers')
        k(ok)
        eq(v('mode'), 'padDetail')
        k(down)
        k(ok)
        eq(w.activeFocusItem().property('dialogTitle'), 'Deze controller vergeten?')
        k(back)
        shot('08-controller-detail')
        k(back)
        eq((v('mode'), v('pos')), ('pads', 9))
        k(back)
        eq((v('tab'), v('pos')), (4, 3))
        navigateSettings()
        shot('09-settings')
        k(ok)
        eq(v('mode'), 'login')
        eq(w.activeFocusItem().objectName(), 'serverAddress')
        k(down)
        eq(w.activeFocusItem().objectName(), 'username')
        k(down)
        eq(w.activeFocusItem().objectName(), 'password')
        k(down)
        eq(w.activeFocusItem().property('text'), 'Inloggen')
        k(right)
        eq(w.activeFocusItem().property('text'), 'Quick Connect')
        k(right)
        eq(w.activeFocusItem().property('text'), 'Terug')
        k(left)
        eq(w.activeFocusItem().property('text'), 'Quick Connect')
        k(ok)
        eq(v('mode'), 'pair')
        eq(v('codeLabel'), '012345')
        shot('10-pair')
        k(back)
        eq((v('mode'), v('zone'), v('pos')), ('settings', 'settingsRows', 0))
        k(ok)
        w.findChild(QObject, 'serverAddress').setProperty('text', 'https://fixture.invalid')
        k(down, 2)
        k(ok)
        eq(b.calls[-1], ('login',))
        eq(v('busy'), False)
        shot('11-login')
        k(back)
        eq((v('zone'), v('pos')), ('settingsRows', 0))
        moveRow(1)
        k(ok)
        eq((v('mode'), v('codeLabel')), ('pair', 'TEST'))
        b.plexChoices.emit(['Woonkamer', 'Mediakast'])
        tick()
        eq(v('mode'), 'plexchoice')
        k(down)
        shot('12-plex-choice')
        k(ok)
        eq(b.calls[-1], ('select', 1))
        navigateSettings()
        moveRow(4)
        k(ok)
        eq(v('mode'), 'plexlogin')
        k(down, 2)
        eq(w.activeFocusItem().property('text'), 'Verbinden')
        k(down)
        eq(w.activeFocusItem().property('text'), 'Koppelen met een code')
        k(down)
        eq(w.activeFocusItem().property('text'), 'Terug')
        k(up, 2)
        eq(w.activeFocusItem().property('text'), 'Verbinden')
        k(ok)
        eq(b.calls[-1], ('plex',))
        shot('13-plex-login')
        k(back)
        eq((v('mode'), v('zone'), v('pos')), ('settings', 'settingsRows', 4))
        for section in range(5):
            k(left)
            k(down) if section else None
            k(right)
            eq(v('settingsSection'), section)
            eq(v('zone'), 'settingsRows')
            eq(item('settingsMarqueeWordmark').isVisible(), section == 4)
            shot('14-settings-' + str(section))
        eq([r[1] for r in v('settingSections')[4]['rows']], ['Over deze versie', 'Nachtzaal afsluiten'])
        k(ok)
        eq(w.activeFocusItem().property('dialogTitle'), 'Nachtzaal')
        shot('15-about')
        k(back)
        moveRow(1)
        k(down)
        eq(v('pos'), 1)
        k(ok)
        eq(w.activeFocusItem().property('dialogTitle'), 'Nachtzaal afsluiten?')
        k(back)
        print(f'PASS full shell {x}x{y}', flush=True)
    # A missing server must not retain an old account's shelf or wait forever for a search.
    b.catalogs.clear()
    b.changed.emit()
    go(0)
    eq(v('shelves'), [])
    go(3)
    k(right)
    eq(v('zone'), 'empty')
    eq(v('providerIndex'), 0)
    k(right)
    eq(v('providerIndex'), 1)
    k(ok)
    eq((v('mode'), w.activeFocusItem().objectName()), ('login', 'serverAddress'))
    k(back)
    eq((v('mode'), v('zone'), v('busy')), ('search', 'empty', False))
    print('PASS disconnected home/search → link account → back, no stale shelf or spinner')
    bad = [
        q
        for q in warnings
        if any(e in q for e in ('ReferenceError', 'TypeError', 'Unable to assign', 'Binding loop', 'Cannot assign'))
    ]
    assert not bad, bad
    print(
        f'{len(delays)} remote input dispatch+event-drain samples (headless, not HDMI latency). Median={statistics.median(delays):.2f}ms; p95={sorted(delays)[int(0.95 * len(delays))]:.2f}ms'
    )


try:
    main()
finally:
    engine.deleteLater()
    app.sendPostedEvents(engine, QEvent.Type.DeferredDelete)
    b.close()
