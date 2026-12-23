import unittest
from queue import Queue
from types import SimpleNamespace
from unittest.mock import Mock

from app.main import Backend
from app.quality_preview import LatestPreview
from app.season_details import empty_details


class SeasonTests(unittest.TestCase):
    def setUp(self):
        self.queue = Queue()
        self.ready = Mock()
        self.cat = SimpleNamespace(c=Mock(), row=Mock())
        self.relay = SimpleNamespace(
            asset=Mock(side_effect=lambda path, kind='asset': 'local/' + kind),
            url=Mock(side_effect=lambda kind, key, version='': kind + '/' + key),
        )
        sources = ['plex', 'jellyfin', 'nfs', 'smb']
        self.backend = SimpleNamespace(
            seasonRequests=LatestPreview(),
            epoch=1,
            catalogs=dict.fromkeys(sources, self.cat),
            relays=dict.fromkeys(sources, self.relay),
            done=SimpleNamespace(emit=self.queue.put),
            seasonDetailsReady=self.ready,
        )

    def request(self, key):
        Backend.loadSeasonDetails(self.backend, 'ticket', key)
        return self.queue.get(timeout=2)

    def result(self, key):
        self.request(key)()
        return self.ready.emit.call_args.args[1]

    def test_plex(self):
        self.cat.c.detail_native.side_effect = [
            dict(
                type='season',
                ratingKey='2',
                title='Two',
                parentRatingKey='1',
                summary='Story',
                thumb='/library/metadata/2/thumb',
            ),
            dict(
                type='show',
                ratingKey='1',
                title='Show',
                summary='Series story must not replace season story',
                art='/library/metadata/1/art',
                Role=[dict(tag='Actor', id=3, role='Guest', thumb='/library/metadata/3/thumb')],
            ),
        ]
        data = self.result('p_2')
        self.assertEqual(data['seriesTitle'], 'Show')
        self.assertEqual(data['overview'], 'Story')
        self.assertEqual(data['backdrop'], 'local/asset')
        self.assertEqual(
            data['cast'],
            [dict(name='Actor', role='Guest', actorId='3', photo='local/cast', rawPhoto='/library/metadata/3/thumb')],
        )

    def test_jellyfin(self):
        self.cat.c.detail.side_effect = [
            dict(Type='Season', Id='b', Name='Two', SeriesId='a', ImageTags=dict(Primary='tag')),
            dict(
                Type='Series', Id='a', Name='Show', BackdropImageTags=['v'], People=[dict(Name='Actor', Type='Actor')]
            ),
        ]
        data = self.result('j_b')
        self.assertEqual(data['poster'], 'poster/b')
        self.assertEqual(data['backdrop'], 'backdrop/a')
        self.assertEqual(data['cast'][0]['name'], 'Actor')

    def test_missing_overview_fetches_parent_even_with_all_other_metadata(self):
        self.cat.c.detail_native.side_effect = [
            dict(
                type='season',
                ratingKey='2',
                title='Two',
                parentRatingKey='1',
                parentTitle='Show',
                summary='  ',
                thumb='/library/metadata/2/thumb',
                art='/library/metadata/2/art',
                Role=[dict(tag='Actor')],
            ),
            dict(type='show', ratingKey='1', title='Show', summary='Series story'),
        ]
        self.assertEqual(self.result('p_2')['overview'], 'Series story')
        self.assertEqual(self.cat.c.detail_native.call_count, 2)
        self.cat.c.detail.side_effect = [
            dict(
                Type='Season',
                Id='2',
                Name='Two',
                SeriesId='1',
                SeriesName='Show',
                ImageTags=dict(Primary='tag'),
                BackdropImageTags=['v'],
                People=[dict(Name='Actor', Type='Actor')],
            ),
            dict(Type='Series', Id='1', Name='Show', Overview='Series story'),
        ]
        self.assertEqual(self.result('j_2')['overview'], 'Series story')
        self.assertEqual(self.cat.c.detail.call_count, 2)

    def test_close_rejects_queued_season_details(self):
        self.cat.c.detail.return_value = dict(Type='Season', Id='1', Name='One')
        queued = self.request('j_1')
        for field in ('_releaseNetworkPlayback', 'sdrOutput', 'cadence', 'displayIdle', 'reports'):
            setattr(self.backend, field, Mock())
        self.backend.pads = None
        self.relay.close = Mock()
        self.backend.cancelSmbShares = Mock()
        self.cat.discard = Mock()
        Backend.close(self.backend)
        self.backend.cancelSmbShares.assert_called_once()
        queued()
        self.assertIsNone(self.backend.seasonRequest)
        self.ready.emit.assert_not_called()

    def test_local(self):
        self.cat.row.return_value = dict(type='Season', title='One', seriesTitle='Show')
        for key in ('s_1', 'n_1'):
            data = self.result(key)
            self.assertEqual(data['seasonTitle'], 'One')
            self.assertEqual(data['cast'], [])
        self.assertFalse(self.cat.c.mock_calls)

    def test_failure(self):
        self.cat.c.detail_native.side_effect = [
            dict(type='season', ratingKey='1', title='One', parentRatingKey='2'),
            OSError(),
            OSError(),
        ]
        self.assertEqual(self.result('p_1')['seasonTitle'], 'One')
        self.assertEqual(self.result('p_3'), empty_details())
        self.assertEqual(self.result('?'), empty_details())

    def test_identity_mismatch(self):
        self.cat.c.detail_native.return_value = dict(type='show', ratingKey='1', title='Not a season')
        self.assertEqual(self.result('p_1'), empty_details())
        self.cat.c.detail.return_value = dict(Type='Season', Id='wrong', Name='Wrong season')
        self.assertEqual(self.result('j_1'), empty_details())

    def test_queued_stale(self):
        self.cat.c.detail_native.return_value = dict(
            type='season',
            ratingKey='1',
            title='One',
            thumb='/library/metadata/1/thumb',
            Role=[dict(tag='Actor', thumb='/library/metadata/3/thumb')],
        )
        self.cat.c.detail.return_value = dict(Type='Season', Id='1', Name='One', ImageTags=dict(Primary='tag'))
        first = self.request('p_1')
        self.relay.asset.assert_not_called()
        second = self.request('j_1')
        first()
        self.backend.epoch += 1
        second()
        third = self.request('j_1')
        self.backend.catalogs['jellyfin'] = object()
        third()
        fourth = self.request('p_1')
        Backend.loadSeasonDetails(self.backend, '', '')
        fourth()
        self.ready.emit.assert_not_called()
        self.relay.asset.assert_not_called()
        self.relay.url.assert_not_called()

    def test_only_gui_delivery_registers_art(self):
        self.cat.c.detail_native.return_value = dict(
            type='season',
            ratingKey='1',
            title='One',
            thumb='/library/metadata/1/thumb',
            Role=[dict(tag='Actor', thumb='/library/metadata/3/thumb')],
        )
        queued = self.request('p_1')
        self.relay.asset.assert_not_called()
        queued()
        self.assertEqual(self.relay.asset.call_count, 2)


if __name__ == '__main__':
    unittest.main()
