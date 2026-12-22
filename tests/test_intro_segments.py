import unittest
from unittest.mock import Mock
from app.intro_segments import intro_segments


class IntroSegments(unittest.TestCase):
    def test_jellyfin_uses_actual_version_and_validates_ms_bounds(self):
        c = Mock()
        c.json.return_value = {
            'Items': [
                {'Type': 'Intro', 'StartTicks': 100_000, 'EndTicks': 12_000_001},
                {'Type': 'Intro', 'StartTicks': 100_000, 'EndTicks': 12_000_001},
                {'Type': 'Recap', 'StartTicks': 0, 'EndTicks': 120_000_000},
                {'Type': 'Intro', 'EndTicks': 120_000_000},
                {'Type': 'Intro', 'StartTicks': True, 'EndTicks': 120_000_000},
                {'Type': 'Intro', 'StartTicks': 200_000_000, 'EndTicks': 120_000_000},
                {'Type': 'Intro', 'StartTicks': 5, 'EndTicks': 10},
            ]
        }
        self.assertEqual(intro_segments('jellyfin', c, 'ep', 'different-cut'), [{'start': 10, 'end': 1201}])
        c.json.assert_called_once_with('/MediaSegments/different-cut', {'includeSegmentTypes': 'Intro'}, timeout=4)

    def test_plex_episode_offsets_and_ambiguous_editions(self):
        c = Mock()
        item = {
            'type': 'episode',
            'Media': [{}],
            'Marker': [
                {'type': 'credits', 'startTimeOffset': 9100, 'endTimeOffset': 10000},
                {'type': 'intro', 'startTimeOffset': '1000', 'endTimeOffset': 5000},
                {'type': 'intro', 'startTimeOffset': -1, 'endTimeOffset': 1000},
            ],
        }
        c.browse.return_value = {'Metadata': [item]}
        self.assertEqual(intro_segments('plex', c, '12'), [{'start': 1000, 'end': 5000}])
        c.browse.assert_called_once_with('/library/metadata/12', {'includeMarkers': '1'}, timeout=4)
        item['Media'].append({})
        self.assertEqual(intro_segments('plex', c, '12'), [])
        item['type'] = 'movie'
        self.assertEqual(intro_segments('plex', c, '12'), [])

    def test_absence_does_not_invent_intro(self):
        c = Mock()
        c.browse.return_value = {}
        c.json.return_value = {}
        self.assertEqual(intro_segments('jellyfin', c, 'x'), [])
        self.assertEqual(intro_segments('plex', c, 'x'), [])
