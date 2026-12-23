"""Movie cards: RT column before IMDb on Plex; Jellyfin critics above audience; every score as a percentage."""

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

with tempfile.TemporaryDirectory() as work:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=work, XDG_CACHE_HOME=work
    )
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtTest import QTest

    from app.catalog import jf_rows

    app = QGuiApplication([])
    engine = QQmlEngine()
    errors = []
    engine.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(ROOT / 'app/qml/Tile.qml')))
    assert component.status() == QQmlComponent.Ready, component.errorString()

    def walk(item):
        yield item
        yield from item.findChildren(QQuickItem)

    def pills(scores, kind='Movie'):
        tile = component.createWithInitialProperties(
            {
                'dataRow': {'id': 'x', 'title': 'Film', 'type': kind, 'scores': scores},
                'showPosterRatings': True,
                'width': 240,
                'height': 420,
            }
        )
        assert tile is not None, component.errorString()
        QTest.qWait(30)
        shown = []
        for item in walk(tile):
            if item.objectName() != 'posterScore' or not item.parentItem().isVisible():
                continue
            text = next(
                x.property('text')
                for x in walk(item)
                if x.metaObject().className().startswith('QQuickText')
                and x.isVisible()
                and x.property('text') not in ('IMDb', 'TMDb')
            )
            icon = next(
                (
                    Path(x.property('source').toString()).name
                    for x in walk(item)
                    if x.objectName() in ('jellyfinScoreMark', 'rottenScoreIcon') and x.isVisible()
                ),
                '',
            )
            pos = item.parentItem().mapToItem(tile, 0, 0)
            shown.append((item.property('provider'), text, icon, round(pos.x()), round(pos.y())))
        tile.deleteLater()
        return shown

    # Jellyfin rows round CommunityRating to one decimal and keep CriticRating as a percentage.
    jellyfin = jf_rows([{'Id': '1', 'Name': 'Film', 'Type': 'Movie', 'CommunityRating': 7.8123, 'CriticRating': 84.6}])[
        0
    ]['scores']
    assert jellyfin == {'Critici': '85%', 'Community': '7.8'}, jellyfin

    def summary(shown):
        return [(provider, text, icon) for provider, text, icon, *_ in shown]

    plex = pills({'IMDb': '7.1', 'RT critici': '90%', 'RT publiek': '81%'})
    assert summary(plex) == [
        ('RT critici', '90%', 'ScoreTomato.svg'),
        ('RT publiek', '81%', 'ScorePopcorn.svg'),
        ('IMDb', '71%', ''),
    ], plex
    # RT is the first column (critics above audience); IMDb is the second column.
    tomato, popcorn, imdb = plex
    assert tomato[3] == popcorn[3] < imdb[3] and tomato[4] < popcorn[4] and imdb[4] == tomato[4], plex

    shown = pills(jellyfin)
    assert summary(shown) == [('Critici', '85%', 'AddJellyfin.svg'), ('Community', '78%', 'ScorePopcorn.svg')], shown
    # Both Jellyfin scores stack in the top-left column, like the Plex RT column.
    critics, audience = shown
    assert critics[3] == audience[3] == tomato[3] and critics[4] == tomato[4] < audience[4], shown
    low = pills({'Community': '5.4', 'Critici': '42%'})
    assert summary(low) == [('Critici', '42%', 'AddJellyfin.svg'), ('Community', '54%', 'ScoreSpilled.svg')], low
    # 0-10 scores become percentages on cards: 4.9 -> 49%, 6.0 -> 60% (popcorn, not spilled).
    assert summary(pills({'IMDb': '4.9'})) == [('IMDb', '49%', '')]
    assert summary(pills({'Community': '6.0'})) == [('Community', '60%', 'ScorePopcorn.svg')]
    assert summary(pills({'Community': '10'})) == [('Community', '100%', 'ScorePopcorn.svg')]

    # A title on both servers keeps its Plex scores; no mixed card.
    both = {**jellyfin, 'RT publiek': '72%'}
    assert [p[0] for p in pills(both)] == ['RT publiek'], pills(both)

    # A Jellyfin title with only one score shows just that score.
    assert [p[0] for p in pills({'Community': '6.0'})] == ['Community']
    assert not pills({})
    assert not pills(jellyfin, kind='Series')  # no unverified branding
    show = pills({'TMDb': '81%', 'IMDb': '7.6', 'RT critici': '91%', 'Community': '8.0'}, kind='Series')
    assert summary(show) == [('TMDb', '81%', ''), ('IMDb', '76%', '')], show
    assert summary(pills({'IMDb': '7.6'}, kind='Series')) == [('IMDb', '76%', '')]
    assert summary(pills({'TMDb': '81%'}, kind='Series')) == [('TMDb', '81%', '')]
    assert summary(pills({'IMDb': '76%'}, kind='Series')) == [('IMDb', '76%', '')]
    assert not pills({'IMDb': '7.6'}, kind='Episode')

    assert not errors, errors
    print('PASS: Plex cards put RT before IMDb; Jellyfin cards stack critics (Jellyfin mark) over audience (popcorn).')
