"""Check the real film filter, picker arrows and populated Qt catalogue order."""

from pathlib import Path
from types import SimpleNamespace
from PySide6.QtCore import QEvent, QPoint, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from app.catalog import filtered
from app.main import Backend
from app.plex import plex_ratings


def movie(id, title, added, year, audience, rating):
    return dict(
        id='p_' + str(id),
        title=title,
        type='Movie',
        src='plex',
        added=added,
        year=year,
        rating=rating,
        scores=plex_ratings(
            {
                'audienceRating': audience,
                'audienceRatingImage': 'rottentomatoes://rating/upright',
                'rating': rating,
                'ratingImage': 'rottentomatoes://rating/ripe',
            }
        ),
    )


films = [
    movie(1, 'Alpha', 20, 2015, 4, 10),
    movie(2, 'Beta', 30, 1990, 9, 3),
    movie(3, 'Gamma', 10, 2024, 0, 9),
    movie(4, 'Delta', 40, 2020, None, 10),
]
assert [r['title'] for r in filtered(films, 'films', sort=3)] == ['Beta', 'Alpha', 'Gamma', 'Delta']
assert [r['title'] for r in filtered(films, 'films', sort=3, descending=False)] == ['Gamma', 'Alpha', 'Beta', 'Delta']
assert [r['title'] for r in filtered(films, 'films', query='alp', sort=3)] == ['Alpha']
assert [r['title'] for r in filtered(films, 'films', sort=1)][:2] == ['Delta', 'Beta']
series = [dict(f, type='Series', id=f['id'] + '_show') for f in films]
assert [r['title'] for r in filtered(series, 'series', sort=3)] == ['Beta', 'Alpha', 'Gamma', 'Delta']

app = QGuiApplication([])
backend = Backend()
backend.setInterfaceLanguage('nl')
engine = QQmlApplicationEngine()
engine.setUiLanguage(backend.interfaceLanguage)
backend.changed.connect(
    lambda: (
        engine.setUiLanguage(backend.interfaceLanguage) if engine.uiLanguage() != backend.interfaceLanguage else None
    )
)
ctx = engine.rootContext()
for key, value in dict(hub=backend, windowed=True, filmOSPlayer=None, airPlayReceiver=None).items():
    ctx.setContextProperty(key, value)
engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[2] / 'app/qml/Main.qml')))
assert engine.rootObjects()
view = engine.rootObjects()[0]
backend.catalogs['plex'] = SimpleNamespace(snap=dict(library=films + series))
backend.relays['plex'] = SimpleNamespace(asset=lambda *_: '', close=lambda: None)
backend.changed.emit()
canvas = view.findChild(QQuickItem, 'canvas')
sheet = view.findChild(QQuickItem, 'libraryFilterSheet')


def wait_for(predicate):
    for _ in range(160):
        if predicate():
            return
        QTest.qWait(20)
    raise AssertionError('App did not reach expected state')


def expect(order, group='films'):
    model = backend.libraryModels[group]
    wait_for(lambda: [model.get(i).get('title') for i in range(model.length)] == order and not view.property('busy'))


def press(key):
    QTest.keyClick(view, key)
    QTest.qWait(30)


def sort_chip():
    grid = view.findChild(QQuickItem, 'libraryViewport')

    def find(item):
        if item.objectName() == 'libraryFilter0':
            return item
        return next((found for child in item.childItems() if (found := find(child)) is not None), None)

    return find(grid)


def open_sort():
    QTest.qWait(120)
    chip = sort_chip()
    assert chip is not None
    point = chip.mapToScene(chip.boundingRect().center())
    QTest.mouseClick(
        view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(point.x()), round(point.y()))
    )
    wait_for(sheet.isVisible)


def pick(*keys):
    for k in keys:
        press(k)
    press(Qt.Key.Key_Return)
    assert not sheet.isVisible()


# Use the actual QML entry point for the Films tab, then click the visible control.
view.activateTab(1)
expect(['Alpha', 'Beta', 'Delta', 'Gamma'])
wait_for(lambda: sort_chip() is not None)
assert sort_chip().property('text') == 'Sorteren ↑'
open_sort()
assert sheet.property('heading') == 'Sorteer titels'
assert sheet.property('options').toVariant() == ['A–Z ↑', 'Toegevoegd', 'Jaar', 'Waardering']
pick()
expect(['Gamma', 'Delta', 'Beta', 'Alpha'])
assert sort_chip().property('text') == 'Sorteren ↓'
open_sort()
assert sheet.property('options').toVariant()[0] == 'Z–A ↓'
pick()
expect(['Alpha', 'Beta', 'Delta', 'Gamma'])
open_sort()
pick(Qt.Key.Key_Down)
expect(['Delta', 'Beta', 'Alpha', 'Gamma'])
open_sort()
assert sheet.property('options').toVariant()[1] == 'Toegevoegd ↓'
pick()
expect(['Gamma', 'Alpha', 'Beta', 'Delta'])
open_sort()
pick(Qt.Key.Key_Down)
expect(['Gamma', 'Delta', 'Alpha', 'Beta'])
open_sort()
assert sheet.property('options').toVariant()[2] == 'Jaar ↓'
pick()
expect(['Beta', 'Alpha', 'Delta', 'Gamma'])
open_sort()
pick(Qt.Key.Key_Down)
expect(['Beta', 'Alpha', 'Gamma', 'Delta'])
open_sort()
assert sheet.property('options').toVariant()[3] == 'Waardering ↓'
pick()
expect(['Gamma', 'Alpha', 'Beta', 'Delta'])
view.activateTab(2)
expect(['Alpha', 'Beta', 'Delta', 'Gamma'], 'series')
assert sort_chip().property('text') == 'Sorteren ↑'
open_sort()
assert sheet.property('heading') == 'Sorteer titels'
pick()
expect(['Gamma', 'Delta', 'Beta', 'Alpha'], 'series')
open_sort()
assert sheet.property('options').toVariant()[0] == 'Z–A ↓'
pick(Qt.Key.Key_Down)
expect(['Delta', 'Beta', 'Alpha', 'Gamma'], 'series')
open_sort()
pick()
expect(['Gamma', 'Alpha', 'Beta', 'Delta'], 'series')
open_sort()
pick(Qt.Key.Key_Down)
expect(['Gamma', 'Delta', 'Alpha', 'Beta'], 'series')
open_sort()
pick()
expect(['Beta', 'Alpha', 'Delta', 'Gamma'], 'series')
open_sort()
pick(Qt.Key.Key_Down)
expect(['Beta', 'Alpha', 'Gamma', 'Delta'], 'series')
open_sort()
assert sheet.property('options').toVariant()[3] == 'Waardering ↓'
pick()
expect(['Gamma', 'Alpha', 'Beta', 'Delta'], 'series')
view.activateTab(1)
assert view.property('sortMode') == 3 and not view.property('sortDescending')
expect(['Gamma', 'Alpha', 'Beta', 'Delta'])
view.activateTab(2)
assert view.property('sortMode') == 3 and not view.property('sortDescending')
expect(['Gamma', 'Alpha', 'Beta', 'Delta'], 'series')
backend.setInterfaceLanguage('en')
assert sort_chip().property('text') == 'Sort ↑'
open_sort()
assert sheet.property('heading') == 'Sort titles'
assert sheet.property('options').toVariant() == ['A–Z', 'Date Added', 'Year', 'Rating ↑']
press(Qt.Key.Key_Escape)
assert not sheet.isVisible()
backend.close()
engine.deleteLater()
app.sendPostedEvents(engine, QEvent.Type.DeferredDelete)
print(
    'PASS: all Film and Series sort directions through real menu and catalogue; audience score, missing last, tab memory, NL/EN'
)
