"""Remote and actual pointer both reach read-only preview; second rail never leaks into hero."""

import os, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
tmp = tempfile.TemporaryDirectory()
os.environ.update(
    QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=tmp.name, XDG_CACHE_HOME=tmp.name
)
from functools import partial
from types import SimpleNamespace
from PySide6.QtCore import Qt, QUrl, QPointF, QTimer, QEvent, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from app.main import Backend
from test_quality_preview import JF, Plex

data = lambda id, ty, title: dict(
    id=id,
    type=ty,
    title=title,
    sub='Titeldetails',
    overview='Lange beschrijving. ' * 24,
    copies=(['j_film', 'p_film'] if id == 'j_film' else [id]),
)
rails = [
    dict(
        key='resume',
        title='Verder kijken',
        items=[data('j_ep', 'Episode', 'Eerste aflevering'), data('j_film', 'Movie', 'Film')],
    ),
    dict(
        key='films',
        title='Films',
        items=[data('j_unknown', 'Movie', 'Eerstvolgende film'), data('j_film', 'Movie', 'Tweede film')],
    ),
    dict(key='series', title='Series', items=[data('j_show', 'Series', 'Een serie')]),
]


class Demo(Backend):
    def __init__(self):
        super().__init__()
        self.c = JF()
        self.catalogs = {
            'jellyfin': SimpleNamespace(kind='jellyfin', c=self.c),
            'plex': SimpleNamespace(kind='plex', c=Plex()),
        }

    @Slot()
    def home(self):
        QTimer.singleShot(25, lambda: self.homeLoaded.emit(rails))

    @Slot(str, str, str, int)
    def fetch(self, g, who, query, start):
        self.content.emit(g, [data('j_show', 'Series', 'Een serie')], who, False)


app = QGuiApplication([])
hub = Demo()
eng = QQmlApplicationEngine()
eng.rootContext().setContextProperty('hub', hub)
eng.rootContext().setContextProperty('windowed', True)
issues = []
eng.warnings.connect(lambda lines: issues.extend(x.toString() for x in lines))
eng.load(QUrl.fromLocalFile(str(ROOT / 'app/qml/Main.qml')))
w = eng.rootObjects()[0]
w.resize(1280, 720)


def wait(ms=90):
    QTest.qWait(ms)
    app.processEvents()


def val(n):
    v = w.property(n)
    return v.toVariant() if hasattr(v, 'toVariant') else v


def key(k):
    QTest.keyClick(w, k)
    wait(20)


def walk(it):
    yield it
    for ch in it.childItems():
        yield from walk(ch)


def named(n):
    return next(i for i in walk(w.contentItem()) if i.objectName() == n)


try:
    wait(100)
    assert val('zone') == 'header'
    key(Qt.Key_Right)
    wait(400)
    assert 'HDR10' in val('previewData')['labels'][0]
    key(Qt.Key_Right)
    key(Qt.Key_Left)
    key(Qt.Key_Right)
    wait(450)
    assert val('previewData')['labels'] == ['4K · HDR10 · Dolby Digital+ 5.1 / AAC stereo', '1080p · AAC stereo']
    assert hub.c.calls.count('film') == 1, hub.c.calls
    key(Qt.Key_Down)
    wait(430)
    rail = named('homeShelves')
    hero = named('homeHeroPanel')
    current = rail.property('currentItem')
    assert current and current.mapToScene(QPointF(0, 0)).y() >= hero.mapToScene(QPointF(0, hero.height())).y()
    assert abs(current.y() - rail.property('contentY')) < 2, (current.y(), rail.property('contentY'))
    # Hover a DIFFERENT tile, don't click. Unknown metadata must not inherit previous badges.
    found = next(
        i
        for i in walk(current)
        if i.metaObject().indexOfProperty('dataRow') >= 0 and i.property('dataRow')['id'] == 'j_unknown'
    )
    xy = found.mapToScene(QPointF(found.width() / 2, found.height() / 2)).toPoint()
    QTest.mouseMove(w, xy)
    wait(500)
    assert val('col') == 0, (val('col'), xy)
    assert val('previewData') == {'scope': 'Kwaliteit niet vermeld', 'labels': []}, val('previewData')
    key(Qt.Key_Down)
    wait(470)
    assert val('previewData')['scope'] == 'Voorbeeld S1 · E2'
    assert not [s for s in issues if ('TypeError' in s or 'ReferenceError' in s or 'SyntaxError' in s)], issues
    print(
        'PASS focus, hover without click, rapid D-pad, cache, source variants, per-episode series label and clipped rail.'
    )
finally:
    w.close()
    eng.deleteLater()
    app.sendPostedEvents(eng, QEvent.DeferredDelete)
    hub.close()
    tmp.cleanup()
