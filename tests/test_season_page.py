"""Standalone season view fixture; no service logins, no real artwork."""

from pathlib import Path
import tempfile

from PySide6.QtCore import QUrl, Qt, QPoint
from PySide6.QtGui import QGuiApplication, QImage, QColor
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest


def main():
    app = QGuiApplication([])
    with tempfile.TemporaryDirectory() as work:
        path = Path(work)
        for name, size, color in [
            ('poster', (240, 360), '#5f1931'),
            ('episode', (640, 360), '#26424d'),
            ('portrait', (192, 192), '#527369'),
        ]:
            pic = QImage(*size, QImage.Format.Format_ARGB32)
            pic.fill(QColor(color))
            assert pic.save(str(path / (name + '.png')))
        engine = QQmlApplicationEngine()

        def url(name):
            return QUrl.fromLocalFile(str(path / (name + '.png'))).toString()

        engine.rootContext().setContextProperty(
            'fixtureMetadata',
            {
                'seriesTitle': 'Fixture Show',
                'seasonTitle': 'Season 1',
                'overview': 'A fictional show with a fictional plot.',
                'poster': url('poster'),
                'cast': [
                    {'actorId': str(i), 'photo': url('portrait'), 'name': f'Actor {i}', 'role': f'Role {i}'}
                    for i in range(20)
                ],
            },
        )
        engine.rootContext().setContextProperty(
            'fixtureEpisodes',
            [
                {
                    'title': f'Episode {i + 1}',
                    'type': 'Episode',
                    'episodeCode': f'S1 E{i + 1}',
                    'poster': url('episode'),
                    'episodeThumb': url('episode'),
                    'played': i == 0,
                    'progress': 0.4 if i == 1 else 0,
                }
                for i in range(200)
            ],
        )
        warnings = []
        engine.warnings.connect(lambda lines: warnings.extend(x.toString() for x in lines))
        qml = """
import QtQuick
import QtQuick.Window
Window {
    id: win
    visible: true
    width: 1280
    height: 720
    color: "#0a0a0b"
    property int picked: -1
    property int person: -1
    property bool played: false
    SeasonPage {
        id: season
        objectName: "season"
        anchors.fill: parent
        record: ({title:"Season 1"})
        metadata: fixtureMetadata
        episodes: fixtureEpisodes
        currentEpisode: 0
        currentCast: 0
        focusSection: "play"
        onEpisodePicked: index => win.picked = index
        onCastPicked: index => win.person = index
        onPlayRequested: win.played = true
    }
}
"""
        engine.loadData(
            qml.encode(), QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/SeasonFixture.qml'))
        )
        assert engine.rootObjects(), warnings
        win = engine.rootObjects()[0]

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def named(name):
            return [x for x in walk(win.contentItem()) if x.objectName() == name]

        def click(item):
            p = item.mapToScene(item.boundingRect().center())
            QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(round(p.x()), round(p.y())))
            QTest.qWait(80)

        for w, h in [(1280, 720), (3840, 2160)]:
            win.resize(w, h)
            QTest.qWait(300)
            page = named('season')[0]
            assert page.property('episodeColumns') in (3, 4)
            page.setProperty('focusSection', 'play')
            QTest.qWait(100)
            assert named('seasonPlay')
            QTest.qWait(100)
            click(named('seasonPlay')[0])
            assert win.property('played')
            page.setProperty('focusSection', 'cast')
            page.setProperty('currentCast', 18)
            QTest.qWait(300)
            person = next(i for i in named('seasonCastTile') if i.property('castIndex') == 18)
            click(person)
            assert win.property('person') == 18
            page.setProperty('focusSection', 'episodes')
            page.setProperty('currentEpisode', 177)
            QTest.qWait(300)
            assert len(named('seasonEpisodeCard')) < 100
            item = next(i for i in named('seasonEpisodeCard') if i.property('episodeIndex') == 177)
            art = next(x for x in walk(item) if x.objectName() == 'seasonEpisodeArtwork')
            assert abs(art.width() / art.height() - 16 / 9) < 0.02
            click(item)
            assert win.property('picked') == 177
            img = win.grabWindow()
            assert not img.isNull() and img.width() == w
        page.setProperty('episodes', [{'type': 'Episode', 'available': False, 'title': 'Unavailable', 'progress': 0.3}])
        QTest.qWait(150)
        page.setProperty('focusSection', 'play')
        QTest.qWait(150)
        assert not named('seasonPlay')[0].isEnabled()
        assert page.property('playEpisode') is None
        page.setProperty(
            'episodes',
            [
                {'type': 'Episode', 'available': False, 'title': 'Unavailable', 'progress': 0.3},
                {'type': 'Episode', 'available': True, 'title': 'Available', 'progress': 0},
            ],
        )
        QTest.qWait(150)
        assert named('seasonPlay')[0].isEnabled()
        assert page.property('resumeEpisode') is None
        assert page.property('playEpisode')['title'] == 'Available'
        assert not [
            x
            for x in warnings
            if any(word in x for word in ('TypeError', 'ReferenceError', 'Binding loop', 'Unable to assign'))
        ], warnings
        win.close()
    print(
        'PASS: responsive season view, virtualized episode grid, play and episode click, focus reveal, software rendering.'
    )


if __name__ == '__main__':
    main()
