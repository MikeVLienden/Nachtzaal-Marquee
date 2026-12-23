"""Verify lazily-created rating visuals in actual Qt Quick poster delegates."""

import os
import unittest
from pathlib import Path

from PySide6.QtCore import QEvent, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest


def ratings(tile):
    return [
        (item.property('provider'), item.property('displayScore'))
        for item in tile.findChildren(QQuickItem)
        if item.objectName() == 'posterScore'
    ]


def row(kind, scores):
    return dict(type=kind, id='fixture', title='Fixture', scores=scores)


class TileRatingTests(unittest.TestCase):
    def test_only_eligible_badges_exist_across_row_changes(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        os.environ.setdefault('QT_QUICK_BACKEND', 'software')
        app = QGuiApplication.instance() or QGuiApplication([])
        engine = QQmlEngine()
        qml = Path(__file__).resolve().parents[1] / 'app/qml/Tile.qml'
        component = QQmlComponent(engine, QUrl.fromLocalFile(str(qml)))
        self.assertEqual(component.status(), QQmlComponent.Ready, component.errorString())
        movie = row('Movie', {'IMDb': '7.6', 'RT critici': '81%', 'RT publiek': '86%', 'Community': '9'})
        tile = component.createWithInitialProperties({'dataRow': movie, 'width': 240, 'height': 320})
        self.assertIsNotNone(tile, component.errorString())

        window = QQuickWindow()
        window.resize(320, 420)
        tile.setParentItem(window.contentItem())
        window.show()

        def settle():
            QTest.qWait(30)
            app.processEvents()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()

        def assert_badges(expected):
            settle()
            self.assertCountEqual(ratings(tile), expected)
            badge_items = [item for item in tile.findChildren(QQuickItem) if item.objectName() == 'posterScore']
            self.assertTrue(
                all(item.isVisible() and item.width() > 0 and item.height() > 0 for item in badge_items),
                [(item.property('provider'), item.isVisible(), item.width(), item.height()) for item in badge_items],
            )

        try:
            assert_badges([])
            tile.setProperty('showPosterRatings', True)
            assert_badges([('IMDb', '76%'), ('RT critici', '81%'), ('RT publiek', '86%')])
            tile.setProperty('dataRow', row('Movie', {'Critici': '75%', 'Community': '8.2'}))
            assert_badges([('Critici', '75%'), ('Community', '82%')])
            tile.setProperty('dataRow', row('Series', {'TMDb': '58%', 'IMDb': '6.3', 'RT critici': '90%'}))
            assert_badges([('TMDb', '58%'), ('IMDb', '63%')])
            tile.setProperty('dataRow', row('Series', {'TMDb': '62%', 'IMDb': '7.1'}))
            assert_badges([('TMDb', '62%'), ('IMDb', '71%')])
            tile.setProperty('dataRow', row('Episode', movie['scores']))
            assert_badges([])
            tile.setProperty('dataRow', movie)
            tile.setProperty('showPosterRatings', False)
            assert_badges([])
        finally:
            tile.deleteLater()
            settle()
            window.close()
            engine.deleteLater()
            settle()


if __name__ == '__main__':
    unittest.main()
