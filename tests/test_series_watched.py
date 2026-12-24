import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem

from app.browsemodel import CatalogueRows
from app.catalog import Catalog, filtered, jf_rows, merge
from app.core import save_session
from app.network_files import NetworkCatalogue
from app.plex import Plex
from app.quality_preview import detail_facts


def plex_row(kind='show', **counts):
    item = dict(type=kind, ratingKey='1', title='Show', viewCount=1, Guid=[dict(id='tvdb://1')], **counts)
    return Plex.convert(None, [item])[0]


class SeriesWatched(unittest.TestCase):
    def test_plex(self):
        for kind in ('show', 'season'):
            self.assertFalse(plex_row(kind)['played'])
            for bad in (None, -1, 0, True, 1.0, '1.0', ' 1', 'bad'):
                for total, viewed in ((bad, 1), (1, bad), (bad, bad)):
                    self.assertFalse(plex_row(kind, leafCount=total, viewedLeafCount=viewed)['played'])
            for total, viewed in ((1, 2), (2, 1)):
                self.assertFalse(plex_row(kind, leafCount=total, viewedLeafCount=viewed)['played'])
            self.assertTrue(plex_row(kind, leafCount='2', viewedLeafCount=2)['played'])
            self.assertFalse(detail_facts('plex', dict(type=kind, viewCount=1))['watched'])
        for kind in ('movie', 'episode'):
            for total, viewed in ((1, 2), (2, 1)):
                self.assertTrue(plex_row(kind, leafCount=total, viewedLeafCount=viewed)['played'])
            self.assertTrue(plex_row(kind)['played'])

    def test_jellyfin(self):
        for kind in ('Series', 'Season'):
            item = dict(Id='1', Type=kind, RecursiveItemCount=3)
            for data in ({}, dict(Played=False), dict(Played='true'), dict(Played=True, PlayedPercentage=50)):
                self.assertFalse(jf_rows([dict(item, UserData=data)])[0]['played'])
            for count in (1, -1, False, None, 'bad', 0):
                data = dict(Played=True, UnplayedItemCount=count)
                self.assertEqual(
                    jf_rows([dict(item, UserData=data)])[0]['played'],
                    count is None or (type(count) is int and count == 0),
                )
            self.assertTrue(jf_rows([dict(item, UserData=dict(Played=True))])[0]['played'])
            self.assertTrue(
                jf_rows(
                    [
                        dict(
                            item,
                            RecursiveItemCount=None,
                            ChildCount=None,
                            UserData=dict(Played=True, UnplayedItemCount=None, PlayedPercentage=None),
                        )
                    ]
                )[0]['played']
            )
            self.assertFalse(jf_rows([dict(item, RecursiveItemCount=0, UserData=dict(Played=True))])[0]['played'])
        for kind in ('Movie', 'Episode'):
            item = dict(Id='1', Type=kind, UserData=dict(Played=True, UnplayedItemCount=1))
            self.assertTrue(jf_rows([item])[0]['played'])

    def test_preferred_row_and_filters(self):
        jf = dict(Id='2', Type='Series', Name='Show', ProviderIds=dict(Tvdb=1), UserData=dict(Played=True))
        copies = [plex_row(leafCount=2, viewedLeafCount=1), *jf_rows([jf])]
        model = CatalogueRows(lambda rows: rows)
        for preferred, expected in [('plex', False), ('jellyfin', True)]:
            rows = merge(copies, preferred)
            self.assertEqual(len(rows), 1)
            model.replace(rows)
            self.assertIs(model.data(model.index(0), model.Role)['played'], expected)
            self.assertEqual(filtered(rows, 'series', seen=2), rows if expected else [])
            self.assertEqual(filtered(rows, 'series', seen=1), [] if expected else rows)

    def test_actual_tile_badge(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        os.environ.setdefault('QT_QUICK_BACKEND', 'software')
        app = QGuiApplication.instance() or QGuiApplication([])
        engine = QQmlEngine()
        component = QQmlComponent(
            engine, QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Tile.qml'))
        )
        self.assertEqual(component.status(), QQmlComponent.Ready, component.errorString())
        for row, expected in (
            (plex_row(leafCount=8, viewedLeafCount=2), False),
            (plex_row(leafCount=8, viewedLeafCount=8), True),
            (plex_row('season', leafCount=5, viewedLeafCount=3), False),
            (plex_row('season', leafCount=5, viewedLeafCount=5), True),
        ):
            tile = component.createWithInitialProperties({'dataRow': row, 'width': 240, 'height': 420})
            self.assertIsNotNone(tile, component.errorString())
            app.processEvents()
            checks = [i for i in tile.findChildren(QQuickItem) if i.property('text') == '\u2713']
            self.assertEqual(len(checks), 1)
            self.assertIs(checks[0].isVisible(), expected)
            tile.deleteLater()
        app.processEvents()

    def test_cache(self):
        live = plex_row(leafCount=2, viewedLeafCount=2)
        client = SimpleNamespace(base='fixture', uid='u', token='fixture', all=lambda old: [live], resume_all=list)
        with TemporaryDirectory() as folder:

            def load():
                return Catalog('plex', client, Path(folder))

            save_session(load().path, dict(library=[live, plex_row('movie')], resume=[dict(live, type='Season')]))
            cat = load()
            self.assertEqual([r['played'] for r in merge(cat.snap['library'])], [False, True])
            self.assertFalse(cat.snap['resume'][0]['played'])
            cat.refresh()
            self.assertTrue(load().snap['library'][0]['played'])

    def test_malformed_cache_recovers_on_refresh(self):
        live = plex_row(leafCount=2, viewedLeafCount=2)
        client = SimpleNamespace(base='fixture', uid='u', token='fixture', all=lambda old: [live], resume_all=list)
        with TemporaryDirectory() as folder:
            cat = Catalog('plex', client, Path(folder))
            for marker in (True, False):
                for field in ('library', 'resume'):
                    for malformed in (1, 'not a list', [1], None, {'type': 'Series'}):
                        snapshot = dict(library=[live], resume=[], aggregatePlayed=marker)
                        snapshot[field] = malformed
                        save_session(cat.path, snapshot)
                        recovered = Catalog('plex', client, Path(folder))
                        self.assertEqual(recovered.snap, {})
                        recovered.refresh(wait_for_initial=True)
                        self.assertTrue(recovered.snap['library'][0]['played'])

    def test_local_scan(self):
        entries = [('Show.S01E01.mkv', False), ('Show.S01E02.mkv', False)]
        transport = SimpleNamespace(listdir=lambda parts: entries)
        for kind, protocol in [('smb', 'smb3'), ('nfs', '3')]:
            with TemporaryDirectory() as folder:
                config = dict(url=f'{kind}://server/share', protocol=protocol, user='fixture')
                cat = NetworkCatalogue(kind, config, Path(folder), factory=lambda *_: transport)
                cat.refresh()
                for row in cat._rows.values():
                    row['played'] = True
                cat.refresh()
                states = sorted((r['type'], r['played']) for r in cat._rows.values())
                self.assertEqual(states, [('Episode', True)] * 2 + [('Season', False), ('Series', False)])


if __name__ == '__main__':
    unittest.main()
