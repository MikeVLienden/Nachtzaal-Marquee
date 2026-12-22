"""Synthetic search test, optionally in the actual KDE session. Never reads a real profile."""

import os, sys, tempfile
from pathlib import Path

ROOT = Path(os.environ.get('MARQUEE_QA_SOURCE', Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT))
tmp = tempfile.TemporaryDirectory()
os.environ.update(XDG_CONFIG_HOME=tmp.name, XDG_CACHE_HOME=tmp.name)
physical = os.environ.get('MARQUEE_PHYSICAL_TEST') == '1'
if not physical:
    os.environ.update(QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software')
from PySide6.QtCore import Qt, QEvent, QUrl, QObject, QTimer, Slot
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from app.main import Backend
from app.input import Pads


class Library(Backend):
    def __init__(self):
        super().__init__()
        self.catalogs = {'fixture': None}
        self.queries = []

    @Slot()
    def home(self):
        self.homeLoaded.emit([])

    @Slot(str, str, str, int)
    def fetch(self, section, folder, query, start):
        if section == 'search':
            self.queries.append(query)
        rows = (
            [dict(id='fixture1', type='Movie', title='Westworld', overview='Testcatalogus.', poster='', backdrop='')]
            if query.casefold() == 'westworld'
            else []
        )
        QTimer.singleShot(15, lambda: self.content.emit(section, rows, folder, False))


app = QGuiApplication([])
backend = Library()
engine = QQmlApplicationEngine()
warnings = []
engine.warnings.connect(lambda lines: warnings.extend(m.toString() for m in lines))
engine.rootContext().setContextProperty('hub', backend)
engine.rootContext().setContextProperty('windowed', not physical)
engine.load(QUrl.fromLocalFile(str(ROOT / 'app/qml/Main.qml')))
w = engine.rootObjects()[0]
board = w.findChild(QQuickItem, 'tvSearchKeyboard')
field = w.findChild(QQuickItem, 'search')
K = Qt.Key


def key(k):
    QTest.keyClick(w, k)
    QTest.qWait(20)


def held(k):
    QGuiApplication.sendEvent(w, QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier, '', True, 1))
    app.processEvents()


def active(item):
    return w.activeFocusItem() == item


class Foreground:
    active = True


def active_key(r, c):
    assert (board.property('rowIndex'), board.property('columnIndex')) == (r, c), (
        r,
        c,
        board.property('rowIndex'),
        board.property('columnIndex'),
        app.focusWindow() == w,
        w.isActive(),
        warnings,
    )
    assert active(board) and board.isVisible() and not app.inputMethod().isVisible()


try:
    for _ in range(75):
        if w.isActive():
            break
        QTest.qWait(20)
    assert w.isActive()
    for _ in range(3):
        key(K.Key_Down)
    assert w.property('tab') == 3 and not board.isVisible(), 'Hovering the rail must not pop a keyboard'
    key(K.Key_Right)
    active_key(0, 0)
    for _ in range(50):
        if app.focusWindow() == w and w.isActive():
            break
        QTest.qWait(20)
    assert app.focusWindow() == w and w.isActive(), 'A TV input must have the active Wayland app window'
    Pads.key(Foreground(), K.Key_Down)
    QTest.qWait(90)
    active_key(1, 0)
    key(K.Key_Return)
    assert field.property('text') == 'a'
    held(K.Key_Return)
    assert field.property('text') == 'a'
    key(K.Key_Back)
    held(K.Key_Back)
    assert active(field) and not board.isVisible() and w.property('zone') == 'input' and field.property('text') == 'a'
    key(K.Key_Return)
    active_key(0, 0)
    for _ in range(3):
        key(K.Key_Down)
    active_key(3, 0)
    key(K.Key_Return)
    active_key(0, 0)
    assert board.property('symbols')
    key(K.Key_Return)
    assert field.property('text') == 'a1'
    for _ in range(3):
        key(K.Key_Down)
    for _ in range(2):
        key(K.Key_Right)
    active_key(3, 2)
    key(K.Key_Return)
    key(K.Key_Return)
    assert not field.property('text')
    key(K.Key_Backspace)
    held(K.Key_Backspace)
    assert active(field) and not board.isVisible()
    key(K.Key_X)
    assert active(board) and field.property('text').casefold() == 'x'
    key(K.Key_Backspace)
    assert active(board) and not field.property('text')
    for c in 'westworld':
        key(ord(c.upper()))
    assert field.property('text').casefold() == 'westworld' and active(board)
    if os.environ.get('MARQUEE_SHOTS_DIR'):
        f = Path(os.environ['MARQUEE_SHOTS_DIR'])
        f.mkdir(parents=True, exist_ok=True)
        assert w.grabWindow().save(str(f / 'Marquee-tv-search-keyboard.png'))
    # Use only the remote's arrows and OK to select the Search button.
    for _ in range(3):
        key(K.Key_Down)
    for _ in range(3):
        key(K.Key_Right)
    active_key(3, 3)
    key(K.Key_Return)
    QTest.qWait(120)
    assert (
        not board.isVisible()
        and w.property('zone') == 'content'
        and [q.casefold() for q in backend.queries] == ['westworld']
    ), (board.isVisible(), w.property('zone'), backend.queries, warnings)
    key(K.Key_Up)
    assert active(field) and not board.isVisible()
    key(K.Key_Return)
    active_key(0, 0)
    key(K.Key_Home)
    assert w.property('tab') == 0 and not board.isVisible()
    assert backend.receiver.Search('Westworld')
    QTest.qWait(120)
    assert w.property('tab') == 3 and w.property('zone') == 'content' and not board.isVisible()
    assert (
        len(backend.queries) == 2 and backend.queries[0].casefold() == 'westworld' and backend.queries[1] == 'Westworld'
    ), backend.queries
    assert not [
        m for m in warnings if any(x in m for x in ('TypeError', 'ReferenceError', 'Unable to assign', 'Binding loop'))
    ], warnings
    if physical:
        assert (w.width(), w.height()) == (3840, 2160), (w.width(), w.height())
    print(
        'PASS TV search keyboard: first key focus; D-pad/SDL, held OK/Back, reopen, numeric layout, hardware typing, submit, Home and voice.',
        flush=True,
    )
finally:
    w.close()
    engine.deleteLater()
    app.sendPostedEvents(engine, QEvent.DeferredDelete)
    backend.close()
    tmp.cleanup()
