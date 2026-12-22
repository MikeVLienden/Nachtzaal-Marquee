import unittest
from unittest.mock import Mock
from app.episode_order import next_episode, season_episodes
from app.catalog import jf_rows


def episode(number, season=1, id=None, prefix='j_', available=True):
    return {
        'id': prefix + (id or f'ep-{season}-{number}'),
        'type': 'Episode',
        'season': season,
        'episode': number,
        'available': available,
    }


def season(n, id):
    return {'id': id, 'type': 'Season', 'season': n}


class EpisodeOrder(unittest.TestCase):
    def jellyfin(self, index=4, end=None, season=1):
        cat = Mock(kind='jellyfin')
        cat.c.detail.return_value = {
            'Type': 'Episode',
            'SeriesId': 'series',
            'SeasonId': 's1',
            'ParentIndexNumber': season,
            'IndexNumber': index,
            'IndexNumberEnd': end,
        }
        return cat

    def test_selects_first_later_available_sorted_skips_virtual_and_covered(self):
        cat = self.jellyfin(end=5)
        cat.children.return_value = [
            episode(8),
            episode(5),
            episode(6, available=False),
            episode(2),
            episode(7),
            episode(6, season=2),
        ]
        self.assertEqual(next_episode(cat, 'ep-1-4')['id'], 'j_ep-1-7')
        cat.children.assert_called_once_with('s1', timeout=4, limit=500)
        rows = jf_rows(
            [
                {'Id': 'virtual', 'Type': 'Episode', 'LocationType': 'Virtual'},
                {'Id': 'missing', 'Type': 'Episode', 'IsMissing': True},
                {'Id': 'real', 'Type': 'Episode'},
            ]
        )
        self.assertEqual([x['available'] for x in rows], [False, False, True])

    def test_plex_crosses_ordered_seasons_ignores_specials(self):
        cat = Mock(kind='plex')
        cat.c.detail_native.return_value = {
            'type': 'episode',
            'parentIndex': '1',
            'index': '12',
            'parentRatingKey': 's1',
            'grandparentRatingKey': 'series',
        }
        pages = {
            's1': [episode(12, prefix='p_')],
            'series': [season(3, 'p_s3'), season(0, 'p_specials'), season(2, 'p_s2'), season(1, 'p_s1')],
            's2': [episode(2, 2, prefix='p_'), episode(1, 2, prefix='p_')],
        }
        cat.children.side_effect = lambda id, **kw: pages[id]
        self.assertEqual(next_episode(cat, 'ep-1-12')['id'], 'p_ep-2-1')
        self.assertEqual([c.args[0] for c in cat.children.call_args_list], ['s1', 'series', 's2'])

    def test_last_specials_unavailable_and_ambiguity_have_no_next(self):
        cat = self.jellyfin()
        cat.children.side_effect = [[], [season(1, 'j_s1'), season(0, 'j_specials')]]
        self.assertEqual(next_episode(cat, 'ep-1-4'), {})
        cat = self.jellyfin(season=0)
        self.assertEqual(next_episode(cat, 'special'), {})
        cat.children.assert_not_called()
        cat = self.jellyfin()
        cat.children.return_value = [episode(5, id='first'), episode(5, id='different')]
        self.assertEqual(next_episode(cat, 'ep-1-4'), {})
        self.assertEqual(cat.children.call_count, 1)

    def test_shelf_strict_identity_sort_and_deduplication(self):
        cat = self.jellyfin()
        cat.children.return_value = [
            episode(8),
            episode(4),
            episode(2),
            episode(8),
            episode(1, 2),
            episode(3, available=False),
            episode(9, prefix='p_'),
        ]
        self.assertEqual([x['episode'] for x in season_episodes(cat, 'ep-1-4')], [2, 4, 8])
        cat.children.assert_called_once_with('s1', timeout=4, limit=500)
        self.assertEqual(season_episodes(cat, 'outside'), [])

    def test_shelf_accepts_plex_specials_but_no_other_source(self):
        cat = Mock(kind='plex')
        cat.c.detail_native.return_value = {'type': 'episode', 'parentIndex': '0', 'parentRatingKey': 'specials'}
        cat.children.return_value = [episode(3, 0, prefix='p_'), episode(1, 0, prefix='p_'), episode(2, 0)]
        self.assertEqual([x['episode'] for x in season_episodes(cat, 'ep-0-1')], [1, 3])
        cat.children.assert_called_once_with('specials', timeout=4, limit=500)
